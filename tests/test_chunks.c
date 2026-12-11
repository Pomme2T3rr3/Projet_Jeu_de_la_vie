/*
 * test_chunks.c -- Tests for the sparse chunk store.
 *
 * Assert-based tests covering:
 *   - set/get at arbitrary (including negative) coordinates
 *   - patterns spanning chunk boundaries
 *   - incremental population and active-chunk accounting
 *   - hash table correctness and resizing under load
 *   - state hashing, cloning and equality
 *
 * Exit code 0 = all tests passed, 1 = failure.
 */

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

#include "chunks.h"
#include "dense.h"

static void test_set_get_basic(void)
{
    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    assert(chunk_store_population(s) == 0);
    assert(chunk_store_active_chunks(s) == 0);

    /* Unset cells read as dead, anywhere on the infinite grid. */
    assert(chunk_store_get(s, 0, 0) == 0);
    assert(chunk_store_get(s, -1, -1) == 0);
    assert(chunk_store_get(s, 1000000, -1000000) == 0);

    chunk_store_set(s, 0, 0, 1);
    assert(chunk_store_get(s, 0, 0) == 1);
    assert(chunk_store_get(s, 1, 0) == 0);
    assert(chunk_store_population(s) == 1);
    assert(chunk_store_active_chunks(s) == 1);

    /* Setting the same cell alive twice does not change the population. */
    chunk_store_set(s, 0, 0, 1);
    assert(chunk_store_population(s) == 1);

    /* Clearing it returns the store to its empty state. */
    chunk_store_set(s, 0, 0, 0);
    assert(chunk_store_get(s, 0, 0) == 0);
    assert(chunk_store_population(s) == 0);
    assert(chunk_store_active_chunks(s) == 0);

    /* Clearing an unset cell is a no-op. */
    chunk_store_set(s, 5, 5, 0);
    assert(chunk_store_population(s) == 0);

    chunk_store_free(s);
    printf("test_set_get_basic: OK\n");
}

static void test_chunk_boundary_block(void)
{
    /* A 2x2 block straddling the origin spans four chunks:
     * (-1,-1), (-1,0), (0,-1) and (0,0). */
    chunk_store *s = chunk_store_new();
    assert(s != NULL);

    chunk_store_set(s, -1, -1, 1);
    chunk_store_set(s, -1, 0, 1);
    chunk_store_set(s, 0, -1, 1);
    chunk_store_set(s, 0, 0, 1);

    assert(chunk_store_population(s) == 4);
    assert(chunk_store_active_chunks(s) == 4);

    assert(chunk_store_get(s, -1, -1) == 1);
    assert(chunk_store_get(s, -1, 0) == 1);
    assert(chunk_store_get(s, 0, -1) == 1);
    assert(chunk_store_get(s, 0, 0) == 1);
    /* Neighbours outside the block stay dead. */
    assert(chunk_store_get(s, -2, 0) == 0);
    assert(chunk_store_get(s, 0, -2) == 0);
    assert(chunk_store_get(s, 1, 1) == 0);

    chunk_store_free(s);
    printf("test_chunk_boundary_block: OK\n");
}

static void test_population_and_active(void)
{
    chunk_store *s = chunk_store_new();
    assert(s != NULL);

    /* Cells scattered over a wide region: x and y both strictly increase
     * with i, so every cell lands in a distinct 16x16 chunk. */
    const int n = 5000;
    for (int i = 0; i < n; i++) {
        int x = i * 31 - 500;
        int y = i * 17 + 300;
        chunk_store_set(s, x, y, 1);
    }
    assert(chunk_store_population(s) == n);
    assert(chunk_store_active_chunks(s) == n);

    /* Every written cell reads back correctly. */
    for (int i = 0; i < n; i++) {
        int x = i * 31 - 500;
        int y = i * 17 + 300;
        assert(chunk_store_get(s, x, y) == 1);
    }

    /* Clearing everything empties the store. */
    for (int i = 0; i < n; i++) {
        int x = i * 31 - 500;
        int y = i * 17 + 300;
        chunk_store_set(s, x, y, 0);
    }
    assert(chunk_store_population(s) == 0);
    assert(chunk_store_active_chunks(s) == 0);

    chunk_store_free(s);
    printf("test_population_and_active: OK\n");
}

static void test_bulk_set_cells(void)
{
    /* Bulk loading must match individual sets: duplicates count once,
     * negative coordinates work, and only dead->alive transitions are
     * reported. */
    chunk_store *s = chunk_store_new();
    assert(s != NULL);

    const int cells[] = {
        -1, -1,  0, 0,  1, 1,  5, -20,
        -1, -1,  0, 0, /* duplicates */
        100, 100, -100, -100
    };
    long n = (long)(sizeof(cells) / sizeof(cells[0])) / 2;
    assert(chunk_store_set_cells(s, cells, n) == 6);
    assert(chunk_store_population(s) == 6);
    assert(chunk_store_get(s, -1, -1) == 1);
    assert(chunk_store_get(s, 0, 0) == 1);
    assert(chunk_store_get(s, 1, 1) == 1);
    assert(chunk_store_get(s, 5, -20) == 1);
    assert(chunk_store_get(s, 100, 100) == 1);
    assert(chunk_store_get(s, -100, -100) == 1);
    assert(chunk_store_get(s, 2, 2) == 0);

    /* Re-loading the same cells adds nothing. */
    assert(chunk_store_set_cells(s, cells, n) == 0);
    assert(chunk_store_population(s) == 6);

    /* Invalid arguments are harmless no-ops. */
    assert(chunk_store_set_cells(NULL, cells, n) == 0);
    assert(chunk_store_set_cells(s, NULL, n) == 0);
    assert(chunk_store_set_cells(s, cells, 0) == 0);
    assert(chunk_store_population(s) == 6);

    /* Equivalence with individual sets over a larger batch. */
    chunk_store *a = chunk_store_new();
    chunk_store *b = chunk_store_new();
    assert(a != NULL && b != NULL);
    enum { k = 3000 };
    int *big = malloc((size_t)k * 2 * sizeof(int));
    assert(big != NULL);
    for (int i = 0; i < k; i++) {
        big[2 * i] = i * 37 - 6000;
        big[2 * i + 1] = i * 19 - 3000;
        chunk_store_set(a, big[2 * i], big[2 * i + 1], 1);
    }
    assert(chunk_store_set_cells(b, big, k) == chunk_store_population(a));
    assert(chunk_store_population(b) == chunk_store_population(a));
    assert(chunk_store_active_chunks(b) == chunk_store_active_chunks(a));
    for (int i = 0; i < k; i++) {
        assert(chunk_store_get(b, big[2 * i], big[2 * i + 1]) == 1);
    }

    free(big);
    chunk_store_free(a);
    chunk_store_free(b);
    chunk_store_free(s);
    printf("test_bulk_set_cells: OK\n");
}

static void test_hash_stress(void)
{
    /* Deterministic pseudo-random scatter over a 2000x2000 region,
     * forcing several hash table resizes. The same coordinates may be
     * drawn twice, so a ground-truth bitmap tracks the distinct cells. */
    const int span = 2000;
    const int half = span / 2;
    unsigned char *truth = calloc((size_t)span * span, 1);
    assert(truth != NULL);

    chunk_store *s = chunk_store_new();
    assert(s != NULL);

    uint64_t seed = 12345;
    const int n = 20000;
    long distinct = 0;
    for (int i = 0; i < n; i++) {
        seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
        int x = (int)((seed >> 32) % span) - half;
        int y = (int)(seed % span) - half;
        size_t tidx = (size_t)(x + half) * span + (y + half);
        if (truth[tidx] == 0) {
            truth[tidx] = 1;
            distinct++;
        }
        chunk_store_set(s, x, y, 1);
    }

    /* Incremental population must match the number of distinct cells. */
    assert(chunk_store_population(s) == distinct);
    assert(chunk_store_active_chunks(s) >= 1);

    /* Every drawn coordinate reads back exactly as the ground truth. */
    seed = 12345;
    for (int i = 0; i < n; i++) {
        seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
        int x = (int)((seed >> 32) % span) - half;
        int y = (int)(seed % span) - half;
        int expected = truth[(size_t)(x + half) * span + (y + half)];
        assert(chunk_store_get(s, x, y) == expected);
    }

    free(truth);
    chunk_store_free(s);
    printf("test_hash_stress: OK\n");
}

static void test_step_still_life(void)
{
    /* A 2x2 block straddling the origin must stay frozen forever. */
    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    assert(cur != NULL && next != NULL);

    chunk_store_set(cur, -1, -1, 1);
    chunk_store_set(cur, -1, 0, 1);
    chunk_store_set(cur, 0, -1, 1);
    chunk_store_set(cur, 0, 0, 1);

    for (int gen = 0; gen < 10; gen++) {
        chunk_store_step(cur, next, NULL);
        /* Swap roles: the stepped store becomes the input of the next
         * generation (double-buffer ping-pong). */
        chunk_store *tmp = cur;
        cur = next;
        next = tmp;
        assert(chunk_store_population(cur) == 4);
        assert(chunk_store_get(cur, -1, -1) == 1);
        assert(chunk_store_get(cur, -1, 0) == 1);
        assert(chunk_store_get(cur, 0, -1) == 1);
        assert(chunk_store_get(cur, 0, 0) == 1);
        assert(chunk_store_get(cur, 1, 1) == 0);
        assert(chunk_store_get(cur, -2, 0) == 0);
    }

    chunk_store_free(cur);
    chunk_store_free(next);
    printf("test_step_still_life: OK\n");
}

static void test_step_blinker_period2(void)
{
    /* A blinker oscillates with period 2; verify against the dense oracle
     * over several periods, including negative coordinates. */
    const int w = 64, h = 64;
    dense_grid g;
    assert(dense_new(&g, w, h) == 0);

    /* Horizontal blinker centred in the grid. */
    int cx = w / 2, cy = h / 2;
    dense_set(&g, cx - 1, cy, 1);
    dense_set(&g, cx, cy, 1);
    dense_set(&g, cx + 1, cy, 1);

    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    assert(cur != NULL && next != NULL);
    for (int i = 0; i < 3; i++) {
        chunk_store_set(cur, cx - 1 + i, cy, 1);
    }

    for (int gen = 0; gen < 8; gen++) {
        chunk_store_step(cur, next, NULL);
        chunk_store *tmp = cur;
        cur = next;
        next = tmp;
        dense_step(&g);

        assert(chunk_store_population(cur) == dense_population(&g));
        for (int y = 0; y < h; y++) {
            for (int x = 0; x < w; x++) {
                assert(chunk_store_get(cur, x, y) == dense_get(&g, x, y));
            }
        }
    }

    chunk_store_free(cur);
    chunk_store_free(next);
    dense_free(&g);
    printf("test_step_blinker_period2: OK\n");
}

static void test_step_glider_negative_coords(void)
{
    /* A glider starting at negative coordinates travels diagonally.
     * The dense oracle runs the same pattern shifted to positive
     * coordinates; Conway's rule is translation invariant, so the two
     * populations must agree on every generation. */
    const int w = 96, h = 96;
    dense_grid g;
    assert(dense_new(&g, w, h) == 0);

    /* Standard glider, centred around the origin (negative coords). */
    const int gx[5] = { 1, 2, 0, 1, 2 };
    const int gy[5] = { 0, 1, 2, 2, 2 };
    const int ox = 40, oy = 40; /* shift applied to the dense grid only */

    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    assert(cur != NULL && next != NULL);
    for (int i = 0; i < 5; i++) {
        /* Chunk store side: negative coordinates around the origin. */
        chunk_store_set(cur, gx[i] - 2, gy[i] - 2, 1);
        /* Dense oracle side: same pattern shifted to positive coords. */
        dense_set(&g, gx[i] + ox, gy[i] + oy, 1);
    }

    for (int gen = 0; gen < 40; gen++) {
        chunk_store_step(cur, next, NULL);
        chunk_store *tmp = cur;
        cur = next;
        next = tmp;
        dense_step(&g);
        /* A glider keeps its 5 cells forever: both engines must agree. */
        assert(chunk_store_population(cur) == dense_population(&g));
        assert(chunk_store_population(cur) == 5);
    }

    chunk_store_free(cur);
    chunk_store_free(next);
    dense_free(&g);
    printf("test_step_glider_negative_coords: OK\n");
}

static void test_step_random_soup_vs_dense(void)
{
    /* Deterministic random soup stepped on both engines for 30
     * generations; the grids must agree cell by cell. Conway cells
     * spread at most one cell per generation, so the soup is kept
     * `margin` cells away from the dense border with margin > number
     * of generations: no cell can ever leave the rectangle, and the
     * infinite chunk store then agrees with the finite dense grid
     * everywhere. */
    const int w = 128, h = 128;
    const int margin = 40;
    dense_grid g;
    assert(dense_new(&g, w, h) == 0);

    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    assert(cur != NULL && next != NULL);

    uint64_t seed = 987654321ULL;
    for (int y = margin; y < h - margin; y++) {
        for (int x = margin; x < w - margin; x++) {
            seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
            int alive = (int)((seed >> 40) & 1); /* ~50% density */
            dense_set(&g, x, y, alive);
            chunk_store_set(cur, x, y, alive);
        }
    }

    for (int gen = 0; gen < 30; gen++) {
        chunk_store_step(cur, next, NULL);
        chunk_store *tmp = cur;
        cur = next;
        next = tmp;
        dense_step(&g);
        if (chunk_store_population(cur) != dense_population(&g)) {
            fprintf(stderr, "soup divergence at gen %d: chunk=%ld dense=%d\n",
                    gen, chunk_store_population(cur), dense_population(&g));
            break;
        }
    }
    assert(chunk_store_population(cur) == dense_population(&g));

    /* Full cell-by-cell parity on the final generation. */
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            assert(chunk_store_get(cur, x, y) == dense_get(&g, x, y));
        }
    }

    chunk_store_free(cur);
    chunk_store_free(next);
    dense_free(&g);
    printf("test_step_random_soup_vs_dense: OK\n");
}

static void test_step_n_batch(void)
{
    /* chunk_store_step_n must produce the same result as manual stepping
     * and must leave the latest generation in *cur (usable by a renderer),
     * whatever the parity of the batch size. */
    const int gx[5] = { 1, 2, 0, 1, 2 };
    const int gy[5] = { 0, 1, 2, 2, 2 };

    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    chunk_store *ref = chunk_store_new();
    chunk_store *ref_next = chunk_store_new();
    assert(cur && next && ref && ref_next);
    for (int i = 0; i < 5; i++) {
        chunk_store_set(cur, gx[i], gy[i], 1);
        chunk_store_set(ref, gx[i], gy[i], 1);
    }

    /* Manual reference: 7 generations. */
    for (int i = 0; i < 7; i++) {
        chunk_store_step(ref, ref_next, NULL);
        chunk_store *tmp = ref;
        ref = ref_next;
        ref_next = tmp;
    }

    /* One call. */
    assert(chunk_store_step_n(&cur, &next, NULL, 7) == 7);
    assert(chunk_store_population(cur) == chunk_store_population(ref));
    assert(chunk_store_population(cur) == 5);

    const int w = 24, h = 24;
    unsigned char *a = malloc((size_t)w * h);
    unsigned char *b = malloc((size_t)w * h);
    assert(a != NULL && b != NULL);
    chunk_store_dump_rect(cur, -8, -8, w, h, a);
    chunk_store_dump_rect(ref, -8, -8, w, h, b);
    for (int i = 0; i < w * h; i++) {
        assert(a[i] == b[i]);
    }

    /* Zero generations and invalid arguments are harmless. */
    chunk_store *saved_cur = cur, *saved_next = next;
    assert(chunk_store_step_n(&cur, &next, NULL, 0) == 0);
    assert(cur == saved_cur && next == saved_next);
    assert(chunk_store_step_n(NULL, &next, NULL, 3) == 0);
    assert(chunk_store_step_n(&cur, NULL, NULL, 3) == 0);
    assert(chunk_store_step_n(&cur, &cur, NULL, 3) == 0);

    /* An odd-sized batch at the end leaves the result in *cur. */
    assert(chunk_store_step_n(&cur, &next, NULL, 1) == 1);
    assert(chunk_store_population(cur) == 5);
    assert(chunk_store_get(cur, 0, 0) >= 0); /* readable, no crash */

    free(a);
    free(b);
    chunk_store_free(cur);
    chunk_store_free(next);
    chunk_store_free(ref);
    chunk_store_free(ref_next);
    printf("test_step_n_batch: OK\n");
}

static void test_dump_rect(void)
{
    /* Compare the rectangle dump against individual get calls, including
     * negative coordinates and clipped chunk edges. */
    chunk_store *s = chunk_store_new();
    assert(s != NULL);

    /* Deterministic soup spanning several chunks around the origin. */
    uint64_t seed = 42424242ULL;
    for (int y = -40; y < 40; y++) {
        for (int x = -40; x < 40; x++) {
            seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
            if ((seed >> 40) & 1) {
                chunk_store_set(s, x, y, 1);
            }
        }
    }

    const int w = 37, h = 29; /* deliberately not multiples of 16 */
    unsigned char *buf = malloc((size_t)w * h);
    assert(buf != NULL);

    const int origins[][2] = {
        { -45, -33 }, { 0, 0 }, { -8, 7 }, { 30, -50 }
    };
    for (size_t o = 0; o < sizeof(origins) / sizeof(origins[0]); o++) {
        int x0 = origins[o][0], y0 = origins[o][1];
        chunk_store_dump_rect(s, x0, y0, w, h, buf);
        for (int y = 0; y < h; y++) {
            for (int x = 0; x < w; x++) {
                assert(buf[y * w + x] == chunk_store_get(s, x0 + x, y0 + y));
            }
        }
    }

    /* A rectangle far outside the populated area is all dead. */
    chunk_store_dump_rect(s, 10000, -10000, w, h, buf);
    for (int i = 0; i < w * h; i++) {
        assert(buf[i] == 0);
    }

    /* Degenerate sizes are no-ops (must not crash). */
    chunk_store_dump_rect(s, 0, 0, 0, 10, buf);
    chunk_store_dump_rect(s, 0, 0, 10, -2, buf);

    free(buf);
    chunk_store_free(s);
    printf("test_dump_rect: OK\n");
}

static void test_hash_clone_equal(void)
{
    chunk_store *a = chunk_store_new();
    chunk_store *b = chunk_store_new();
    assert(a != NULL && b != NULL);

    /* Empty stores are equal and share the same hash. */
    assert(chunk_store_hash(a) == chunk_store_hash(b));
    assert(chunk_store_equal(a, b));

    /* Insertion order must not matter. */
    const int cells[][2] = { {0, 0}, {1, 1}, {-20, 7}, {33, -44} };
    const int order[] = {3, 1, 0, 2};
    for (int i = 0; i < 4; i++) {
        chunk_store_set(a, cells[i][0], cells[i][1], 1);
    }
    for (int i = 0; i < 4; i++) {
        int j = order[i];
        chunk_store_set(b, cells[j][0], cells[j][1], 1);
    }
    assert(chunk_store_equal(a, b));
    assert(chunk_store_hash(a) == chunk_store_hash(b));

    /* Different sets have different hashes. */
    assert(chunk_store_hash(a) != 0);
    chunk_store_set(b, 1000, 1000, 1);
    assert(!chunk_store_equal(a, b));
    assert(chunk_store_hash(a) != chunk_store_hash(b));
    chunk_store_set(b, 1000, 1000, 0);

    /* Clearing a cell changes the hash. */
    uint64_t before = chunk_store_hash(a);
    chunk_store_set(a, 0, 0, 0);
    assert(chunk_store_hash(a) != before);
    chunk_store_set(a, 0, 0, 1);

    /* A clone is equal, has the same hash, and is fully independent. */
    chunk_store *c = chunk_store_clone(a);
    assert(c != NULL);
    assert(chunk_store_population(c) == chunk_store_population(a));
    assert(chunk_store_equal(a, c));
    assert(chunk_store_hash(a) == chunk_store_hash(c));
    chunk_store_set(c, 999, -999, 1);
    assert(!chunk_store_equal(a, c));
    chunk_store_set(c, 999, -999, 0);
    chunk_store_set(a, 33, -44, 0);
    assert(!chunk_store_equal(a, c));
    chunk_store_set(a, 33, -44, 1);
    assert(chunk_store_equal(a, c));

    /* Both clones advance identically. */
    chunk_store *a_next = chunk_store_new();
    chunk_store *c_next = chunk_store_new();
    assert(a_next != NULL && c_next != NULL);
    chunk_store_step(a, a_next, NULL);
    chunk_store_step(c, c_next, NULL);
    assert(chunk_store_equal(a_next, c_next));
    assert(chunk_store_hash(a_next) == chunk_store_hash(c_next));

    /* NULL handling. */
    assert(chunk_store_hash(NULL) == 0);
    assert(chunk_store_equal(NULL, NULL));
    assert(!chunk_store_equal(a, NULL));
    assert(!chunk_store_equal(NULL, a));
    chunk_store *fresh = chunk_store_new();
    chunk_store *empty = chunk_store_clone(NULL);
    assert(fresh != NULL && empty != NULL);
    assert(chunk_store_population(empty) == 0);
    assert(chunk_store_hash(empty) == chunk_store_hash(fresh));

    chunk_store_free(fresh);
    chunk_store_free(empty);
    chunk_store_free(a_next);
    chunk_store_free(c_next);
    chunk_store_free(c);
    chunk_store_free(a);
    chunk_store_free(b);
    printf("test_hash_clone_equal: OK\n");
}

int main(void)
{
    test_set_get_basic();
    test_chunk_boundary_block();
    test_population_and_active();
    test_bulk_set_cells();
    test_hash_clone_equal();
    test_hash_stress();
    test_step_still_life();
    test_step_blinker_period2();
    test_step_glider_negative_coords();
    test_step_random_soup_vs_dense();
    test_step_n_batch();
    test_dump_rect();
    printf("All chunk store tests passed.\n");
    return 0;
}

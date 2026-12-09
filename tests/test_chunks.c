/*
 * test_chunks.c -- Tests for the sparse chunk store.
 *
 * Assert-based tests covering:
 *   - set/get at arbitrary (including negative) coordinates
 *   - patterns spanning chunk boundaries
 *   - incremental population and active-chunk accounting
 *   - hash table correctness and resizing under load
 *
 * Exit code 0 = all tests passed, 1 = failure.
 */

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

#include "chunks.h"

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

int main(void)
{
    test_set_get_basic();
    test_chunk_boundary_block();
    test_population_and_active();
    test_hash_stress();
    printf("All chunk store tests passed.\n");
    return 0;
}

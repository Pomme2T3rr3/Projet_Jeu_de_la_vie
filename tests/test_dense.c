/*
 * test_dense.c -- Tests for the dense reference grid.
 *
 * Simple assert-based tests, no external framework:
 *   - still life (block) is stable
 *   - blinker oscillates with period 2
 *   - glider translates by one cell per 4 generations
 *   - population counting
 *
 * Exit code 0 = all tests passed, 1 = failure.
 */

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

#include "dense.h"

/* Place a pattern given as rows of 'X'/'.' strings at (ox, oy). */
static void place_pattern(dense_grid *g, int ox, int oy, const char **rows, int nrows)
{
    for (int r = 0; r < nrows; r++) {
        for (int c = 0; rows[r][c] != '\0'; c++) {
            if (rows[r][c] == 'X') {
                dense_set(g, ox + c, oy + r, 1);
            }
        }
    }
}

static int get_pattern_matches(dense_grid *g, int ox, int oy, const char **rows, int nrows)
{
    for (int r = 0; r < nrows; r++) {
        for (int c = 0; rows[r][c] != '\0'; c++) {
            int expect = (rows[r][c] == 'X') ? 1 : 0;
            if (dense_get(g, ox + c, oy + r) != expect) {
                return 0;
            }
        }
    }
    return 1;
}

static void test_block_still_life(void)
{
    const char *block[] = {
        "XX",
        "XX",
    };

    dense_grid g;
    assert(dense_new(&g, 32, 32) == 0);

    place_pattern(&g, 10, 10, block, 2);
    assert(dense_population(&g) == 4);

    for (int i = 0; i < 5; i++) {
        dense_step(&g);
        assert(dense_population(&g) == 4);
    }
    assert(get_pattern_matches(&g, 10, 10, block, 2));

    dense_free(&g);
    printf("test_block_still_life: OK\n");
}

static void test_blinker_period2(void)
{
    const char *blink_h[] = { "XXX" };        /* horizontal phase */
    const char *blink_v[] = { "X", "X", "X" }; /* vertical phase */

    dense_grid g;
    assert(dense_new(&g, 32, 32) == 0);

    place_pattern(&g, 14, 15, blink_h, 1);
    assert(dense_population(&g) == 3);

    for (int i = 0; i < 10; i++) {
        dense_step(&g);
        if (i % 2 == 0) {
            /* After an odd number of steps the blinker is vertical,
             * centered on the pivot cell (15, 15). */
            assert(get_pattern_matches(&g, 15, 14, blink_v, 3));
        } else {
            /* Back to the horizontal phase after an even number of steps. */
            assert(get_pattern_matches(&g, 14, 15, blink_h, 1));
        }
    }

    dense_free(&g);
    printf("test_blinker_period2: OK\n");
}

static void test_glider_moves(void)
{
    /* Classic glider: moves (+1, +1) every 4 generations (y grows down). */
    const char *glider[] = {
        ".X.",
        "..X",
        "XXX",
    };

    dense_grid g;
    assert(dense_new(&g, 32, 32) == 0);

    place_pattern(&g, 5, 5, glider, 3);
    assert(dense_population(&g) == 5);

    for (int gen = 1; gen <= 8; gen++) {
        dense_step(&g);
        /* The glider returns to its original shape every 4 generations,
         * translated by (+1, +1) each time (y grows downward). */
        if (gen % 4 == 0) {
            int offset = gen / 4;
            assert(get_pattern_matches(&g, 5 + offset, 5 + offset, glider, 3));
        }
    }

    dense_free(&g);
    printf("test_glider_moves: OK\n");
}

static void test_population(void)
{
    dense_grid g;
    assert(dense_new(&g, 16, 16) == 0);
    assert(dense_population(&g) == 0);

    dense_set(&g, 0, 0, 1);
    dense_set(&g, 15, 15, 1);
    dense_set(&g, 8, 8, 1);
    assert(dense_population(&g) == 3);

    dense_free(&g);
    printf("test_population: OK\n");
}

int main(void)
{
    test_block_still_life();
    test_blinker_period2();
    test_glider_moves();
    test_population();
    printf("All dense tests passed.\n");
    return 0;
}
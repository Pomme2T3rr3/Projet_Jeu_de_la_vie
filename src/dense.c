/*
 * dense.c -- Dense rectangular grid reference implementation.
 *
 * Conway rule B3/S23 on a finite rectangle: cells outside the rectangle
 * are dead and never come alive. Used to cross-check the sparse engine.
 */

#include "dense.h"

#include <stdlib.h>
#include <string.h>

int dense_new(dense_grid *g, int w, int h)
{
    if (g == NULL || w <= 0 || h <= 0) {
        return -1;
    }

    size_t n = (size_t)w * (size_t)h;
    g->w = w;
    g->h = h;
    g->cells = malloc(n);
    g->scratch = NULL;
    if (g->cells == NULL) {
        g->w = g->h = 0;
        return -1;
    }
    memset(g->cells, 0, n);

    g->scratch = malloc(n);
    if (g->scratch == NULL) {
        free(g->cells);
        g->cells = NULL;
        g->w = g->h = 0;
        return -1;
    }
    return 0;
}

void dense_free(dense_grid *g)
{
    if (g == NULL) {
        return;
    }
    free(g->cells);
    free(g->scratch);
    g->cells = NULL;
    g->scratch = NULL;
    g->w = g->h = 0;
}

int dense_get(const dense_grid *g, int x, int y)
{
    if (g == NULL || x < 0 || y < 0 || x >= g->w || y >= g->h) {
        return 0;
    }
    return g->cells[(size_t)y * (size_t)g->w + (size_t)x] != 0;
}

void dense_set(dense_grid *g, int x, int y, int alive)
{
    if (g == NULL || x < 0 || y < 0 || x >= g->w || y >= g->h) {
        return;
    }
    g->cells[(size_t)y * (size_t)g->w + (size_t)x] = alive ? 1 : 0;
}

/*
 * Count the 8 neighbors of cell (x, y) using the dense grid itself.
 * Out-of-bounds neighbors count as dead.
 */
static int count_neighbors(const dense_grid *g, int x, int y)
{
    int n = 0;
    for (int dy = -1; dy <= 1; dy++) {
        for (int dx = -1; dx <= 1; dx++) {
            if (dx == 0 && dy == 0) {
                continue;
            }
            n += dense_get(g, x + dx, y + dy);
        }
    }
    return n;
}

void dense_step(dense_grid *g)
{
    if (g == NULL || g->cells == NULL) {
        return;
    }

    for (int y = 0; y < g->h; y++) {
        for (int x = 0; x < g->w; x++) {
            int n = count_neighbors(g, x, y);
            int alive = dense_get(g, x, y);
            int next;
            if (alive) {
                /* A live cell survives with 2 or 3 neighbors. */
                next = (n == 2 || n == 3);
            } else {
                /* A dead cell is born with exactly 3 neighbors. */
                next = (n == 3);
            }
            g->scratch[(size_t)y * (size_t)g->w + (size_t)x] = next ? 1 : 0;
        }
    }

    /* Swap current and scratch buffers. */
    uint8_t *tmp = g->cells;
    g->cells = g->scratch;
    g->scratch = tmp;
}

int dense_population(const dense_grid *g)
{
    if (g == NULL || g->cells == NULL) {
        return 0;
    }
    int pop = 0;
    size_t n = (size_t)g->w * (size_t)g->h;
    for (size_t i = 0; i < n; i++) {
        pop += g->cells[i] != 0;
    }
    return pop;
}

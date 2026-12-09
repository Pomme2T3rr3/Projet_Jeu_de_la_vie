/*
 * dense.h -- Dense rectangular grid, used as a reference implementation.
 *
 * A dense grid is a fixed w*h rectangle of cells (0 = dead, 1 = alive).
 * Cells outside the rectangle are considered dead. It serves to validate
 * the sparse chunk engine during development and testing.
 */

#ifndef DENSE_H
#define DENSE_H

#include <stdint.h>

typedef struct {
    int w;             /* width in cells */
    int h;             /* height in cells */
    uint8_t *cells;    /* w*h entries, row-major, y grows downward */
    uint8_t *scratch;  /* w*h scratch buffer for stepping */
} dense_grid;

/* Allocate a grid filled with dead cells. Returns 0 on success, -1 on error. */
int dense_new(dense_grid *g, int w, int h);

/* Free all memory owned by the grid. */
void dense_free(dense_grid *g);

/* Get cell state: 0 (dead) or 1 (alive). Out of bounds reads as dead. */
int dense_get(const dense_grid *g, int x, int y);

/* Set cell state to alive (1) or dead (0). Out of bounds writes are ignored. */
void dense_set(dense_grid *g, int x, int y, int alive);

/* Advance one generation in place (Conway rule B3/S23). */
void dense_step(dense_grid *g);

/* Count alive cells in the whole grid. */
int dense_population(const dense_grid *g);

#endif /* DENSE_H */

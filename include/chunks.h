/*
 * chunks.h -- Sparse infinite grid made of 16x16 chunks.
 *
 * The store maps unbounded integer coordinates (x, y) to 16x16 chunks of
 * 256 bits each. Only chunks containing at least one alive cell exist in
 * the hash table; empty chunks are recycled through a free list (pool).
 *
 * Coordinates may be any int; the grid extends in all four directions.
 */

#ifndef CHUNKS_H
#define CHUNKS_H

#include <stdint.h>

#include "rule.h"

typedef struct chunk_store chunk_store;

/* Create an empty store. Returns NULL on allocation failure. */
chunk_store *chunk_store_new(void);

/* Free the store and every chunk it owns. */
void chunk_store_free(chunk_store *s);

/* Read a cell: 0 (dead) or 1 (alive). Any integer coordinates. */
int chunk_store_get(const chunk_store *s, int x, int y);

/* Write a cell (alive: 0 or 1). Any integer coordinates. */
void chunk_store_set(chunk_store *s, int x, int y, int alive);

/* Set many cells alive in one call. `cells` holds 2*n ints laid out as
 * x0, y0, x1, y1, ... (the flat layout produced by an RLE/pattern
 * parser). Equivalent to n calls to chunk_store_set(..., 1), but the
 * per-call overhead is paid once. Duplicate cells are harmless.
 * Returns the number of cells that changed from dead to alive, 0 for
 * invalid arguments or n <= 0, or -1 if a chunk allocation fails (the
 * store may then hold a partial load). */
long chunk_store_set_cells(chunk_store *s, const int *cells, long n);

/* Total number of alive cells, maintained incrementally. */
long chunk_store_population(const chunk_store *s);

/* Advance one generation: cells in `cur` are stepped with the given rule
 * and the result is written into `next` (double buffering). `rule` is a
 * rule_fn; NULL selects the built-in B3/S23 Life rule. `cur` and `next`
 * must be two distinct stores; `next` is fully reset by the call. */
void chunk_store_step(chunk_store *cur, chunk_store *next, rule_fn rule);

/* Advance up to `count` generations in one call and update both store
 * pointers so that, after the call, *cur holds the latest generation and
 * *next the spare buffer. Returns the number of generations actually
 * computed (0 when an argument is invalid). This avoids one FFI/Python
 * call per generation when running a simulation at high speed. */
long chunk_store_step_n(chunk_store **cur, chunk_store **next, rule_fn rule,
                        long count);

/* Built-in B/S variants: same contract, but the rule is an outer-totalistic
 * birth/survival mask pair evaluated natively in C. Life (B3/S23) still uses
 * the SWAR fast path. `rule` must not be NULL. */
void chunk_store_step_bs(chunk_store *cur, chunk_store *next,
                         const life_bs_rule *rule);

long chunk_store_step_bs_n(chunk_store **cur, chunk_store **next,
                           const life_bs_rule *rule, long count);

/* Number of non-empty chunks currently stored. */
int chunk_store_active_chunks(const chunk_store *s);

/* Visit every alive cell exactly once, in arbitrary order. */
void chunk_store_for_each(const chunk_store *s,
                          void (*cb)(int x, int y, void *ctx), void *ctx);

/* Order-independent 64-bit hash of the alive-cell set. Equal stores always
 * hash equal; two different stores collide with probability 2^-64. The
 * population is mixed in as well. NULL hashes to 0. Intended for cycle
 * detection (compare the hash of successive generations). */
uint64_t chunk_store_hash(const chunk_store *s);

/* Deep copy of a store (same alive cells, independent allocations).
 * Returns NULL on allocation failure; NULL clones as an empty store. */
chunk_store *chunk_store_clone(const chunk_store *s);

/* 1 when both stores hold exactly the same alive cells, 0 otherwise.
 * Two NULL stores are considered equal. */
int chunk_store_equal(const chunk_store *a, const chunk_store *b);

/* Dump a rectangular region into a caller-provided byte buffer:
 * out[(y - y0) * w + (x - x0)] is 1 for an alive cell, 0 otherwise,
 * for every cell of the rectangle [x0, x0+w) x [y0, y0+h).
 * `out` must hold w*h bytes; it is fully overwritten (cells outside the
 * populated area read as dead). Intended for fast GUI rendering. */
void chunk_store_dump_rect(const chunk_store *s, int x0, int y0, int w, int h,
                           unsigned char *out);

#endif /* CHUNKS_H */

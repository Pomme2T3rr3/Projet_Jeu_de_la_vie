/*
 * bench.c -- Throughput benchmark for the sparse chunk engine.
 *
 * Measures generations per second for three workloads:
 *   - a small glider (sparse, cost proportional to alive cells)
 *   - a random soup (dense, population declines as it stabilises)
 *   - a periodic tiling of blinkers (stable population)
 *
 * Build and run: mingw32-make bench && bin/bench.exe
 */

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#include "chunks.h"

static double now_sec(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static uint64_t rng_next(uint64_t *state)
{
    *state = *state * 6364136223846793005ULL + 1442695040888963407ULL;
    return *state;
}

static void run_case(const char *name, chunk_store *cur, chunk_store *next,
                     int gens)
{
    double t0 = now_sec();
    for (int g = 0; g < gens; g++) {
        chunk_store_step(cur, next, NULL);
        chunk_store *tmp = cur;
        cur = next;
        next = tmp;
    }
    double dt = now_sec() - t0;
    long pop = chunk_store_population(cur);
    printf("%-26s %7d gen  %8.4f s  %10.0f gen/s  final pop %ld\n",
           name, gens, dt, (double)gens / dt, pop);
}

static void bench_glider(void)
{
    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    if (cur == NULL || next == NULL) {
        exit(1);
    }
    chunk_store_set(cur, 1, 0, 1);
    chunk_store_set(cur, 2, 1, 1);
    chunk_store_set(cur, 0, 2, 1);
    chunk_store_set(cur, 1, 2, 1);
    chunk_store_set(cur, 2, 2, 1);
    run_case("glider (5 cells)", cur, next, 200000);
    chunk_store_free(cur);
    chunk_store_free(next);
}

static void bench_soup(void)
{
    const int w = 256, h = 256;
    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    if (cur == NULL || next == NULL) {
        exit(1);
    }
    uint64_t seed = 123456789ULL;
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            if (rng_next(&seed) % 100 < 30) { /* ~30% density */
                chunk_store_set(cur, x, y, 1);
            }
        }
    }
    run_case("soup 256x256 (~30%)", cur, next, 200);
    chunk_store_free(cur);
    chunk_store_free(next);
}

static void bench_blinkers(void)
{
    /* Blinkers tiled every 8 cells never interact with each other, so
     * the population stays constant: a stable throughput measure. */
    const int w = 128, h = 128, step = 8;
    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    if (cur == NULL || next == NULL) {
        exit(1);
    }
    for (int y = 4; y < h - 4; y += step) {
        for (int x = 4; x < w - 4; x += step) {
            chunk_store_set(cur, x, y - 1, 1);
            chunk_store_set(cur, x, y, 1);
            chunk_store_set(cur, x, y + 1, 1);
        }
    }
    run_case("blinkers 128x128", cur, next, 500);
    chunk_store_free(cur);
    chunk_store_free(next);
}

int main(void)
{
    printf("Sparse chunk engine benchmark (B3/S23)\n");
    bench_glider();
    bench_soup();
    bench_blinkers();
    return 0;
}

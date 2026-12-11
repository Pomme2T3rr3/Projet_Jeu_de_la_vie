/*
 * test_rule.c -- Tests for dynamic rule loading.
 *
 * Assert-based tests covering:
 *   - built-in rule via rule_module_open(NULL)
 *   - loading a rule DLL (HighLife B36/S23) and running the sparse
 *     chunk engine with it, compared against a local dense reference
 *   - the DLL rule really differs from the built-in Life rule
 *   - error paths (missing file, not a library, NULL handle)
 *
 * Exit code 0 = all tests passed, 1 = failure.
 */

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "chunks.h"
#include "dense.h"
#include "rule.h"

/*
 * Step a dense grid with an arbitrary rule, writing into a second grid
 * (two-grid swap avoids reading cells that were just overwritten).
 * The engine enforces "all-dead neighborhood => dead center"; the
 * reference mirrors that defensively.
 */
static void dense_step_rule(dense_grid *src, dense_grid *dst, rule_fn rule)
{
    int w = src->w, h = src->h;
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            int c[9];
            int k = 0;
            int all_dead = 1;
            for (int dy = -1; dy <= 1; dy++) {
                for (int dx = -1; dx <= 1; dx++) {
                    c[k++] = dense_get(src, x + dx, y + dy) ? 1 : 0;
                    if (dx != 0 || dy != 0) {
                        if (c[k - 1]) {
                            all_dead = 0;
                        }
                    }
                }
            }
            int next = rule(c) ? 1 : 0;
            if (all_dead) {
                next = 0;
            }
            dense_set(dst, x, y, next);
        }
    }
}

static void dense_swap(dense_grid *a, dense_grid *b)
{
    dense_grid tmp = *a;
    *a = *b;
    *b = tmp;
}

/* Locate the test rule shared library; the test runs from the project root
 * (make) or from bin/ (manual). The directory of the test executable is
 * tried as well, so a sanitizer build in bin/san/ finds its own copy. Every
 * platform suffix is listed so the same source builds on Windows, Linux and
 * macOS. */
static const char *g_argv0 = NULL;

static const char *find_rule_dll(void)
{
    static char path[1024];
    const char *from_env = getenv("RULE_HIGHLIFE");
    if (from_env != NULL && *from_env != '\0') {
        FILE *fp = fopen(from_env, "rb");
        if (fp != NULL) {
            fclose(fp);
            return from_env;
        }
    }

    if (g_argv0 != NULL) {
        const char *slash = strrchr(g_argv0, '/');
#ifdef _WIN32
        const char *backslash = strrchr(g_argv0, '\\');
        if (backslash != NULL && (slash == NULL || backslash > slash)) {
            slash = backslash;
        }
#endif
        if (slash != NULL) {
            const char *suffixes[] = { ".dll", ".so", ".dylib" };
            for (size_t i = 0;
                 i < sizeof(suffixes) / sizeof(suffixes[0]); i++) {
                int n = snprintf(path, sizeof(path), "%.*s/rule_highlife%s",
                                 (int)(slash - g_argv0), g_argv0,
                                 suffixes[i]);
                if (n > 0 && (size_t)n < sizeof(path)) {
                    FILE *fp = fopen(path, "rb");
                    if (fp != NULL) {
                        fclose(fp);
                        return path;
                    }
                }
            }
        }
    }

    const char *candidates[] = { "bin/rule_highlife.dll",
                                 "rule_highlife.dll",
                                 "bin/rule_highlife.so",
                                 "rule_highlife.so",
                                 "bin/rule_highlife.dylib",
                                 "rule_highlife.dylib" };
    for (size_t i = 0; i < sizeof(candidates) / sizeof(candidates[0]); i++) {
        FILE *fp = fopen(candidates[i], "rb");
        if (fp != NULL) {
            fclose(fp);
            return candidates[i];
        }
    }
    return NULL;
}

static void test_builtin_rule(void)
{
    rule_module *m = rule_module_open(NULL);
    assert(m != NULL);
    rule_fn f = rule_module_get(m);
    assert(f != NULL);

    int dead[9] = { 0 };
    assert(f(dead) == 0);  /* all-dead => dead center */

    /* B3/S23 semantics on explicit neighborhoods. */
    int three_nb[9] = { 1, 1, 1, 0, 0, 0, 0, 0, 0 }; /* dead, 3 alive */
    assert(f(three_nb) == 1);                          /* birth */

    int two_nb[9] = { 1, 1, 0, 0, 1, 0, 0, 0, 0 };    /* alive, 2 alive */
    assert(f(two_nb) == 1);                              /* survival */

    int four_nb[9] = { 1, 1, 1, 1, 1, 0, 0, 0, 0 };    /* alive, 4 alive */
    assert(f(four_nb) == 0);                               /* crowding */

    rule_module_close(m);
    rule_module_close(NULL); /* safe on NULL */
    assert(rule_module_get(NULL) == NULL);
    printf("test_builtin_rule: OK\n");
}

static void test_highlife_engine_vs_reference(void)
{
    const char *dll = find_rule_dll();
    if (dll == NULL) {
        fprintf(stderr,
                "test_rule: rule_highlife shared library not found; run "
                "from the project root or from bin/\n");
        exit(1);
    }

    rule_module *mod = rule_module_open(dll);
    assert(mod != NULL);
    rule_fn hl = rule_module_get(mod);
    assert(hl != NULL);

    /* The DLL rule must really be HighLife (B36), not the built-in
     * Life rule: a dead cell with exactly 6 neighbours is born. */
    int six_nb[9] = { 1, 1, 1, 1, 0, 1, 1, 0, 0 }; /* dead, 6 alive */
    assert(hl(six_nb) == 1);
    int dead[9] = { 0 };
    assert(hl(dead) == 0);

    /* Deterministic random soup, stepped on both engines. Conway cells
     * spread at most one cell per generation, so with margin > number
     * of generations no cell can leave the dense rectangle and the
     * infinite chunk store agrees with the finite grid everywhere. */
    const int w = 128, h = 128;
    const int margin = 48;
    const int gens = 40;

    dense_grid ref_a, ref_b;
    assert(dense_new(&ref_a, w, h) == 0);
    assert(dense_new(&ref_b, w, h) == 0);

    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    assert(cur != NULL && next != NULL);

    uint64_t seed = 123456789ULL;
    for (int y = margin; y < h - margin; y++) {
        for (int x = margin; x < w - margin; x++) {
            seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
            int alive = (int)((seed >> 40) & 1); /* ~50% density */
            dense_set(&ref_a, x, y, alive);
            chunk_store_set(cur, x, y, alive);
        }
    }

    for (int gen = 0; gen < gens; gen++) {
        chunk_store_step(cur, next, hl);
        chunk_store *tmp = cur;
        cur = next;
        next = tmp;
        dense_step_rule(&ref_a, &ref_b, hl);
        dense_swap(&ref_a, &ref_b);
        if (chunk_store_population(cur) != dense_population(&ref_a)) {
            fprintf(stderr, "HighLife divergence at gen %d: chunk=%ld dense=%d\n",
                    gen, chunk_store_population(cur), dense_population(&ref_a));
            break;
        }
    }
    assert(chunk_store_population(cur) == dense_population(&ref_a));

    /* Full cell-by-cell parity on the final generation. */
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            assert(chunk_store_get(cur, x, y) == dense_get(&ref_a, x, y));
        }
    }

    chunk_store_free(cur);
    chunk_store_free(next);
    dense_free(&ref_a);
    dense_free(&ref_b);
    rule_module_close(mod);
    printf("test_highlife_engine_vs_reference: OK\n");
}

static void test_highlife_differs_from_life(void)
{
    /* The same soup under the DLL rule (HighLife) and under the
     * built-in Life rule must diverge: B6 births make HighLife grow
     * faster. This proves the engine actually uses the loaded rule. */
    const char *dll = find_rule_dll();
    if (dll == NULL) {
        fprintf(stderr,
                "test_rule: rule_highlife shared library not found; run "
                "from the project root or from bin/\n");
        exit(1);
    }
    rule_module *mod = rule_module_open(dll);
    assert(mod != NULL);
    rule_fn hl = rule_module_get(mod);

    const int w = 64, h = 64;
    const int margin = 16;

    dense_grid life_grid;
    assert(dense_new(&life_grid, w, h) == 0);

    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    assert(cur != NULL && next != NULL);

    uint64_t seed = 123456789ULL;
    for (int y = margin; y < h - margin; y++) {
        for (int x = margin; x < w - margin; x++) {
            seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
            int alive = (int)((seed >> 40) & 1);
            dense_set(&life_grid, x, y, alive);
            chunk_store_set(cur, x, y, alive);
        }
    }

    int differ = 0;
    for (int gen = 0; gen < 20; gen++) {
        chunk_store_step(cur, next, hl);
        chunk_store *tmp = cur;
        cur = next;
        next = tmp;
        dense_step(&life_grid); /* built-in B3/S23 */
        if (chunk_store_population(cur) != dense_population(&life_grid)) {
            differ = 1;
            break;
        }
    }
    assert(differ);

    chunk_store_free(cur);
    chunk_store_free(next);
    dense_free(&life_grid);
    rule_module_close(mod);
    printf("test_highlife_differs_from_life: OK\n");
}

static void dense_step_bs(dense_grid *src, dense_grid *dst,
                          const life_bs_rule *rule)
{
    int w = src->w, h = src->h;
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            int c[9];
            int k = 0;
            int all_dead = 1;
            for (int dy = -1; dy <= 1; dy++) {
                for (int dx = -1; dx <= 1; dx++) {
                    c[k++] = dense_get(src, x + dx, y + dy) ? 1 : 0;
                    if ((dx != 0 || dy != 0) && c[k - 1]) {
                        all_dead = 0;
                    }
                }
            }
            int next = life_bs_eval(rule, c) ? 1 : 0;
            if (all_dead) {
                next = 0;
            }
            dense_set(dst, x, y, next);
        }
    }
}

static void test_bs_parser(void)
{
    life_bs_rule r;
    char buf[32];

    assert(life_bs_parse(&r, "B3/S23") == 0);
    assert(r.birth == 0x08u);
    assert(r.survive == 0x0Cu);
    assert(life_bs_is_life(&r));

    assert(life_bs_parse(&r, " b36 / s23 ") == 0);
    assert(r.birth == 0x48u);
    assert(r.survive == 0x0Cu);
    assert(!life_bs_is_life(&r));

    assert(life_bs_parse(&r, "B/S") == 0);
    assert(r.birth == 0 && r.survive == 0);

    assert(life_bs_parse(&r, "B012345678/S012345678") == 0);
    assert(r.birth == 0x1FFu && r.survive == 0x1FFu);

    assert(life_bs_parse(&r, "") == -1);
    assert(life_bs_parse(&r, "3/23") == -1);
    assert(life_bs_parse(&r, "B9/S23") == -1);
    assert(life_bs_parse(&r, "B33/S23") == -1);
    assert(life_bs_parse(&r, "B3S23") == -1);
    assert(life_bs_parse(&r, "B3/S23x") == -1);
    assert(life_bs_parse(NULL, "B3/S23") == -1);
    assert(life_bs_parse(&r, NULL) == -1);

    assert(life_bs_parse(&r, "B36/S23") == 0);
    assert(strcmp(life_bs_format(&r, buf, sizeof(buf)), "B36/S23") == 0);
    assert(life_bs_parse(&r, "B3/S23") == 0);
    assert(strcmp(life_bs_format(&r, buf, sizeof(buf)), "B3/S23") == 0);

    printf("test_bs_parser: OK\n");
}

static void test_bs_engine_vs_reference(void)
{
    life_bs_rule hl;
    assert(life_bs_parse(&hl, "B36/S23") == 0);

    const int w = 96, h = 96;
    const int margin = 24;
    const int gens = 30;

    dense_grid ref_a, ref_b;
    assert(dense_new(&ref_a, w, h) == 0);
    assert(dense_new(&ref_b, w, h) == 0);
    chunk_store *cur = chunk_store_new();
    chunk_store *next = chunk_store_new();
    assert(cur != NULL && next != NULL);

    uint64_t seed = 987654321ULL;
    for (int y = margin; y < h - margin; y++) {
        for (int x = margin; x < w - margin; x++) {
            seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
            int alive = (int)((seed >> 40) & 1);
            dense_set(&ref_a, x, y, alive);
            chunk_store_set(cur, x, y, alive);
        }
    }

    for (int gen = 0; gen < gens; gen++) {
        chunk_store_step_bs(cur, next, &hl);
        chunk_store *tmp = cur;
        cur = next;
        next = tmp;
        dense_step_bs(&ref_a, &ref_b, &hl);
        dense_swap(&ref_a, &ref_b);
        if (chunk_store_population(cur) != dense_population(&ref_a)) {
            fprintf(stderr, "B/S divergence at gen %d: chunk=%ld dense=%d\n",
                    gen, chunk_store_population(cur),
                    dense_population(&ref_a));
            break;
        }
    }
    assert(chunk_store_population(cur) == dense_population(&ref_a));
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            assert(chunk_store_get(cur, x, y) == dense_get(&ref_a, x, y));
        }
    }

    chunk_store_free(cur);
    chunk_store_free(next);
    dense_free(&ref_a);
    dense_free(&ref_b);
    printf("test_bs_engine_vs_reference: OK\n");
}

static void test_bs_step_n_swap(void)
{
    life_bs_rule life;
    assert(life_bs_parse(&life, "B3/S23") == 0);

    chunk_store *a = chunk_store_new();
    chunk_store *b = chunk_store_new();
    assert(a != NULL && b != NULL);
    chunk_store_set(a, 0, 0, 1);
    chunk_store_set(a, 1, 0, 1);
    chunk_store_set(a, 2, 0, 1); /* blinker */

    chunk_store *cur = a, *next = b;
    assert(chunk_store_step_bs_n(&cur, &next, &life, 2) == 2);
    assert(chunk_store_population(cur) == 3);
    assert(chunk_store_get(cur, 0, 0) == 1);
    assert(chunk_store_get(cur, 1, 0) == 1);
    assert(chunk_store_get(cur, 2, 0) == 1);
    assert(chunk_store_get(cur, 1, -1) == 0);
    assert(chunk_store_get(cur, 1, 1) == 0);

    assert(chunk_store_step_bs_n(NULL, &next, &life, 1) == 0);
    assert(chunk_store_step_bs_n(&cur, &next, NULL, 1) == 0);
    assert(chunk_store_step_bs_n(&cur, &next, &life, -1) == 0);

    chunk_store_free(cur);
    chunk_store_free(next);
    printf("test_bs_step_n_swap: OK\n");
}

static void test_error_paths(void)
{
    /* Missing file. */
    assert(rule_module_open("no_such_rule_library_xyz.dll") == NULL);

    /* A file that is not a library. */
    FILE *fp = fopen("rule_test_tmp.notalib", "wb");
    assert(fp != NULL);
    fputs("this is not a shared library\n", fp);
    fclose(fp);
    assert(rule_module_open("rule_test_tmp.notalib") == NULL);
    remove("rule_test_tmp.notalib");

    printf("test_error_paths: OK\n");
}

int main(int argc, char **argv)
{
    g_argv0 = (argc > 0) ? argv[0] : NULL;
    test_builtin_rule();
    test_bs_parser();
    test_bs_engine_vs_reference();
    test_bs_step_n_swap();
    test_highlife_engine_vs_reference();
    test_highlife_differs_from_life();
    test_error_paths();
    printf("All rule tests passed.\n");
    return 0;
}

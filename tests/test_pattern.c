/*
 * test_pattern.c -- Tests for the pattern file formats.
 *
 * Covers:
 *   - the subject's dense example bytes decoding to a glider
 *   - sparse loading with mixed whitespace and negative coordinates
 *   - sparse and dense round-trips (dense translation to (0,0))
 *   - cross-format equivalence
 *   - error cases: missing file, bad magic, truncation, bad count
 *   - dense save rejecting bounding boxes larger than 255x255
 *   - a 100k-cell soup round-trip
 *
 * Exit code 0 = all tests passed, 1 = failure.
 */

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

#include "chunks.h"
#include "pattern.h"

static const char *TMP_SPARSE = "pattern_test_tmp.sparse";
static const char *TMP_DENSE = "pattern_test_tmp.dense";
static const char *TMP_BAD = "pattern_test_tmp.bad";

static void write_file_bytes(const char *path, const void *data, size_t len)
{
    FILE *fp = fopen(path, "wb");
    assert(fp != NULL);
    assert(fwrite(data, 1, len, fp) == len);
    assert(fclose(fp) == 0);
}

static void write_file_text(const char *path, const char *text)
{
    FILE *fp = fopen(path, "wb");
    assert(fp != NULL);
    assert(fputs(text, fp) >= 0);
    assert(fclose(fp) == 0);
}

static int file_size(const char *path)
{
    FILE *fp = fopen(path, "rb");
    if (fp == NULL) {
        return -1;
    }
    assert(fseek(fp, 0, SEEK_END) == 0);
    long n = ftell(fp);
    assert(fclose(fp) == 0);
    return (int)n;
}

/* Compare two stores cell by cell (population + membership). */
typedef struct {
    const chunk_store *other;
    int mismatch;
} check_ctx;

static void check_cb(int x, int y, void *ctx)
{
    check_ctx *c = ctx;
    if (chunk_store_get(c->other, x, y) == 0) {
        c->mismatch = 1;
    }
}

static int stores_equal(const chunk_store *a, const chunk_store *b)
{
    if (chunk_store_population(a) != chunk_store_population(b)) {
        return 0;
    }
    check_ctx ctx = {b, 0};
    chunk_store_for_each(a, check_cb, &ctx);
    return ctx.mismatch == 0;
}

/* The subject's dense example: 'D' 03 03 E2 01 is a 3x3 glider:
 *     .X.
 *     ..X
 *     XXX
 */
static void test_dense_example_glider(void)
{
    const unsigned char data[5] = {0x44, 0x03, 0x03, 0xE2, 0x01};
    write_file_bytes(TMP_DENSE, data, sizeof(data));

    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    assert(pattern_load(TMP_DENSE, s) == 0);
    assert(chunk_store_population(s) == 5);

    /* Glider cells: (1,0), (2,1), (0,2), (1,2), (2,2). */
    assert(chunk_store_get(s, 1, 0) == 1);
    assert(chunk_store_get(s, 2, 1) == 1);
    assert(chunk_store_get(s, 0, 2) == 1);
    assert(chunk_store_get(s, 1, 2) == 1);
    assert(chunk_store_get(s, 2, 2) == 1);

    /* Neighbours outside the pattern are dead. */
    assert(chunk_store_get(s, 0, 0) == 0);
    assert(chunk_store_get(s, 3, 3) == 0);
    assert(chunk_store_get(s, -1, -1) == 0);

    chunk_store_free(s);
    remove(TMP_DENSE);
    printf("test_dense_example_glider: OK\n");
}

static void test_sparse_load_mixed_whitespace(void)
{
    /* Mixed separators: LF, CRLF, spaces, tabs; negative coordinates. */
    write_file_text(TMP_SPARSE,
                    "C 4\r\n-1 2\n  0   0\n\t3 -4\n-5 -6\n");

    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    assert(pattern_load(TMP_SPARSE, s) == 0);
    assert(chunk_store_population(s) == 4);

    assert(chunk_store_get(s, -1, 2) == 1);
    assert(chunk_store_get(s, 0, 0) == 1);
    assert(chunk_store_get(s, 3, -4) == 1);
    assert(chunk_store_get(s, -5, -6) == 1);
    assert(chunk_store_get(s, 1, 1) == 0);

    /* Loading merges into an existing store without touching other cells. */
    chunk_store_set(s, 100, 100, 1);
    assert(pattern_load(TMP_SPARSE, s) == 0);
    assert(chunk_store_population(s) == 5);
    assert(chunk_store_get(s, 100, 100) == 1);

    chunk_store_free(s);
    remove(TMP_SPARSE);
    printf("test_sparse_load_mixed_whitespace: OK\n");
}

static void test_sparse_roundtrip(void)
{
    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    /* A glider plus a scattered block spanning chunk boundaries. */
    const int pts[][2] = {{1, 0}, {2, 1}, {0, 2}, {1, 2}, {2, 2},
                          {-1, -1}, {15, 15}, {16, 16}, {-17, 33}};
    for (size_t i = 0; i < sizeof(pts) / sizeof(pts[0]); i++) {
        chunk_store_set(s, pts[i][0], pts[i][1], 1);
    }
    assert(chunk_store_population(s) == 9);

    assert(pattern_save_sparse(TMP_SPARSE, s) == 0);

    chunk_store *t = chunk_store_new();
    assert(t != NULL);
    assert(pattern_load(TMP_SPARSE, t) == 0);
    assert(stores_equal(s, t));
    assert(chunk_store_population(t) == 9);

    chunk_store_free(s);
    chunk_store_free(t);
    remove(TMP_SPARSE);
    printf("test_sparse_roundtrip: OK\n");
}

static void test_dense_roundtrip_translation(void)
{
    /* Cells at negative coordinates must be translated to (0,0). */
    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    chunk_store_set(s, -5, -5, 1);
    chunk_store_set(s, -3, -3, 1);
    chunk_store_set(s, -4, -4, 1);
    chunk_store_set(s, -5, -3, 1);
    assert(chunk_store_population(s) == 4);

    assert(pattern_save_dense(TMP_DENSE, s) == 0);
    /* Header: 'D', w=3, h=3; payload ceil(9/8) = 2 bytes. */
    assert(file_size(TMP_DENSE) == 5);

    chunk_store *t = chunk_store_new();
    assert(t != NULL);
    assert(pattern_load(TMP_DENSE, t) == 0);
    assert(chunk_store_population(t) == 4);
    assert(chunk_store_get(t, 0, 0) == 1); /* (-5,-5) -> (0,0) */
    assert(chunk_store_get(t, 2, 2) == 1); /* (-3,-3) -> (2,2) */
    assert(chunk_store_get(t, 1, 1) == 1); /* (-4,-4) -> (1,1) */
    assert(chunk_store_get(t, 0, 2) == 1); /* (-5,-3) -> (0,2) */

    chunk_store_free(s);
    chunk_store_free(t);
    remove(TMP_DENSE);
    printf("test_dense_roundtrip_translation: OK\n");
}

static void test_cross_format_equivalence(void)
{
    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    chunk_store_set(s, 0, 0, 1);
    chunk_store_set(s, 1, 0, 1);
    chunk_store_set(s, 0, 1, 1);
    chunk_store_set(s, 1, 1, 1);
    chunk_store_set(s, 7, -2, 1);

    assert(pattern_save_sparse(TMP_SPARSE, s) == 0);
    assert(pattern_save_dense(TMP_DENSE, s) == 0);

    chunk_store *a = chunk_store_new();
    chunk_store *b = chunk_store_new();
    assert(a != NULL && b != NULL);
    assert(pattern_load(TMP_SPARSE, a) == 0);
    assert(pattern_load(TMP_DENSE, b) == 0);
    assert(chunk_store_population(a) == 5);

    /* The sparse round-trip keeps absolute coordinates. */
    assert(stores_equal(a, s));

    /* The dense round-trip translates the bounding box top-left to
     * (0,0). Here miny = -2, so every cell moves down by 2. */
    chunk_store *t = chunk_store_new();
    assert(t != NULL);
    chunk_store_set(t, 0, 2, 1);
    chunk_store_set(t, 1, 2, 1);
    chunk_store_set(t, 0, 3, 1);
    chunk_store_set(t, 1, 3, 1);
    chunk_store_set(t, 7, 0, 1);
    assert(stores_equal(b, t));
    assert(chunk_store_population(b) == 5);

    chunk_store_free(s);
    chunk_store_free(a);
    chunk_store_free(b);
    chunk_store_free(t);
    remove(TMP_SPARSE);
    remove(TMP_DENSE);
    printf("test_cross_format_equivalence: OK\n");
}

static void test_error_cases(void)
{
    chunk_store *s = chunk_store_new();
    assert(s != NULL);

    /* Missing file. */
    assert(pattern_load("no_such_file_pattern_test", s) == -1);

    /* Empty file and unknown magic byte. */
    write_file_bytes(TMP_BAD, "", 0);
    assert(pattern_load(TMP_BAD, s) == -1);
    const unsigned char bad_magic[3] = {'X', 0x01, 0x00};
    write_file_bytes(TMP_BAD, bad_magic, sizeof(bad_magic));
    assert(pattern_load(TMP_BAD, s) == -1);

    /* Sparse: negative count, truncated pair list, malformed token,
     * coordinate outside the 32-bit range. */
    write_file_text(TMP_SPARSE, "C -1\n");
    assert(pattern_load(TMP_SPARSE, s) == -1);
    write_file_text(TMP_SPARSE, "C 10\n1 1\n2 2\n");
    assert(pattern_load(TMP_SPARSE, s) == -1);
    write_file_text(TMP_SPARSE, "C 1\n12x 3\n");
    assert(pattern_load(TMP_SPARSE, s) == -1);
    write_file_text(TMP_SPARSE, "C 1\n99999999999 0\n");
    assert(pattern_load(TMP_SPARSE, s) == -1);

    /* Dense: truncated payload (header claims 200x200 = 5000 bytes). */
    const unsigned char hdr[3] = {0x44, 200, 200};
    unsigned char payload[100] = {0};
    write_file_bytes(TMP_DENSE, hdr, sizeof(hdr));
    FILE *fp = fopen(TMP_DENSE, "ab");
    assert(fp != NULL);
    assert(fwrite(payload, 1, sizeof(payload), fp) == sizeof(payload));
    assert(fclose(fp) == 0);
    assert(pattern_load(TMP_DENSE, s) == -1);

    /* NULL arguments are rejected, not crashed on. */
    assert(pattern_load(NULL, s) == -1);
    assert(pattern_load(TMP_SPARSE, NULL) == -1);
    assert(pattern_save_sparse(NULL, s) == -1);
    assert(pattern_save_dense(NULL, s) == -1);

    /* Nothing above must have touched the store. */
    assert(chunk_store_population(s) == 0);

    chunk_store_free(s);
    remove(TMP_SPARSE);
    remove(TMP_DENSE);
    remove(TMP_BAD);
    printf("test_error_cases: OK\n");
}

static void test_dense_save_rejects_oversized_bbox(void)
{
    /* A bounding box wider than 255 cannot be represented: the save
     * must fail and must not truncate an existing file. */
    write_file_text(TMP_DENSE, "keepme");
    assert(file_size(TMP_DENSE) == 6);

    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    chunk_store_set(s, 0, 0, 1);
    chunk_store_set(s, 300, 0, 1);
    assert(pattern_save_dense(TMP_DENSE, s) == -1);
    assert(file_size(TMP_DENSE) == 6); /* untouched */

    /* Same for a bounding box taller than 255. */
    chunk_store_set(s, 300, 0, 0);
    chunk_store_set(s, 0, 400, 1);
    assert(pattern_save_dense(TMP_DENSE, s) == -1);
    assert(file_size(TMP_DENSE) == 6);

    /* Exactly 256 cells wide must fail; 255 wide must succeed. */
    chunk_store_set(s, 0, 400, 0);
    chunk_store_set(s, 254, 0, 1);
    assert(pattern_save_dense(TMP_DENSE, s) == 0);
    chunk_store_set(s, 255, 0, 1);
    assert(pattern_save_dense(TMP_DENSE, s) == -1);

    chunk_store_free(s);
    remove(TMP_DENSE);
    printf("test_dense_save_rejects_oversized_bbox: OK\n");
}

static void test_empty_store_saves(void)
{
    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    assert(chunk_store_population(s) == 0);

    /* Sparse: "C 0" header, no pairs. */
    assert(pattern_save_sparse(TMP_SPARSE, s) == 0);
    chunk_store *t = chunk_store_new();
    assert(t != NULL);
    assert(pattern_load(TMP_SPARSE, t) == 0);
    assert(chunk_store_population(t) == 0);

    /* Dense: 0x0 pattern, i.e. a 3-byte header only. */
    assert(pattern_save_dense(TMP_DENSE, s) == 0);
    assert(file_size(TMP_DENSE) == 3);
    assert(pattern_load(TMP_DENSE, t) == 0);
    assert(chunk_store_population(t) == 0);

    chunk_store_free(s);
    chunk_store_free(t);
    remove(TMP_SPARSE);
    remove(TMP_DENSE);
    printf("test_empty_store_saves: OK\n");
}

static void test_soup_100k_roundtrip(void)
{
    /* 100k random cells over a wide area: sparse round-trip. */
    chunk_store *s = chunk_store_new();
    assert(s != NULL);
    srand(12345);
    for (int i = 0; i < 100000; i++) {
        int x = rand() % 100001 - 50000;
        int y = rand() % 100001 - 50000;
        chunk_store_set(s, x, y, 1);
    }
    long pop = chunk_store_population(s);
    assert(pop > 90000); /* some collisions, but never far off */

    assert(pattern_save_sparse(TMP_SPARSE, s) == 0);
    chunk_store *t = chunk_store_new();
    assert(t != NULL);
    assert(pattern_load(TMP_SPARSE, t) == 0);
    assert(chunk_store_population(t) == pop);
    assert(stores_equal(s, t));

    /* Dense round-trip on a 200x200 blob (fits in one byte row). */
    chunk_store *d = chunk_store_new();
    assert(d != NULL);
    for (int y = 0; y < 200; y++) {
        for (int x = 0; x < 200; x++) {
            chunk_store_set(d, x, y, rand() & 1);
        }
    }
    assert(pattern_save_dense(TMP_DENSE, d) == 0);
    chunk_store *e = chunk_store_new();
    assert(e != NULL);
    assert(pattern_load(TMP_DENSE, e) == 0);
    assert(chunk_store_population(e) == chunk_store_population(d));
    assert(stores_equal(d, e));

    chunk_store_free(s);
    chunk_store_free(t);
    chunk_store_free(d);
    chunk_store_free(e);
    remove(TMP_SPARSE);
    remove(TMP_DENSE);
    printf("test_soup_100k_roundtrip: OK\n");
}

int main(void)
{
    test_dense_example_glider();
    test_sparse_load_mixed_whitespace();
    test_sparse_roundtrip();
    test_dense_roundtrip_translation();
    test_cross_format_equivalence();
    test_error_cases();
    test_dense_save_rejects_oversized_bbox();
    test_empty_store_saves();
    test_soup_100k_roundtrip();
    printf("test_pattern: all tests passed\n");
    return 0;
}
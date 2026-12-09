/*
 * pattern.c -- Pattern file formats: sparse text and dense binary.
 *
 * Sparse: "C N" followed by N pairs "x y" in any whitespace layout.
 * Dense:  'D' (0x44), w (uint8), h (uint8), then ceil(w*h/8) bytes,
 *         LSB-first per byte, row-major, y growing downward.
 *
 * Loading is tolerant about whitespace but strict about structure: a
 * truncated file, a bad magic byte, a negative cell count or a
 * coordinate outside the 32-bit range is rejected.
 */

#include "pattern.h"

#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define SPARSE_MAGIC 0x43 /* 'C' */
#define DENSE_MAGIC  0x44 /* 'D' */
#define DENSE_MAX_SIDE 255 /* w and h are single bytes in the format */

/* ------------------------------------------------------------------ */
/* Sparse format                                                       */
/* ------------------------------------------------------------------ */

/* Parse one signed 32-bit integer at *pp, advancing past it. The token
 * must be a complete integer followed by whitespace or end of input.
 * Returns 0 on success, -1 on malformed or out-of-range input. */
static int parse_int32(const char **pp, int *out)
{
    const char *p = *pp;
    while (isspace((unsigned char)*p)) {
        p++;
    }
    if (*p == '\0') {
        return -1; /* truncated input */
    }
    errno = 0;
    char *end = NULL;
    long long v = strtoll(p, &end, 10);
    if (end == p || errno == ERANGE ||
        v < (long long)INT_MIN || v > (long long)INT_MAX) {
        return -1;
    }
    if (*end != '\0' && !isspace((unsigned char)*end)) {
        return -1; /* malformed token, e.g. "12x" */
    }
    *out = (int)v;
    *pp = end;
    return 0;
}

/* Read from the current file position to EOF into a malloc'd
 * NUL-terminated buffer. The magic byte has already been consumed,
 * so we must not rewind to the start of the file. Returns NULL on error. */
static char *slurp_file_rest(FILE *fp)
{
    long cur = ftell(fp);
    if (cur < 0) {
        return NULL;
    }
    if (fseek(fp, 0, SEEK_END) != 0) {
        return NULL;
    }
    long end = ftell(fp);
    if (end < cur) {
        return NULL;
    }
    size_t len = (size_t)(end - cur);
    char *buf = malloc(len + 1);
    if (buf == NULL) {
        return NULL;
    }
    if (fseek(fp, cur, SEEK_SET) != 0) {
        free(buf);
        return NULL;
    }
    size_t rd = fread(buf, 1, len, fp);
    buf[rd] = '\0';
    return buf;
}

/* The 'C' magic byte has been consumed; parse the rest. The load is
 * atomic: a malformed file leaves the store untouched. */
static int load_sparse_rest(FILE *fp, chunk_store *s)
{
    char *buf = slurp_file_rest(fp);
    if (buf == NULL) {
        return -1;
    }
    const char *p = buf;
    int n = 0;
    if (parse_int32(&p, &n) != 0 || n < 0) {
        free(buf);
        return -1;
    }
    /* Parse every pair before touching the store, so a truncated pair
     * list cannot leave partial state behind. */
    int *cells = NULL;
    if (n > 0) {
        cells = malloc((size_t)n * 2 * sizeof(int));
        if (cells == NULL) {
            free(buf);
            return -1;
        }
    }
    int ok = 1;
    for (int i = 0; i < n; i++) {
        int x = 0, y = 0;
        if (parse_int32(&p, &x) != 0 || parse_int32(&p, &y) != 0) {
            ok = 0;
            break; /* truncated pair list */
        }
        cells[2 * i] = x;
        cells[2 * i + 1] = y;
    }
    if (ok) {
        for (int i = 0; i < n; i++) {
            chunk_store_set(s, cells[2 * i], cells[2 * i + 1], 1);
        }
    }
    free(cells);
    free(buf);
    return ok ? 0 : -1;
}

/* ------------------------------------------------------------------ */
/* Dense format                                                          */
/* ------------------------------------------------------------------ */

/* The 'D' magic byte has been consumed; parse the rest. */
static int load_dense_rest(FILE *fp, chunk_store *s)
{
    unsigned char hdr[2];
    if (fread(hdr, 1, 2, fp) != 2) {
        return -1; /* truncated header */
    }
    int w = hdr[0];
    int h = hdr[1];
    size_t nbytes = ((size_t)w * (size_t)h + 7) / 8;
    uint8_t *bits = NULL;
    if (nbytes > 0) {
        bits = malloc(nbytes);
        if (bits == NULL) {
            return -1;
        }
        if (fread(bits, 1, nbytes, fp) != nbytes) {
            free(bits);
            return -1; /* truncated payload */
        }
    }
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            size_t idx = (size_t)y * (size_t)w + (size_t)x;
            if ((bits[idx >> 3] >> (idx & 7)) & 1) {
                chunk_store_set(s, x, y, 1);
            }
        }
    }
    free(bits);
    return 0;
}

/* ------------------------------------------------------------------ */
/* Public entry points                                                   */
/* ------------------------------------------------------------------ */

int pattern_load(const char *path, chunk_store *s)
{
    if (path == NULL || s == NULL) {
        return -1;
    }
    FILE *fp = fopen(path, "rb");
    if (fp == NULL) {
        return -1;
    }
    int first = fgetc(fp);
    int rc;
    if (first == SPARSE_MAGIC) {
        rc = load_sparse_rest(fp, s);
    } else if (first == DENSE_MAGIC) {
        rc = load_dense_rest(fp, s);
    } else {
        rc = -1; /* empty file or unknown magic byte */
    }
    fclose(fp);
    return rc;
}

typedef struct {
    FILE *fp;
    int error;
} sparse_save_ctx;

static void sparse_save_cb(int x, int y, void *ctx)
{
    sparse_save_ctx *c = ctx;
    if (fprintf(c->fp, "%d %d\n", x, y) < 0) {
        c->error = 1;
    }
}

int pattern_save_sparse(const char *path, const chunk_store *s)
{
    if (path == NULL || s == NULL) {
        return -1;
    }
    FILE *fp = fopen(path, "wb");
    if (fp == NULL) {
        return -1;
    }
    sparse_save_ctx ctx = {fp, 0};
    if (fprintf(fp, "C %ld\n", chunk_store_population(s)) < 0) {
        ctx.error = 1;
    } else {
        chunk_store_for_each(s, sparse_save_cb, &ctx);
    }
    int ok = (ctx.error == 0) && (fflush(fp) == 0);
    fclose(fp);
    return ok ? 0 : -1;
}

typedef struct {
    int min_x, min_y, max_x, max_y; /* bounding box, pass 1 */
} bbox_ctx;

static void bbox_cb(int x, int y, void *ctx)
{
    bbox_ctx *c = ctx;
    if (x < c->min_x) c->min_x = x;
    if (y < c->min_y) c->min_y = y;
    if (x > c->max_x) c->max_x = x;
    if (y > c->max_y) c->max_y = y;
}

typedef struct {
    uint8_t *bits;
    int w;
    long long min_x, min_y; /* pass 2: set bits, box translated to (0,0) */
} dense_save_ctx;

static void dense_save_cb(int x, int y, void *ctx)
{
    dense_save_ctx *c = ctx;
    long long idx = ((long long)y - c->min_y) * (long long)c->w +
                    ((long long)x - c->min_x);
    c->bits[idx >> 3] |= (uint8_t)(1u << (idx & 7));
}

int pattern_save_dense(const char *path, const chunk_store *s)
{
    if (path == NULL || s == NULL) {
        return -1;
    }

    /* Compute the bounding box before touching the file, so a rejected
     * save leaves any existing file untouched. */
    long long w = 0, h = 0;
    uint8_t *bits = NULL;
    long long min_x = 0, min_y = 0;
    if (chunk_store_population(s) > 0) {
        bbox_ctx bb = {INT_MAX, INT_MAX, INT_MIN, INT_MIN};
        chunk_store_for_each(s, bbox_cb, &bb);
        w = (long long)bb.max_x - bb.min_x + 1;
        h = (long long)bb.max_y - bb.min_y + 1;
        min_x = bb.min_x;
        min_y = bb.min_y;
        if (w > DENSE_MAX_SIDE || h > DENSE_MAX_SIDE) {
            return -1; /* format cannot represent this box */
        }
        size_t nbytes = ((size_t)w * (size_t)h + 7) / 8;
        bits = calloc(nbytes, 1);
        if (bits == NULL) {
            return -1;
        }
        dense_save_ctx dctx = {bits, (int)w, min_x, min_y};
        chunk_store_for_each(s, dense_save_cb, &dctx);
    }

    FILE *fp = fopen(path, "wb");
    if (fp == NULL) {
        free(bits);
        return -1;
    }
    unsigned char hdr[3] = {(unsigned char)DENSE_MAGIC,
                            (unsigned char)w, (unsigned char)h};
    int ok = fwrite(hdr, 1, 3, fp) == 3;
    if (ok && bits != NULL) {
        size_t nbytes = ((size_t)w * (size_t)h + 7) / 8;
        ok = fwrite(bits, 1, nbytes, fp) == nbytes;
    }
    ok = ok && (fflush(fp) == 0);
    fclose(fp);
    free(bits);
    return ok ? 0 : -1;
}

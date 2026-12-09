/*
 * pattern.h -- Pattern file formats: sparse text and dense binary.
 *
 * Sparse format (text): the first byte is 'C' (0x43), followed by the
 * number N of cells, then N pairs of signed 32-bit coordinates "x y"
 * separated by any whitespace.
 *
 * Dense format (binary): 'D' (0x44), then width w and height h stored
 * as single bytes, then ceil(w*h/8) bytes packing the cells LSB-first
 * per byte, row-major (left to right, top to bottom, y grows downward).
 * On load, a dense pattern occupies the rectangle (0,0)..(w-1,h-1).
 */

#ifndef PATTERN_H
#define PATTERN_H

#include "chunks.h"

/* Load a pattern file into `s`; cells are added to the store (any cells
 * of `s` not mentioned by the file are left untouched). The format is
 * auto-detected from the first byte ('C' or 'D').
 * Returns 0 on success, -1 on error (missing file, bad magic byte,
 * truncated file, count or coordinate outside the valid range). */
int pattern_load(const char *path, chunk_store *s);

/* Save every alive cell of `s` in sparse text format (file truncated
 * and rewritten). Returns 0 on success, -1 on error. */
int pattern_save_sparse(const char *path, const chunk_store *s);

/* Save the bounding box of the alive cells of `s` in dense binary
 * format, translated so the top-left corner of the box is (0,0).
 * Widths and heights are single bytes in the format, so saving fails
 * (-1) when the bounding box exceeds 255 cells in either direction.
 * An empty store is saved as a 0x0 pattern.
 * Returns 0 on success, -1 on error. */
int pattern_save_dense(const char *path, const chunk_store *s);

#endif /* PATTERN_H */

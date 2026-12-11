/*
 * chunks.c -- Sparse chunk store for the infinite Game of Life grid.
 *
 * Data structures:
 *  - Open-addressing hash table (linear probing) mapping packed chunk
 *    coordinates (cx, cy) to chunk structs. Deletions use tombstone
 *    markers so probes stay correct.
 *  - Doubly linked list of non-empty chunks ("active list"), used later
 *    to iterate the grid when stepping.
 *  - Free list (pool) recycling chunk structs, so empty chunks cost no
 *    malloc/free traffic.
 *  - Incremental population counter maintained on every bit change.
 *
 * Invariant: the hash table holds only non-empty chunks (plus tombstone
 * markers), and every non-empty chunk is on the active list.
 */

#include "chunks.h"

#include <stdlib.h>
#include <string.h>

#define CHUNK_SHIFT 4
#define CHUNK_CELLS (1 << CHUNK_SHIFT)                  /* 16 cells per side */
#define CHUNK_WORDS (CHUNK_CELLS * CHUNK_CELLS / 64)    /* 4 x 64-bit words */

typedef struct chunk {
    int64_t key;                /* packed (cx, cy) coordinates */
    uint64_t words[CHUNK_WORDS]; /* 16x16 bit plane, row-major (y grows down) */
    int popcount;               /* alive cells inside this chunk */
    struct chunk *prev;         /* active list links */
    struct chunk *next;
} chunk;

struct chunk_store {
    chunk **table;   /* open addressing, power-of-two number of slots */
    size_t capacity; /* number of slots, always a power of two */
    size_t shift;    /* 64 - log2(capacity), used by the hash function */
    size_t count;    /* occupied slots + tombstone markers */
    chunk *free_list;/* pool of recycled chunk structs */
    chunk *active;   /* head of the non-empty chunk doubly linked list */
    long population; /* incremental total of alive cells */

    /* Scratch key set reused across steps by the fast B3/S23 path.
     * It belongs to the destination store and is never cleared by
     * store_reset (only the `used` flags are reset per step). */
    int64_t *scratch_keys;
    uint8_t *scratch_used;
    size_t scratch_cap; /* number of slots, power of two (0 = not allocated) */
    size_t scratch_n;   /* number of keys currently stored */
};

/* Sentinel pointer marking a deleted slot (tombstone). Never dereferenced. */
static chunk tombstone_chunk;

/* Floor division by 16, correct for negative coordinates. */
static inline int floor_div16(int v)
{
    return v >= 0 ? v >> CHUNK_SHIFT : -((-v + CHUNK_CELLS - 1) >> CHUNK_SHIFT);
}

/* Modulo 16 in [0, 15], correct for negative coordinates. */
static inline int mod16(int v)
{
    int r = v % CHUNK_CELLS;
    return r < 0 ? r + CHUNK_CELLS : r;
}

/* Pack two chunk coordinates into one int64 key (bijective). */
static inline int64_t pack_key(int cx, int cy)
{
    return (int64_t)(((uint64_t)(uint32_t)cx << 32) | (uint32_t)cy);
}

/* Unpack the chunk coordinates stored in a key (inverse of pack_key). */
static inline int unpack_cx(int64_t key)
{
    return (int32_t)((uint64_t)key >> 32);
}

static inline int unpack_cy(int64_t key)
{
    return (int32_t)(uint32_t)(key & 0xFFFFFFFFu);
}

/* Fibonacci multiplicative hash, high bits select the slot. */
static inline size_t hash_key(int64_t key, size_t shift)
{
    uint64_t h = (uint64_t)key * 0x9E3779B97F4A7C15ULL;
    return (size_t)(h >> shift);
}

/* Number of hash bits needed for a power-of-two capacity. */
static size_t capacity_shift(size_t capacity)
{
    size_t bits = 0;
    while (((size_t)1 << bits) < capacity) {
        bits++;
    }
    return 64 - bits;
}

/* Look up a chunk by key. Returns NULL if absent. */
static chunk *table_find(const chunk_store *s, int64_t key)
{
    size_t mask = s->capacity - 1;
    size_t i = hash_key(key, s->shift);
    for (size_t n = 0; n < s->capacity; n++) {
        chunk *c = s->table[i];
        if (c == NULL) {
            return NULL; /* empty slot: key cannot exist beyond it */
        }
        if (c != &tombstone_chunk && c->key == key) {
            return c;
        }
        i = (i + 1) & mask;
    }
    return NULL; /* table full: prevented by the load-factor resize */
}

/* Insert a fresh chunk into the table, resizing first if needed.
 * Returns NULL on allocation failure. */
static chunk *table_insert(chunk_store *s, chunk *c)
{
    /* Grow when occupied + tombstones exceed 75% of the slots. */
    if ((s->count + 1) * 4 >= s->capacity * 3) {
        size_t new_cap = s->capacity * 2;
        chunk **new_table = calloc(new_cap, sizeof(chunk *));
        if (new_table == NULL) {
            return NULL;
        }
        size_t new_shift = capacity_shift(new_cap);
        size_t mask = new_cap - 1;
        size_t occupied = 0;
        for (size_t i = 0; i < s->capacity; i++) {
            chunk *old = s->table[i];
            if (old == NULL || old == &tombstone_chunk) {
                continue;
            }
            size_t j = hash_key(old->key, new_shift);
            while (new_table[j] != NULL) {
                j = (j + 1) & mask;
            }
            new_table[j] = old;
            occupied++;
        }
        free(s->table);
        s->table = new_table;
        s->capacity = new_cap;
        s->shift = new_shift;
        s->count = occupied;
    }

    /* Linear probe for the first NULL slot. The key is known absent, so
     * the probe sequence necessarily ends on a NULL slot (load < 1).
     * Tombstones are left in place; they are dropped on the next resize. */
    size_t mask = s->capacity - 1;
    size_t i = hash_key(c->key, s->shift);
    while (s->table[i] != NULL) {
        i = (i + 1) & mask;
    }
    s->table[i] = c;
    s->count++;
    return c;
}

/* Remove a chunk from the table (tombstone) and release it to the pool. */
static void chunk_discard(chunk_store *s, chunk *c)
{
    size_t mask = s->capacity - 1;
    size_t i = hash_key(c->key, s->shift);
    while (s->table[i] != NULL && s->table[i] != c) {
        i = (i + 1) & mask;
    }
    if (s->table[i] == c) {
        /* Tombstone keeps linear-probe chains intact; it is dropped on
         * the next resize, which resets the count. */
        s->table[i] = &tombstone_chunk;
    }
    /* Return the struct to the free list (uses ->next as the link). */
    c->next = s->free_list;
    s->free_list = c;
}

/* Unlink a chunk from the active doubly linked list. */
static void active_unlink(chunk_store *s, chunk *c)
{
    if (c->prev != NULL) {
        c->prev->next = c->next;
    } else {
        s->active = c->next;
    }
    if (c->next != NULL) {
        c->next->prev = c->prev;
    }
    c->prev = c->next = NULL;
}

/* Push a chunk onto the head of the active list. */
static void active_push(chunk_store *s, chunk *c)
{
    c->next = s->active;
    c->prev = NULL;
    if (s->active != NULL) {
        s->active->prev = c;
    }
    s->active = c;
}

/* ------------------------------------------------------------------ */
/* Scratch key set, reused across steps, owned by the destination store. */
/* Open addressing with a parallel "used" byte array: a packed chunk    */
/* key may be any int64 (including 0), so the key itself cannot mark an */
/* empty slot.                                                          */
/* ------------------------------------------------------------------ */

/* Grow the scratch set to twice its size (1024 slots on first use).
 * Returns 0 on success, -1 on allocation failure. */
static int scratch_grow(chunk_store *s)
{
    size_t new_cap = s->scratch_cap ? s->scratch_cap * 2 : 1024;
    int64_t *keys = malloc(new_cap * sizeof(int64_t));
    uint8_t *used = calloc(new_cap, 1);
    if (keys == NULL || used == NULL) {
        free(keys);
        free(used);
        return -1;
    }
    size_t new_shift = capacity_shift(new_cap);
    size_t mask = new_cap - 1;
    if (s->scratch_cap > 0) {
        for (size_t i = 0; i < s->scratch_cap; i++) {
            if (!s->scratch_used[i]) {
                continue;
            }
            int64_t key = s->scratch_keys[i];
            size_t j = hash_key(key, new_shift);
            while (used[j]) {
                j = (j + 1) & mask;
            }
            keys[j] = key;
            used[j] = 1;
        }
    }
    free(s->scratch_keys);
    free(s->scratch_used);
    s->scratch_keys = keys;
    s->scratch_used = used;
    s->scratch_cap = new_cap;
    return 0;
}

/* Add a key to the scratch set. Returns 1 if it was new, 0 if already
 * present (or on allocation failure, which only skips a candidate). */
static int scratch_add(chunk_store *s, int64_t key)
{
    if (s->scratch_cap == 0 || (s->scratch_n + 1) * 2 >= s->scratch_cap) {
        if (scratch_grow(s) != 0) {
            return 0;
        }
    }
    size_t mask = s->scratch_cap - 1;
    size_t i = hash_key(key, capacity_shift(s->scratch_cap));
    while (s->scratch_used[i]) {
        if (s->scratch_keys[i] == key) {
            return 0;
        }
        i = (i + 1) & mask;
    }
    s->scratch_keys[i] = key;
    s->scratch_used[i] = 1;
    s->scratch_n++;
    return 1;
}

chunk_store *chunk_store_new(void)
{
    chunk_store *s = calloc(1, sizeof(chunk_store));
    if (s == NULL) {
        return NULL;
    }
    s->capacity = 1024;
    s->shift = capacity_shift(s->capacity);
    s->table = calloc(s->capacity, sizeof(chunk *));
    if (s->table == NULL) {
        free(s);
        return NULL;
    }
    return s;
}

void chunk_store_free(chunk_store *s)
{
    if (s == NULL) {
        return;
    }
    /* Free every occupied chunk still in the table. */
    for (size_t i = 0; i < s->capacity; i++) {
        chunk *c = s->table[i];
        if (c != NULL && c != &tombstone_chunk) {
            free(c);
        }
    }
    /* Free the pooled (recycled) chunks. */
    chunk *c = s->free_list;
    while (c != NULL) {
        chunk *next = c->next;
        free(c);
        c = next;
    }
    free(s->scratch_keys);
    free(s->scratch_used);
    free(s->table);
    free(s);
}

/* Find the chunk holding (cx, cy), creating it on first write.
 * Returns NULL only on allocation failure. */
static chunk *store_chunk_for(chunk_store *s, int cx, int cy)
{
    int64_t key = pack_key(cx, cy);
    chunk *c = table_find(s, key);
    if (c != NULL) {
        return c;
    }

    /* Recycle a pooled struct, or allocate a new one. */
    c = s->free_list;
    if (c != NULL) {
        s->free_list = c->next;
    } else {
        c = malloc(sizeof(chunk));
        if (c == NULL) {
            return NULL;
        }
    }
    c->key = key;
    memset(c->words, 0, sizeof(c->words));
    c->popcount = 0;
    c->prev = c->next = NULL;

    if (table_insert(s, c) == NULL) {
        /* Allocation failure: put the struct back in the pool. */
        c->next = s->free_list;
        s->free_list = c;
        return NULL;
    }
    return c;
}

int chunk_store_get(const chunk_store *s, int x, int y)
{
    if (s == NULL) {
        return 0;
    }
    int cx = floor_div16(x);
    int cy = floor_div16(y);
    chunk *c = table_find(s, pack_key(cx, cy));
    if (c == NULL || c->popcount == 0) {
        return 0;
    }
    int bx = mod16(x);
    int by = mod16(y);
    int idx = by * CHUNK_CELLS + bx;
    return (int)((c->words[idx >> 6] >> (idx & 63)) & 1);
}

void chunk_store_set(chunk_store *s, int x, int y, int alive)
{
    if (s == NULL) {
        return;
    }
    int cx = floor_div16(x);
    int cy = floor_div16(y);
    int bx = mod16(x);
    int by = mod16(y);
    int idx = by * CHUNK_CELLS + bx;
    uint64_t mask = (uint64_t)1 << (idx & 63);

    if (!alive) {
        /* Clearing a cell: only touch an existing chunk. */
        chunk *c = table_find(s, pack_key(cx, cy));
        if (c == NULL || c->popcount == 0) {
            return;
        }
        if ((c->words[idx >> 6] & mask) != 0) {
            c->words[idx >> 6] &= ~mask;
            c->popcount--;
            s->population--;
            if (c->popcount == 0) {
                /* Chunk became empty: leave the active list and the table. */
                active_unlink(s, c);
                chunk_discard(s, c);
            }
        }
        return;
    }

    /* Setting alive: create the chunk if needed. */
    chunk *c = store_chunk_for(s, cx, cy);
    if (c == NULL) {
        return; /* out of memory: cell stays dead */
    }
    if ((c->words[idx >> 6] & mask) == 0) {
        c->words[idx >> 6] |= mask;
        c->popcount++;
        s->population++;
        if (c->popcount == 1) {
            /* Chunk went from empty to non-empty: join the active list. */
            active_push(s, c);
        }
    }
}

long chunk_store_set_cells(chunk_store *s, const int *cells, long n)
{
    if (s == NULL || cells == NULL || n <= 0) {
        return 0;
    }
    long added = 0;
    for (long i = 0; i < n; i++) {
        int x = cells[2 * i];
        int y = cells[2 * i + 1];
        int cx = floor_div16(x);
        int cy = floor_div16(y);
        int bx = mod16(x);
        int by = mod16(y);
        int idx = by * CHUNK_CELLS + bx;
        uint64_t mask = (uint64_t)1 << (idx & 63);

        chunk *c = store_chunk_for(s, cx, cy);
        if (c == NULL) {
            return -1; /* out of memory: surface a partial load */
        }
        if ((c->words[idx >> 6] & mask) == 0) {
            c->words[idx >> 6] |= mask;
            c->popcount++;
            s->population++;
            if (c->popcount == 1) {
                active_push(s, c);
            }
            added++;
        }
    }
    return added;
}

long chunk_store_population(const chunk_store *s)
{
    return s != NULL ? s->population : 0;
}

int chunk_store_active_chunks(const chunk_store *s)
{
    if (s == NULL) {
        return 0;
    }
    int n = 0;
    for (chunk *c = s->active; c != NULL; c = c->next) {
        n++;
    }
    return n;
}

void chunk_store_dump_rect(const chunk_store *s, int x0, int y0, int w, int h,
                           unsigned char *out)
{
    if (out == NULL || w <= 0 || h <= 0) {
        return;
    }
    memset(out, 0, (size_t)w * (size_t)h);
    if (s == NULL) {
        return;
    }
    for (chunk *c = s->active; c != NULL; c = c->next) {
        int cx = unpack_cx(c->key);
        int cy = unpack_cy(c->key);
        /* Position of this chunk relative to the rectangle. */
        int ox = cx * CHUNK_CELLS - x0;
        int oy = cy * CHUNK_CELLS - y0;
        if (ox + CHUNK_CELLS <= 0 || oy + CHUNK_CELLS <= 0 ||
            ox >= w || oy >= h) {
            continue; /* chunk entirely outside the rectangle */
        }
        /* Clip the chunk to the rectangle. */
        int sx = ox < 0 ? -ox : 0;
        int sy = oy < 0 ? -oy : 0;
        int ex = (ox + CHUNK_CELLS > w) ? (w - ox) : CHUNK_CELLS;
        int ey = (oy + CHUNK_CELLS > h) ? (h - oy) : CHUNK_CELLS;
        for (int by = sy; by < ey; by++) {
            unsigned char *dst = out + (size_t)(oy + by) * (size_t)w
                                     + (ox + sx);
            for (int bx = sx; bx < ex; bx++) {
                int idx = by * CHUNK_CELLS + bx;
                if ((c->words[idx >> 6] >> (idx & 63)) & 1) {
                    dst[bx - sx] = 1;
                }
            }
        }
    }
}

void chunk_store_for_each(const chunk_store *s,
                          void (*cb)(int x, int y, void *ctx), void *ctx)
{
    if (s == NULL || cb == NULL) {
        return;
    }
    for (chunk *c = s->active; c != NULL; c = c->next) {
        int cx = unpack_cx(c->key);
        int cy = unpack_cy(c->key);
        /* Each 64-bit word covers 64 consecutive row-major indices, i.e.
         * 4 rows of 16 cells. Walk the set bits with trailing-zero count. */
        for (int w = 0; w < CHUNK_WORDS; w++) {
            uint64_t word = c->words[w];
            while (word != 0) {
                int bit = __builtin_ctzll(word);
                word &= word - 1;
                int idx = w * 64 + bit;
                cb(cx * CHUNK_CELLS + (idx & (CHUNK_CELLS - 1)),
                   cy * CHUNK_CELLS + (idx >> CHUNK_SHIFT), ctx);
            }
        }
    }
}

/* SplitMix64 finalizer: cheap avalanche for 64-bit keys. */
static inline uint64_t mix64(uint64_t z)
{
    z += 0x9E3779B97F4A7C15ULL;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

uint64_t chunk_store_hash(const chunk_store *s)
{
    if (s == NULL) {
        return 0;
    }
    /* XOR makes the result independent of the active-list order; the
     * population is mixed in last so empty/occupied states never alias. */
    uint64_t h = 0;
    for (chunk *c = s->active; c != NULL; c = c->next) {
        int cx = unpack_cx(c->key);
        int cy = unpack_cy(c->key);
        for (int w = 0; w < CHUNK_WORDS; w++) {
            uint64_t word = c->words[w];
            while (word != 0) {
                int bit = __builtin_ctzll(word);
                word &= word - 1;
                int idx = w * 64 + bit;
                int x = cx * CHUNK_CELLS + (idx & (CHUNK_CELLS - 1));
                int y = cy * CHUNK_CELLS + (idx >> CHUNK_SHIFT);
                uint64_t key = ((uint64_t)(uint32_t)x << 32) |
                               (uint32_t)y;
                h ^= mix64(key);
            }
        }
    }
    return mix64(h ^ mix64((uint64_t)s->population));
}

chunk_store *chunk_store_clone(const chunk_store *s)
{
    chunk_store *dst = chunk_store_new();
    if (dst == NULL) {
        return NULL;
    }
    if (s == NULL) {
        return dst;
    }
    for (chunk *c = s->active; c != NULL; c = c->next) {
        int cx = unpack_cx(c->key);
        int cy = unpack_cy(c->key);
        chunk *d = store_chunk_for(dst, cx, cy);
        if (d == NULL) {
            chunk_store_free(dst);
            return NULL;
        }
        memcpy(d->words, c->words, sizeof(d->words));
        d->popcount = c->popcount;
        dst->population += c->popcount;
        active_push(dst, d);
    }
    return dst;
}

int chunk_store_equal(const chunk_store *a, const chunk_store *b)
{
    if (a == b) {
        return 1;
    }
    if (a == NULL || b == NULL || a->population != b->population) {
        return 0;
    }
    for (chunk *c = a->active; c != NULL; c = c->next) {
        chunk *d = table_find(b, c->key);
        if (d == NULL || d->popcount != c->popcount ||
            memcmp(c->words, d->words, sizeof(c->words)) != 0) {
            return 0;
        }
    }
    return 1;
}

/* Empty a store completely: every chunk goes back to the pool, the hash
 * table is reset to all-NULL (tombstones dropped, count reset). Keeps
 * the table allocation so repeated resets stay cheap. */
static void store_reset(chunk_store *s)
{
    for (size_t i = 0; i < s->capacity; i++) {
        chunk *c = s->table[i];
        if (c != NULL && c != &tombstone_chunk) {
            c->next = s->free_list;
            s->free_list = c;
        }
        s->table[i] = NULL;
    }
    s->count = 0;
    s->active = NULL;
    s->population = 0;
}

/* Extract row r (0..15) of a chunk as a 16-bit value (bit k = column k). */
static inline uint64_t chunk_row16(const chunk *c, int r)
{
    return (c->words[r >> 2] >> ((r & 3) * 16)) & 0xFFFFu;
}

/* Population count of a 16-bit row. Implemented with SWAR rather than
 * __builtin_popcount so the shared library has no dependency on the
 * MinGW runtime DLL (Python cannot always locate it). */
static inline int popcount16(uint32_t v)
{
    v = v - ((v >> 1) & 0x5555u);
    v = (v & 0x3333u) + ((v >> 2) & 0x3333u);
    v = (v + (v >> 4)) & 0x0F0Fu;
    return (int)(((v * 0x0101u) >> 8) & 0xFFu);
}

/* Add one bit-vector of neighbour flags to a 4-plane bit-sliced counter.
 * Bit p of each plane holds one binary digit of the count of cell x for
 * the extended-row layout used below (counts 0..8 fit in 4 bits). */
static inline void count_add_bits(uint32_t *c0, uint32_t *c1, uint32_t *c2,
                                  uint32_t *c3, uint32_t bits)
{
    uint32_t t0 = *c0 & bits;
    *c0 ^= bits;
    uint32_t t1 = *c1 & t0;
    *c1 ^= t0;
    uint32_t t2 = *c2 & t1;
    *c2 ^= t1;
    *c3 ^= t2;
}

/*
 * Fast B3/S23 path: compute the next state of one candidate chunk with
 * bit-parallel (SWAR) arithmetic.
 *
 * The 3x3 source neighbourhood of the target chunk is assembled as 18
 * "extended rows" of 18 bits: bit k+1 holds column k of the middle
 * chunk, bit 0 comes from the left neighbour (column 15 of its row) and
 * bit 17 from the right neighbour (column 0). For each target row, the
 * eight neighbour bit-vectors (three above, two middle, three below)
 * are summed with a bit-sliced counter, then B3/S23 is applied bitwise:
 *  - birth   : count == 3
 *  - survival: count == 2 and the centre cell is alive
 */
static void step_life_target(chunk_store *cur, chunk_store *next, int tx, int ty)
{
    chunk *self = table_find(cur, pack_key(tx, ty));
    chunk *l = table_find(cur, pack_key(tx - 1, ty));
    chunk *r = table_find(cur, pack_key(tx + 1, ty));
    chunk *t = table_find(cur, pack_key(tx, ty - 1));
    chunk *b = table_find(cur, pack_key(tx, ty + 1));
    chunk *tl = table_find(cur, pack_key(tx - 1, ty - 1));
    chunk *tr = table_find(cur, pack_key(tx + 1, ty - 1));
    chunk *bl = table_find(cur, pack_key(tx - 1, ty + 1));
    chunk *br = table_find(cur, pack_key(tx + 1, ty + 1));

    uint32_t rows[18];
    for (int sy = 0; sy < 18; sy++) {
        const chunk *midc;
        const chunk *lc;
        const chunk *rc;
        int r16;
        if (sy == 0) {              /* source row -1 */
            midc = t;  r16 = 15; lc = tl; rc = tr;
        } else if (sy == 17) {      /* source row 16 */
            midc = b;  r16 = 0;  lc = bl; rc = br;
        } else {                    /* source rows 0..15 */
            midc = self; r16 = sy - 1; lc = l; rc = r;
        }
        uint32_t mid = midc ? (uint32_t)chunk_row16(midc, r16) : 0;
        uint32_t lb = lc ? ((uint32_t)(chunk_row16(lc, r16) >> 15) & 1u) : 0;
        uint32_t rb = rc ? ((uint32_t)(chunk_row16(rc, r16) & 1u)) : 0;
        rows[sy] = lb | (mid << 1) | (rb << 17);
    }

    uint64_t new_words[CHUNK_WORDS] = {0};
    int new_pop = 0;
    for (int y = 0; y < CHUNK_CELLS; y++) {
        uint32_t above = rows[y];
        uint32_t mid = rows[y + 1];
        uint32_t below = rows[y + 2];
        if ((above | mid | below) == 0) {
            continue; /* all-dead window: the whole output row is dead */
        }
        uint32_t c0 = 0, c1 = 0, c2 = 0, c3 = 0;
        count_add_bits(&c0, &c1, &c2, &c3, above << 1);
        count_add_bits(&c0, &c1, &c2, &c3, above);
        count_add_bits(&c0, &c1, &c2, &c3, above >> 1);
        count_add_bits(&c0, &c1, &c2, &c3, mid << 1);
        count_add_bits(&c0, &c1, &c2, &c3, mid >> 1);
        count_add_bits(&c0, &c1, &c2, &c3, below << 1);
        count_add_bits(&c0, &c1, &c2, &c3, below);
        count_add_bits(&c0, &c1, &c2, &c3, below >> 1);
        uint32_t birth = c0 & c1 & ~c2 & ~c3;          /* count == 3 */
        uint32_t survive = ~c0 & c1 & ~c2 & ~c3 & mid; /* count == 2 */
        uint32_t nrow = ((birth | survive) >> 1) & 0xFFFFu;
        if (nrow != 0) {
            new_words[y >> 2] |= (uint64_t)nrow << ((y & 3) * 16);
            new_pop += popcount16(nrow);
        }
    }
    if (new_pop == 0) {
        return;
    }
    chunk *dst = store_chunk_for(next, tx, ty);
    if (dst == NULL) {
        return; /* out of memory: cells stay dead */
    }
    memcpy(dst->words, new_words, sizeof(new_words));
    dst->popcount = new_pop;
    next->population += new_pop;
    active_push(next, dst);
}

/*
 * Fast B3/S23 path driver: every chunk of the 3x3 coordinate dilation of
 * the active chunks is a candidate output chunk. Candidates are collected
 * once in the destination store's scratch key set, then evaluated with
 * the SWAR routine above.
 */
static void step_life(chunk_store *cur, chunk_store *next)
{
    if (next->scratch_cap == 0 && scratch_grow(next) != 0) {
        return; /* out of memory: `next` left untouched */
    }
    memset(next->scratch_used, 0, next->scratch_cap);
    next->scratch_n = 0;

    for (chunk *c = cur->active; c != NULL; c = c->next) {
        int cx = unpack_cx(c->key);
        int cy = unpack_cy(c->key);
        for (int dy = -1; dy <= 1; dy++) {
            for (int dx = -1; dx <= 1; dx++) {
                scratch_add(next, pack_key(cx + dx, cy + dy));
            }
        }
    }

    store_reset(next);

    for (size_t i = 0; i < next->scratch_cap; i++) {
        if (next->scratch_used[i]) {
            int64_t key = next->scratch_keys[i];
            step_life_target(cur, next, unpack_cx(key), unpack_cy(key));
        }
    }
}

/*
 * Generic rule path: evaluate the rule function cell by cell.
 *
 * Candidate output chunks are the 3x3 coordinate dilation of the source
 * chunks: an output chunk can only be non-empty if its 3x3 source
 * neighbourhood holds at least one alive cell. Each candidate is computed
 * once; duplicates are skipped by checking `next`.
 */
static void step_generic(chunk_store *cur, chunk_store *next, rule_fn rule,
                         const life_bs_rule *bs)
{
    store_reset(next);
    for (chunk *c = cur->active; c != NULL; c = c->next) {
        int cx = unpack_cx(c->key);
        int cy = unpack_cy(c->key);
        for (int oy = cy - 1; oy <= cy + 1; oy++) {
            for (int ox = cx - 1; ox <= cx + 1; ox++) {
                if (table_find(next, pack_key(ox, oy)) != NULL) {
                    continue; /* already produced by an earlier source chunk */
                }

                /* 18 source-row strips, sy in [-1..16]. Strip bit i maps to
                 * x = ox*16 - 1 + i: bit 0 = column 15 of the left chunk,
                 * bits 1..16 = the middle chunk, bit 17 = column 0 of the
                 * right chunk. The 3x3 window of cell bx is then the bits
                 * bx, bx+1, bx+2 of the three strips (top/mid/bot row). */
                uint64_t strips[18];
                for (int sy = -1; sy <= 16; sy++) {
                    int Yg = oy * CHUNK_CELLS + sy;   /* global source row */
                    int r = mod16(Yg);                /* row inside its chunk */
                    int ccy = floor_div16(Yg);        /* chunk row */
                    uint64_t left15 = 0, mid16 = 0, right0 = 0;
                    chunk *lc = table_find(cur, pack_key(ox - 1, ccy));
                    chunk *mc = table_find(cur, pack_key(ox, ccy));
                    chunk *rc = table_find(cur, pack_key(ox + 1, ccy));
                    if (lc != NULL) {
                        left15 = (chunk_row16(lc, r) >> 15) & 1u;
                    }
                    if (mc != NULL) {
                        mid16 = chunk_row16(mc, r);
                    }
                    if (rc != NULL) {
                        right0 = chunk_row16(rc, r) & 1u;
                    }
                    strips[sy + 1] = left15 | (mid16 << 1) | (right0 << 17);
                }

                uint64_t new_words[CHUNK_WORDS] = {0};
                int new_pop = 0;
                for (int by = 0; by < CHUNK_CELLS; by++) {
                    uint64_t st = strips[by];
                    uint64_t sm = strips[by + 1];
                    uint64_t sb = strips[by + 2];
                    for (int bx = 0; bx < CHUNK_CELLS; bx++) {
                        int wt = (int)((st >> bx) & 7u);
                        int wm = (int)((sm >> bx) & 7u);
                        int wb = (int)((sb >> bx) & 7u);
                        int alive;
                        if ((wt | wm | wb) == 0) {
                            alive = 0; /* all-dead window: enforce dead center */
                        } else {
                            int win[9] = {
                                wt & 1, (wt >> 1) & 1, (wt >> 2) & 1,
                                wm & 1, (wm >> 1) & 1, (wm >> 2) & 1,
                                wb & 1, (wb >> 1) & 1, (wb >> 2) & 1
                            };
                            alive = bs != NULL ? life_bs_eval(bs, win)
                                               : (rule(win) ? 1 : 0);
                        }
                        if (alive) {
                            int idx = by * CHUNK_CELLS + bx;
                            new_words[idx >> 6] |= (uint64_t)1 << (idx & 63);
                            new_pop++;
                        }
                    }
                }
                if (new_pop == 0) {
                    continue;
                }

                chunk *dst = store_chunk_for(next, ox, oy);
                if (dst == NULL) {
                    continue; /* out of memory: cells stay dead */
                }
                memcpy(dst->words, new_words, sizeof(new_words));
                dst->popcount = new_pop;
                next->population += new_pop;
                active_push(next, dst);
            }
        }
    }
}

void chunk_store_step(chunk_store *cur, chunk_store *next, rule_fn rule)
{
    if (cur == NULL || next == NULL || cur == next) {
        return;
    }
    if (rule == NULL) {
        rule = rule_life;
    }

    if (rule != rule_life) {
        step_generic(cur, next, rule, NULL);
        return;
    }

    step_life(cur, next);
}

int life_bs_is_life(const life_bs_rule *rule)
{
    return rule != NULL && rule->birth == 0x08u && rule->survive == 0x0Cu;
}

void chunk_store_step_bs(chunk_store *cur, chunk_store *next,
                         const life_bs_rule *rule)
{
    if (cur == NULL || next == NULL || cur == next || rule == NULL) {
        return;
    }
    if (life_bs_is_life(rule)) {
        step_life(cur, next);
        return;
    }
    step_generic(cur, next, NULL, rule);
}

long chunk_store_step_bs_n(chunk_store **cur, chunk_store **next,
                           const life_bs_rule *rule, long count)
{
    if (cur == NULL || next == NULL || *cur == NULL || *next == NULL ||
        *cur == *next || rule == NULL || count < 0) {
        return 0;
    }
    long done = 0;
    while (done < count) {
        chunk_store_step_bs(*cur, *next, rule);
        chunk_store *tmp = *cur;
        *cur = *next;
        *next = tmp;
        done++;
    }
    return done;
}

long chunk_store_step_n(chunk_store **cur, chunk_store **next, rule_fn rule,
                        long count)
{
    if (cur == NULL || next == NULL || *cur == NULL || *next == NULL ||
        *cur == *next || count < 0) {
        return 0;
    }
    long done = 0;
    while (done < count) {
        chunk_store_step(*cur, *next, rule);
        chunk_store *tmp = *cur;
        *cur = *next;
        *next = tmp;
        done++;
    }
    return done;
}

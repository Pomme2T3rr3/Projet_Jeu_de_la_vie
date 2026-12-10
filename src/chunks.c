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
/* Temporary neighbour-count map, used only while stepping.             */
/* Maps chunk keys to a 16x16 array of neighbour counts (0..8).        */
/* Chained open addressing: one hash chain per bucket.                  */
/* ------------------------------------------------------------------ */

typedef struct count_entry {
    int64_t key;                            /* packed chunk coords */
    uint8_t counts[CHUNK_CELLS * CHUNK_CELLS]; /* neighbour counts */
    struct count_entry *hnext;                 /* hash chain link */
} count_entry;

typedef struct {
    count_entry **buckets; /* array of chain heads, power-of-two size */
    size_t nbuckets;
    size_t n;              /* number of entries */
} count_map;

#define COUNT_BUCKETS 1024

static void count_map_init(count_map *m)
{
    m->buckets = calloc(COUNT_BUCKETS, sizeof(count_entry *));
    m->nbuckets = m->buckets != NULL ? COUNT_BUCKETS : 0;
    m->n = 0;
}

static void count_map_free(count_map *m)
{
    if (m->buckets == NULL) {
        return;
    }
    for (size_t b = 0; b < m->nbuckets; b++) {
        count_entry *e = m->buckets[b];
        while (e != NULL) {
            count_entry *next = e->hnext;
            free(e);
            e = next;
        }
    }
    free(m->buckets);
    m->buckets = NULL;
}

/* Rehash into a table twice as large. Returns 0 on success. */
static int count_map_grow(count_map *m)
{
    size_t new_nb = m->nbuckets * 2;
    count_entry **new_buckets = calloc(new_nb, sizeof(count_entry *));
    if (new_buckets == NULL) {
        return -1;
    }
    size_t new_shift = capacity_shift(new_nb);
    for (size_t b = 0; b < m->nbuckets; b++) {
        count_entry *e = m->buckets[b];
        while (e != NULL) {
            count_entry *next = e->hnext;
            size_t j = hash_key(e->key, new_shift);
            e->hnext = new_buckets[j];
            new_buckets[j] = e;
            e = next;
        }
    }
    free(m->buckets);
    m->buckets = new_buckets;
    m->nbuckets = new_nb;
    return 0;
}

/* Increment the neighbour count of the cell at (x, y), creating the
 * chunk entry on first touch. On allocation failure the count is simply
 * skipped (best effort, same policy as chunk_store_set). */
static void count_add(count_map *m, int x, int y)
{
    int64_t key = pack_key(floor_div16(x), floor_div16(y));
    size_t i = hash_key(key, capacity_shift(m->nbuckets));
    count_entry *e = m->buckets[i];
    while (e != NULL && e->key != key) {
        e = e->hnext;
    }
    if (e == NULL) {
        if ((m->n + 1) * 2 >= m->nbuckets && count_map_grow(m) != 0) {
            return;
        }
        i = hash_key(key, capacity_shift(m->nbuckets));
        e = malloc(sizeof(count_entry));
        if (e == NULL) {
            return;
        }
        e->key = key;
        memset(e->counts, 0, sizeof(e->counts));
        e->hnext = m->buckets[i];
        m->buckets[i] = e;
        m->n++;
    }
    e->counts[mod16(y) * CHUNK_CELLS + mod16(x)]++;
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

/*
 * Generic rule path: evaluate the rule function cell by cell.
 *
 * Candidate output chunks are the 3x3 coordinate dilation of the source
 * chunks: an output chunk can only be non-empty if its 3x3 source
 * neighbourhood holds at least one alive cell. Each candidate is computed
 * once; duplicates are skipped by checking `next`.
 */
static void step_generic(chunk_store *cur, chunk_store *next, rule_fn rule)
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
                            alive = rule(win) ? 1 : 0;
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
        step_generic(cur, next, rule);
        return;
    }

    count_map counts;
    count_map_init(&counts);
    if (counts.buckets == NULL) {
        return; /* out of memory: `next` left untouched */
    }

    /* Phase 1: every alive cell of `cur` increments the neighbour count
     * of each of its 8 neighbours in the temporary count map. */
    for (chunk *c = cur->active; c != NULL; c = c->next) {
        int cx = unpack_cx(c->key);
        int cy = unpack_cy(c->key);
        for (int by = 0; by < CHUNK_CELLS; by++) {
            for (int bx = 0; bx < CHUNK_CELLS; bx++) {
                int idx = by * CHUNK_CELLS + bx;
                if (((c->words[idx >> 6] >> (idx & 63)) & 1) == 0) {
                    continue;
                }
                int x = cx * CHUNK_CELLS + bx;
                int y = cy * CHUNK_CELLS + by;
                for (int dy = -1; dy <= 1; dy++) {
                    for (int dx = -1; dx <= 1; dx++) {
                        if (dx != 0 || dy != 0) {
                            count_add(&counts, x + dx, y + dy);
                        }
                    }
                }
            }
        }
    }

    /* `next` must be empty before it receives the new generation. */
    store_reset(next);

    /* Phase 2: apply B3/S23 to every counted cell and publish the result
     * into `next`, maintaining popcounts, population and active list. */
    for (size_t b = 0; b < counts.nbuckets; b++) {
        for (count_entry *e = counts.buckets[b]; e != NULL; e = e->hnext) {
            /* Current state of this chunk in `cur` (may be absent). */
            chunk *src = table_find(cur, e->key);

            uint64_t new_words[CHUNK_WORDS] = {0};
            int new_pop = 0;
            for (int idx = 0; idx < CHUNK_CELLS * CHUNK_CELLS; idx++) {
                int n = e->counts[idx];
                int alive = 0;
                if (n == 3) {
                    alive = 1;               /* birth */
                } else if (n == 2 && src != NULL &&
                           ((src->words[idx >> 6] >> (idx & 63)) & 1)) {
                    alive = 1;               /* survival */
                }
                if (alive) {
                    new_words[idx >> 6] |= (uint64_t)1 << (idx & 63);
                    new_pop++;
                }
            }
            if (new_pop == 0) {
                continue;
            }

            chunk *dst = store_chunk_for(next, unpack_cx(e->key),
                                         unpack_cy(e->key));
            if (dst == NULL) {
                continue; /* out of memory: cells stay dead */
            }
            memcpy(dst->words, new_words, sizeof(new_words));
            dst->popcount = new_pop;
            next->population += new_pop;
            active_push(next, dst);
        }
    }

    count_map_free(&counts);
}

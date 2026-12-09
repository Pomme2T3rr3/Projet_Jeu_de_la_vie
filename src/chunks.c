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

/*
 * rule.c -- Local rules and dynamic rule loading.
 *
 * The built-in rule is Conway Life (B3/S23). Additional rules can be
 * provided by dynamic libraries (.dll on Windows, .so on POSIX) that
 * export the symbol:
 *
 *     int rule(int c[9]);
 *
 * The neighborhood is passed row-major (see rule.h). By contract an
 * all-dead neighborhood must yield a dead center; the engine also
 * enforces this defensively.
 */

#include "rule.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>

#ifdef _WIN32
# include <windows.h>
#else
# include <dlfcn.h>
#endif

int rule_life(int c[9])
{
    int n = 0;
    for (int i = 0; i < 9; i++) {
        if (i != 4 && c[i]) {
            n++;
        }
    }
    if (c[4]) {
        return (n == 2 || n == 3);  /* survival */
    }
    return (n == 3);                /* birth */
}

int life_bs_neighbours(const int c[9])
{
    int n = 0;
    for (int i = 0; i < 9; i++) {
        if (i != 4 && c[i]) {
            n++;
        }
    }
    return n;
}

int life_bs_eval(const life_bs_rule *r, const int c[9])
{
    if (r == NULL) {
        return 0;
    }
    unsigned mask = c[4] ? r->survive : r->birth;
    return (int)((mask >> life_bs_neighbours(c)) & 1u);
}

/* Parse one side ("3", "23", possibly empty) into a 9-bit mask. */
static int parse_side(const char **p, unsigned *mask)
{
    const char *s = *p;
    unsigned seen = 0;
    unsigned value = 0;
    while (*s != '\0' && *s != '/') {
        if (*s == ' ' || *s == '\t') {
            s++;
            continue;
        }
        if (*s < '0' || *s > '8') {
            return -1;
        }
        unsigned bit = 1u << (unsigned)(*s - '0');
        if (seen & bit) {
            return -1; /* duplicate neighbour count */
        }
        seen |= bit;
        value |= bit;
        s++;
    }
    *mask = value;
    *p = s;
    return 0;
}

int life_bs_parse(life_bs_rule *out, const char *text)
{
    if (out == NULL || text == NULL) {
        return -1;
    }
    const char *s = text;
    while (*s == ' ' || *s == '\t') {
        s++;
    }
    if (*s != 'B' && *s != 'b') {
        return -1;
    }
    s++;
    unsigned birth = 0;
    if (parse_side(&s, &birth) != 0 || *s != '/') {
        return -1;
    }
    s++;
    while (*s == ' ' || *s == '\t') {
        s++;
    }
    if (*s != 'S' && *s != 's') {
        return -1;
    }
    s++;
    unsigned survive = 0;
    if (parse_side(&s, &survive) != 0) {
        return -1;
    }
    while (*s == ' ' || *s == '\t') {
        s++;
    }
    if (*s != '\0') {
        return -1;
    }
    out->birth = birth & 0x1FFu;
    out->survive = survive & 0x1FFu;
    return 0;
}

char *life_bs_format(const life_bs_rule *r, char *buf, size_t buflen)
{
    if (buf == NULL || buflen == 0) {
        return buf;
    }
    if (r == NULL) {
        buf[0] = '\0';
        return buf;
    }
    int n = snprintf(buf, buflen, "B");
    if (n < 0 || (size_t)n >= buflen) {
        return buf;
    }
    for (int i = 0; i <= 8; i++) {
        if (((r->birth >> i) & 1u) && (size_t)n < buflen - 1) {
            buf[n++] = (char)('0' + i);
        }
    }
    if ((size_t)n < buflen - 1) {
        buf[n++] = '/';
    }
    if ((size_t)n < buflen - 1) {
        buf[n++] = 'S';
    }
    for (int i = 0; i <= 8; i++) {
        if (((r->survive >> i) & 1u) && (size_t)n < buflen - 1) {
            buf[n++] = (char)('0' + i);
        }
    }
    buf[n] = '\0';
    return buf;
}

struct rule_module {
    rule_fn fn;
#ifdef _WIN32
    void *lib;      /* HMODULE */
#else
    void *lib;      /* void* from dlopen */
#endif
};

rule_module *rule_module_open(const char *path)
{
    rule_module *m = calloc(1, sizeof(*m));
    if (m == NULL) {
        return NULL;
    }

    if (path == NULL) {
        /* Built-in Life rule, no library involved. */
        m->fn = rule_life;
        m->lib = NULL;
        return m;
    }

#ifdef _WIN32
    HMODULE lib = LoadLibraryA(path);
    if (lib == NULL) {
        fprintf(stderr, "rule: cannot load %s (error %lu)\n",
                path, (unsigned long)GetLastError());
        free(m);
        return NULL;
    }
    FARPROC sym = GetProcAddress(lib, "rule");
    if (sym == NULL) {
        fprintf(stderr, "rule: %s does not export 'rule'\n", path);
        FreeLibrary(lib);
        free(m);
        return NULL;
    }
    m->lib = lib;
    /* FARPROC is a generic function pointer; go through void* so the
     * compiler does not flag -Wcast-function-type. */
    m->fn = (rule_fn)(void *)sym;
#else
    void *lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (lib == NULL) {
        fprintf(stderr, "rule: cannot load %s: %s\n", path, dlerror());
        free(m);
        return NULL;
    }
    void *sym = dlsym(lib, "rule");
    if (sym == NULL) {
        fprintf(stderr, "rule: %s does not export 'rule'\n", path);
        dlclose(lib);
        free(m);
        return NULL;
    }
    m->lib = lib;
    m->fn = (rule_fn)sym;
#endif

    return m;
}

rule_fn rule_module_get(const rule_module *m)
{
    return (m != NULL) ? m->fn : NULL;
}

void rule_module_close(rule_module *m)
{
    if (m == NULL) {
        return;
    }
    if (m->lib != NULL) {
#ifdef _WIN32
        FreeLibrary((HMODULE)m->lib);
#else
        dlclose(m->lib);
#endif
    }
    free(m);
}
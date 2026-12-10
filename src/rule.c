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
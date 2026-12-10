/*
 * rule.h -- Local rules for the cellular automaton.
 *
 * A rule decides the next state of a cell from its 3x3 Moore
 * neighborhood. The neighborhood is passed row-major:
 *
 *      c[0] c[1] c[2]     (top row)
 *      c[3] c[4] c[5]     (middle row, c[4] = center cell)
 *      c[6] c[7] c[8]     (bottom row)
 *
 * Each element is 0 (dead) or nonzero (alive). A rule is deterministic;
 * by contract, an all-dead neighborhood yields a dead center (the engine
 * also enforces this, so a buggy rule cannot make the grid explode).
 */

#ifndef RULE_H
#define RULE_H

#include <stddef.h>

typedef int (*rule_fn)(int c[9]);

/* Built-in Conway Life rule (B3/S23). */
int rule_life(int c[9]);

/*
 * Built-in outer-totalistic B/S rule.
 *
 * `birth` and `survive` are 9-bit masks: bit n applies to a cell with n
 * live neighbours. The engine has a native, context-aware path for these
 * rules, so no dynamic library is needed for the common presets.
 */
typedef struct {
    unsigned birth;
    unsigned survive;
} life_bs_rule;

/* Parse "B3/S23" (case-insensitive, spaces tolerated around '/'). Each
 * digit 0-8 may appear at most once per side; either side may be empty.
 * Returns 0 on success, -1 on a syntax error; `out` is untouched on
 * error. */
int life_bs_parse(life_bs_rule *out, const char *text);

/* Write the canonical "B3/S23" form into `buf` (at least 24 bytes).
 * Returns buf. */
char *life_bs_format(const life_bs_rule *r, char *buf, size_t buflen);

/* Number of live neighbours of the centre cell (c[4] excluded). */
int life_bs_neighbours(const int c[9]);

/* Evaluate a B/S rule on a row-major 3x3 window. */
int life_bs_eval(const life_bs_rule *r, const int c[9]);

/* True when the rule is exactly Conway Life B3/S23. */
int life_bs_is_life(const life_bs_rule *rule);

/*
 * Opaque handle for a rule loaded from a dynamic library (.dll on
 * Windows, .so on Linux), which must export the symbol
 *
 *     int rule(int c[9]);
 *
 * rule_module_open(NULL) yields the built-in Life rule.
 */
typedef struct rule_module rule_module;

/* Load a rule library; NULL on failure (message on stderr). */
rule_module *rule_module_open(const char *path);

/* The rule function provided by the module (never NULL once open). */
rule_fn rule_module_get(const rule_module *m);

/* Close the module. Safe on NULL. */
void rule_module_close(rule_module *m);

#endif /* RULE_H */

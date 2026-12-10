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

typedef int (*rule_fn)(int c[9]);

/* Built-in Conway Life rule (B3/S23). */
int rule_life(int c[9]);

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

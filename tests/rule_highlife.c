/*
 * rule_highlife.c -- Test rule library: HighLife (B36/S23).
 *
 * HighLife is a Life-like cellular automaton famous for supporting a
 * common replicator. Birth on 3 or 6 neighbours, survival on 2 or 3.
 *
 * Built as a shared library (see Makefile):
 *
 *     gcc -shared tests/rule_highlife.c -o bin/rule_highlife.dll
 *
 * The engine loads it with rule_module_open() and calls the exported
 * symbol `rule` (see include/rule.h for the neighborhood layout).
 */

#if defined(_WIN32)
# define RULE_EXPORT __declspec(dllexport)
#else
# define RULE_EXPORT
#endif

RULE_EXPORT int rule(int c[9])
{
    int n = 0;
    for (int i = 0; i < 9; i++) {
        if (i != 4 && c[i]) {
            n++;
        }
    }
    if (c[4]) {
        return (n == 2 || n == 3);   /* survival: S23 */
    }
    return (n == 3 || n == 6);       /* birth: B36 */
}

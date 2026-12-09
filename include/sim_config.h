/*
 * sim_config.h -- Simulation config file (<key>=<value> lines).
 *
 * Parameters (from the subject):
 *   file     : path of the initial pattern file (required)
 *   rule     : path of the .so holding the local rule (default: Life)
 *   end      : total number of steps; absent means run forever
 *   fps      : updates per second for the animation (default 60)
 *   step     : steps between two consecutive updates (default 1)
 *   save     : path to save the final state; invalid without 'end'
 *   savetype : "sparse" (default) or "dense"; invalid unless both
 *              'end' and 'save' are given
 */

#ifndef SIM_CONFIG_H
#define SIM_CONFIG_H

typedef struct {
    char *file;        /* initial pattern path (required) */
    char *rule;        /* rule .so path; NULL => default Life */
    long long end;     /* total steps to simulate */
    int has_end;       /* 'end' was present in the file */
    int fps;           /* updates per second (>= 1) */
    int step;          /* steps between updates (>= 1) */
    char *save;        /* final-state output path; NULL => no save */
    int has_save;      /* 'save' was present in the file */
    int savetype;      /* 0 = sparse, 1 = dense */
    int has_savetype;  /* 'savetype' was present in the file */
} sim_config;

/* Initialize a config with the documented defaults. */
void sim_config_init(sim_config *cfg);

/* Parse a config file into cfg. Returns 0 on success, -1 on error
 * (missing file, unknown key, bad value, or invalid combination).
 * On success cfg owns the strings; release them with sim_config_free. */
int sim_config_parse_file(const char *path, sim_config *cfg);

/* Free the heap strings owned by cfg and reset it to defaults. */
void sim_config_free(sim_config *cfg);

#endif /* SIM_CONFIG_H */

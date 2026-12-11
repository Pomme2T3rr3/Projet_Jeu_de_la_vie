/*
 * sim_config.c -- Parser for the simulation config file.
 *
 * Format: one <key>=<value> pair per line. Blank lines and lines
 * starting with '#' are ignored. Keys and values are trimmed of
 * surrounding whitespace. Unknown keys are rejected, as are duplicate
 * keys and values that fail the cross-checks below:
 *   - 'file' is required
 *   - 'save' requires 'end'
 *   - 'savetype' requires both 'end' and 'save'
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sim_config.h"

void sim_config_init(sim_config *cfg)
{
    if (cfg == NULL) {
        return;
    }
    memset(cfg, 0, sizeof(*cfg));
    cfg->fps = 60;
    cfg->step = 1;
    cfg->savetype = 0; /* sparse */
}

void sim_config_free(sim_config *cfg)
{
    if (cfg == NULL) {
        return;
    }
    free(cfg->file);
    free(cfg->rule);
    free(cfg->save);
    sim_config_init(cfg);
}

static void trim(char *s)
{
    /* Trim trailing whitespace in place, then leading ones. */
    size_t len = strlen(s);
    while (len > 0) {
        char c = s[len - 1];
        if (c != ' ' && c != '\t' && c != '\r' && c != '\n') {
            break;
        }
        s[--len] = '\0';
    }
    char *p = s;
    while (*p == ' ' || *p == '\t') {
        p++;
    }
    if (p != s) {
        memmove(s, p, strlen(p) + 1);
    }
}

/* Parse a non-negative integer filling *out. Returns 0 on success. */
static int parse_u64(const char *s, unsigned long long *out)
{
    if (s == NULL || *s == '\0') {
        return -1;
    }
    for (const char *p = s; *p != '\0'; p++) {
        if (*p < '0' || *p > '9') {
            return -1;
        }
    }
    unsigned long long v = 0;
    for (const char *p = s; *p != '\0'; p++) {
        v = v * 10ULL + (unsigned long long)(*p - '0');
        if (v > 0x7FFFFFFFFFFFFFFFull) { /* overflow past LLONG_MAX */
            return -1;
        }
    }
    *out = v;
    return 0;
}

static char *dup_trimmed(const char *s)
{
    size_t len = strlen(s);
    char *copy = malloc(len + 1);
    if (copy == NULL) {
        return NULL;
    }
    memcpy(copy, s, len + 1);
    trim(copy);
    return copy;
}

/* Replace *slot with a new trimmed duplicate of s. Errors on empty. */
static int set_string(char **slot, const char *s)
{
    char *copy = dup_trimmed(s);
    if (copy == NULL || *copy == '\0') {
        free(copy);
        return -1;
    }
    free(*slot);
    *slot = copy;
    return 0;
}

static int parse_line(char *line, sim_config *cfg, int lineno,
                      int *seen_file, int *seen_rule, int *seen_end,
                      int *seen_fps, int *seen_step, int *seen_save,
                      int *seen_savetype)
{
    char *eq = strchr(line, '=');
    if (eq == NULL) {
        fprintf(stderr, "sim_config: line %d: expected <key>=<value>, got '%s'\n",
                lineno, line);
        return -1;
    }
    *eq = '\0';
    char *key = line;
    char *value = eq + 1;
    trim(key);
    trim(value);

    if (*key == '\0') {
        fprintf(stderr, "sim_config: line %d: empty key\n", lineno);
        return -1;
    }

    if (strcmp(key, "file") == 0) {
        if (*seen_file) {
            fprintf(stderr, "sim_config: line %d: duplicate key '%s'\n",
                    lineno, key);
            return -1;
        }
        *seen_file = 1;
        return set_string(&cfg->file, value);
    }
    if (strcmp(key, "rule") == 0) {
        if (*seen_rule) {
            fprintf(stderr, "sim_config: line %d: duplicate key '%s'\n",
                    lineno, key);
            return -1;
        }
        *seen_rule = 1;
        return set_string(&cfg->rule, value);
    }
    if (strcmp(key, "save") == 0) {
        if (*seen_save) {
            fprintf(stderr, "sim_config: line %d: duplicate key '%s'\n",
                    lineno, key);
            return -1;
        }
        *seen_save = 1;
        if (set_string(&cfg->save, value) != 0) {
            return -1;
        }
        cfg->has_save = 1;
        return 0;
    }
    if (strcmp(key, "savetype") == 0) {
        if (*seen_savetype) {
            fprintf(stderr, "sim_config: line %d: duplicate key '%s'\n",
                    lineno, key);
            return -1;
        }
        *seen_savetype = 1;
        trim(value);
        if (strcmp(value, "sparse") == 0) {
            cfg->savetype = 0;
            cfg->has_savetype = 1;
            return 0;
        }
        if (strcmp(value, "dense") == 0) {
            cfg->savetype = 1;
            cfg->has_savetype = 1;
            return 0;
        }
        fprintf(stderr, "sim_config: line %d: savetype must be 'sparse' or 'dense', got '%s'\n",
                lineno, value);
        return -1;
    }
    if (strcmp(key, "end") == 0) {
        if (*seen_end) {
            fprintf(stderr, "sim_config: line %d: duplicate key '%s'\n",
                    lineno, key);
            return -1;
        }
        *seen_end = 1;
        unsigned long long v;
        if (parse_u64(value, &v) != 0) {
            fprintf(stderr, "sim_config: line %d: end must be a non-negative integer, got '%s'\n",
                    lineno, value);
            return -1;
        }
        cfg->end = (long long)v;
        cfg->has_end = 1;
        return 0;
    }
    if (strcmp(key, "fps") == 0) {
        if (*seen_fps) {
            fprintf(stderr, "sim_config: line %d: duplicate key '%s'\n",
                    lineno, key);
            return -1;
        }
        *seen_fps = 1;
        unsigned long long v;
        if (parse_u64(value, &v) != 0 || v == 0) {
            fprintf(stderr, "sim_config: line %d: fps must be a positive integer, got '%s'\n",
                    lineno, value);
            return -1;
        }
        cfg->fps = (int)v;
        return 0;
    }
    if (strcmp(key, "step") == 0) {
        if (*seen_step) {
            fprintf(stderr, "sim_config: line %d: duplicate key '%s'\n",
                    lineno, key);
            return -1;
        }
        *seen_step = 1;
        unsigned long long v;
        if (parse_u64(value, &v) != 0 || v == 0) {
            fprintf(stderr, "sim_config: line %d: step must be a positive integer, got '%s'\n",
                    lineno, value);
            return -1;
        }
        cfg->step = (int)v;
        return 0;
    }

    fprintf(stderr, "sim_config: line %d: unknown key '%s'\n", lineno, key);
    return -1;
}

int sim_config_parse_file(const char *path, sim_config *cfg)
{
    if (path == NULL || cfg == NULL) {
        return -1;
    }
    sim_config_init(cfg);

    FILE *fp = fopen(path, "rb");
    if (fp == NULL) {
        fprintf(stderr, "sim_config: cannot open '%s'\n", path);
        return -1;
    }

    int seen_file = 0, seen_rule = 0, seen_end = 0;
    int seen_fps = 0, seen_step = 0, seen_save = 0, seen_savetype = 0;

    char line[4096];
    int lineno = 0;
    int bad = 0;
    while (fgets(line, sizeof(line), fp) != NULL) {
        lineno++;
        /* A raw fgets line lacks '\n' only when the file ended without
         * a trailing newline, or when the line exceeded the buffer. */
        size_t raw = strlen(line);
        int has_newline = (raw > 0 && line[raw - 1] == '\n');
        if (!has_newline && !feof(fp)) {
            /* Line exceeded the buffer; discard the rest and reject. */
            int c;
            while ((c = fgetc(fp)) != EOF && c != '\n') {
                /* discard */
            }
            fprintf(stderr, "sim_config: line %d: line too long\n", lineno);
            bad = 1;
            break;
        }
        /* Strip the trailing newline, then trim whitespace. */
        trim(line);
        if (*line == '\0' || *line == '#') {
            continue; /* blank line or comment */
        }
        if (parse_line(line, cfg, lineno,
                       &seen_file, &seen_rule, &seen_end,
                       &seen_fps, &seen_step, &seen_save,
                       &seen_savetype) != 0) {
            bad = 1;
            break;
        }
    }
    int closed = fclose(fp);
    if (bad || closed != 0) {
        sim_config_free(cfg);
        return -1;
    }

    /* Cross-checks mandated by the subject. */
    if (!seen_file) {
        fprintf(stderr, "sim_config: missing required key 'file'\n");
        sim_config_free(cfg);
        return -1;
    }
    if (seen_save && !seen_end) {
        fprintf(stderr, "sim_config: 'save' is invalid without 'end'\n");
        sim_config_free(cfg);
        return -1;
    }
    if (seen_savetype && !(seen_end && seen_save)) {
        fprintf(stderr, "sim_config: 'savetype' requires both 'end' and 'save'\n");
        sim_config_free(cfg);
        return -1;
    }
    return 0;
}

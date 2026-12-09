/*
 * test_sim_config.c -- Tests for the simulation config parser.
 *
 * Covers:
 *   - the subject's example config parses with correct values
 *   - defaults (fps=60, step=1, sparse, no save, no end)
 *   - CRLF line endings, whitespace, comments, blank lines
 *   - errors: missing 'file', unknown/duplicate keys, bad numbers,
 *     bad savetype, empty values, truncated line
 *   - cross-checks: 'save' needs 'end'; 'savetype' needs both
 *   - missing file on disk
 *
 * Exit code 0 = all tests passed, 1 = failure.
 */

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sim_config.h"

static const char *TMP = "sim_config_test_tmp.conf";

static void write_file(const char *path, const char *text)
{
    FILE *fp = fopen(path, "wb");
    assert(fp != NULL);
    assert(fputs(text, fp) >= 0);
    assert(fclose(fp) == 0);
}

static void test_subject_example(void)
{
    /* The exact example from the subject PDF. */
    write_file(TMP,
               "savetype=sparse\n"
               "step=5\n"
               "file=test.conf\n"
               "save=result.conf\n"
               "fps=30\n"
               "end=2000\n");
    sim_config cfg;
    assert(sim_config_parse_file(TMP, &cfg) == 0);
    assert(cfg.file != NULL && strcmp(cfg.file, "test.conf") == 0);
    assert(cfg.rule == NULL);
    assert(cfg.has_end && cfg.end == 2000);
    assert(cfg.fps == 30);
    assert(cfg.step == 5);
    assert(cfg.save != NULL && strcmp(cfg.save, "result.conf") == 0);
    assert(cfg.has_save);
    assert(cfg.savetype == 0 && cfg.has_savetype);
    sim_config_free(&cfg);
    remove(TMP);
    printf("test_subject_example: OK\n");
}

static void test_defaults(void)
{
    write_file(TMP, "file=pattern.conf\n");
    sim_config cfg;
    assert(sim_config_parse_file(TMP, &cfg) == 0);
    assert(cfg.fps == 60);
    assert(cfg.step == 1);
    assert(!cfg.has_end);
    assert(cfg.save == NULL);
    assert(cfg.rule == NULL);
    assert(cfg.savetype == 0);
    sim_config_free(&cfg);
    remove(TMP);
    printf("test_defaults: OK\n");
}

static void test_whitespace_comments_crlf(void)
{
    write_file(TMP,
               "# comment line\r\n"
               "\r\n"
               "  file = pattern.conf  \r\n"
               "\tstep = 3\r\n"
               "#another comment\r\n"
               "fps=120\r\n");
    sim_config cfg;
    assert(sim_config_parse_file(TMP, &cfg) == 0);
    assert(cfg.file != NULL && strcmp(cfg.file, "pattern.conf") == 0);
    assert(cfg.step == 3);
    assert(cfg.fps == 120);
    sim_config_free(&cfg);
    remove(TMP);
    printf("test_whitespace_comments_crlf: OK\n");
}

static void test_missing_file_on_disk(void)
{
    sim_config cfg;
    assert(sim_config_parse_file("no_such_sim_config_tmp.conf", &cfg) == -1);
    printf("test_missing_file_on_disk: OK\n");
}

static void test_missing_file_key(void)
{
    write_file(TMP, "end=10\nfps=30\n");
    sim_config cfg;
    assert(sim_config_parse_file(TMP, &cfg) == -1);
    printf("test_missing_file_key: OK\n");
}

static void test_save_requires_end(void)
{
    write_file(TMP, "file=p.conf\nsave=out.conf\n");
    sim_config cfg;
    assert(sim_config_parse_file(TMP, &cfg) == -1);
    printf("test_save_requires_end: OK\n");
}

static void test_savetype_requires_end_and_save(void)
{
    /* savetype without save */
    write_file(TMP, "file=p.conf\nend=10\nsavetype=dense\n");
    sim_config cfg;
    assert(sim_config_parse_file(TMP, &cfg) == -1);
    /* savetype without end */
    write_file(TMP, "file=p.conf\nsave=out.conf\nsavetype=dense\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);
    /* both present: valid */
    write_file(TMP, "file=p.conf\nend=10\nsave=out.conf\nsavetype=dense\n");
    assert(sim_config_parse_file(TMP, &cfg) == 0);
    assert(cfg.has_savetype && cfg.savetype == 1);
    sim_config_free(&cfg);
    remove(TMP);
    printf("test_savetype_requires_end_and_save: OK\n");
}

static void test_bad_values(void)
{
    sim_config cfg;

    write_file(TMP, "file=p.conf\nfps=0\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nstep=0\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nend=abc\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nend=-5\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nfps=12.5\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nend=99999999999999999999999\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nsavetype=wat\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nfile=other.conf\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nno_such_key=1\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    write_file(TMP, "file=p.conf\nbare line without equals\n");
    assert(sim_config_parse_file(TMP, &cfg) == -1);

    remove(TMP);
    printf("test_bad_values: OK\n");
}

static void test_last_line_without_newline(void)
{
    /* A valid config whose final line has no trailing newline. */
    write_file(TMP, "file=p.conf\nend=7");
    sim_config cfg;
    assert(sim_config_parse_file(TMP, &cfg) == 0);
    assert(cfg.has_end && cfg.end == 7);
    sim_config_free(&cfg);
    remove(TMP);
    printf("test_last_line_without_newline: OK\n");
}

int main(void)
{
    test_subject_example();
    test_defaults();
    test_whitespace_comments_crlf();
    test_missing_file_on_disk();
    test_missing_file_key();
    test_save_requires_end();
    test_savetype_requires_end_and_save();
    test_bad_values();
    test_last_line_without_newline();
    printf("test_sim_config: all tests passed\n");
    return 0;
}

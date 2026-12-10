/*
 * main.c -- Entry point and command-line interface.
 *
 * Parses options with getopt_long, loads the simulation config file
 * (key=value format) and runs the simulation.
 */

#include <getopt.h>
#include <stdio.h>
#include <stdlib.h>

#include "config.h"
#include "rule.h"
#include "sim_config.h"

static void print_usage(const char *progname)
{
    printf("Usage: %s [OPTIONS]\n"
           "\n"
           "Game of Life simulator with sparse chunk representation.\n"
           "\n"
           "Options:\n"
           "  -c, --config FILE   Simulation config file (key=value format)\n"
           "  -h, --help          Show this help and exit\n"
           "  -v, --version       Show version and exit\n",
         progname);
}

int main(int argc, char **argv)
{
    static struct option long_options[] = {
        { "config",  required_argument, NULL, 'c' },
        { "help",    no_argument,       NULL, 'h' },
        { "version", no_argument,       NULL, 'v' },
        { NULL, 0, NULL, 0 }
    };

    const char *config_file = NULL;
    int opt;

    while ((opt = getopt_long(argc, argv, "c:vh", long_options, NULL)) != -1) {
        switch (opt) {
        case 'c':
            config_file = optarg;
            break;
        case 'h':
            print_usage(argv[0]);
            return EXIT_SUCCESS;
        case 'v':
            printf("life %s\n", LIFE_VERSION_STRING);
            return EXIT_SUCCESS;
        default:
            print_usage(argv[0]);
            return EXIT_FAILURE;
        }
    }

    if (optind < argc) {
        fprintf(stderr, "%s: unexpected argument: %s\n", argv[0], argv[optind]);
        return EXIT_FAILURE;
    }

    if (config_file == NULL) {
        fprintf(stderr, "%s: no config file given (use -c FILE or --help)\n",
                argv[0]);
        return EXIT_FAILURE;
    }

    sim_config cfg;
    if (sim_config_parse_file(config_file, &cfg) != 0) {
        fprintf(stderr, "%s: invalid config file '%s'\n", argv[0], config_file);
        return EXIT_FAILURE;
    }

    /* Load the local rule from a dynamic library (NULL = built-in
     * Life). TODO (step 8+): load the initial pattern, run the
     * simulation. */
    rule_module *rules = rule_module_open(cfg.rule);
    if (rules == NULL) {
        sim_config_free(&cfg);
        return EXIT_FAILURE;
    }

    printf("Simulation config '%s':\n", config_file);
    printf("  file     = %s\n", cfg.file);
    printf("  rule     = %s\n", cfg.rule ? cfg.rule : "(default Life)");
    printf("  rule_fn  = %p\n", (void *)rule_module_get(rules));
    if (cfg.has_end) {
        printf("  end      = %lld\n", cfg.end);
    } else {
        printf("  end      = (infinite)\n");
    }
    printf("  fps      = %d\n", cfg.fps);
    printf("  step     = %d\n", cfg.step);
    printf("  save     = %s\n", cfg.save ? cfg.save : "(none)");
    printf("  savetype = %s\n", cfg.has_savetype
                               ? (cfg.savetype == 0 ? "sparse" : "dense")
                               : "(default sparse)");

    rule_module_close(rules);
    sim_config_free(&cfg);
    return EXIT_SUCCESS;
}

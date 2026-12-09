/*
 * main.c -- Entry point and command-line interface.
 *
 * Parses options with getopt_long and dispatches to the engine.
 * For now this is a stub: it validates options and prints help.
 */

#include <getopt.h>
#include <stdio.h>
#include <stdlib.h>

#include "config.h"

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

    /* TODO (step 6): load config file and run the simulation. */
    printf("Config file: %s (simulation not implemented yet)\n", config_file);
    return EXIT_SUCCESS;
}

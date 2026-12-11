#!/usr/bin/env python3
"""Run the compiled C test binaries from any shell.

GNU make on Windows uses ``cmd.exe`` locally but ``sh.exe`` on GitHub Actions
(when Git for Windows is on PATH).  Running the binaries through Python keeps
the Makefile recipe identical in both cases and lets :mod:`pathlib` normalize
the separators.  Exits non-zero on the first failure.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main(binaries: list[str]) -> int:
    if not binaries:
        print("run_tests: no test binaries given", file=sys.stderr)
        return 2
    for raw in binaries:
        binary = Path(raw)
        print("RUN %s" % binary, flush=True)
        result = subprocess.run([str(binary)], check=False)
        if result.returncode != 0:
            print(
                "FAILED %s (exit %d)" % (binary, result.returncode),
                file=sys.stderr,
            )
            return 1
    print("All tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

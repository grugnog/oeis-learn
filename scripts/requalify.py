"""Standalone entry point for the archive requalification command."""

import sys
from oeis_learn.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["requalify", *sys.argv[1:]]))

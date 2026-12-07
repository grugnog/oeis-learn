#!/usr/bin/env python3
"""Reproduce the original five G95 fixtures or their matching and training follow-up."""

import sys

from pinned_trial import replay


if __name__ == "__main__":
    followup = any(arg.partition("=")[0] == "--followup" for arg in sys.argv[1:])
    # The follow-up help also documents the original comparison's options.
    if followup or "--help" in sys.argv or "-h" in sys.argv:
        revision = "9735386dae3f0f6d6f4c4db2176c63c6c90a5cb6"
    else:
        revision = "8f4e6dbcf133d7a188546a44bc4007a964cc1d19"
    replay(__file__, revision)

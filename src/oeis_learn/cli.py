"""Local commands for a discovery run."""

import argparse
import time


def main(argv=None):
    started = time.monotonic()
    parser = argparse.ArgumentParser(prog="oeis-learn", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "status", "replay"):
        command = commands.add_parser(name)
        command.add_argument("--state", required=True)
        if name in ("run", "replay"):
            command.add_argument("--catalog", required=True)
        if name == "run":
            command.add_argument("--device", choices=("cpu", "hip"), required=True)
        if name == "replay":
            command.add_argument("--entry", required=True)
    args = parser.parse_args(argv)
    from .run import dispatch_command

    return dispatch_command(args, started=started)

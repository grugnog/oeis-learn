"""Create a clean training state, continuing the selected checkpoint."""
import sys

from oeis_learn.cli import main


if __name__ == "__main__":
    raise SystemExit(main(["clean-state", *sys.argv[1:]]))

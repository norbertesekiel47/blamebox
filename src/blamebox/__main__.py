"""`python -m blamebox` is the same as `blamebox`."""

import sys

from blamebox.cli import main

if __name__ == "__main__":
    sys.exit(main())

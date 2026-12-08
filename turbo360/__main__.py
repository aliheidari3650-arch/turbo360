"""Allow `python3 -m turbo360`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())

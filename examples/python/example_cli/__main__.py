"""Allow ``python -m example_cli``."""

import sys

from example_cli.cli import main

if __name__ == "__main__":
    sys.exit(main())

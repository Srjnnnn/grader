"""Enable ``python -m grader ...`` as an entry point equivalent to the ``grader`` command."""

import sys

from grader.cli import main

if __name__ == "__main__":
    sys.exit(main())

"""Allow running the package via `python -m flight_tracker`."""

import sys

from flight_tracker.main import main

if __name__ == "__main__":
    sys.exit(main())

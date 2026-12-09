"""Allow ``python -m rowcompat``."""

from rowcompat.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

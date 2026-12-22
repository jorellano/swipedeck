"""Allow running via python3 -m swipedeck or python3 -m packages."""

from .cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())

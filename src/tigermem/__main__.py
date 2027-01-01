"""Allow running TigerMem CLI via `python -m tigermem`."""

from __future__ import annotations

import sys

from tigermem.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

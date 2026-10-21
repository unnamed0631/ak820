#!/usr/bin/env python3
"""Frozen-app entry point. Keeps the package importable next to this script."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from ak820.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())

"""Run from any directory with python /path/to/validation_tests."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
# Skip existing timestamp-based caches even after same-second, same-size edits.
if hasattr(sys, "pycache_prefix"):
    sys.pycache_prefix = str(ROOT / "validation_tests" / ".unused-cache")

import pygmc  # noqa: E402

if Path(pygmc.__file__).resolve() != ROOT / "pygmc" / "__init__.py":
    raise SystemExit("Refusing to validate an installed copy of pygmc.")

from validation_tests.runner import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

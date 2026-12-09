"""Portable entry point; the installed demo-kv command uses the same launcher."""

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rust_kv_cache"))

from rust_kv_demo import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())

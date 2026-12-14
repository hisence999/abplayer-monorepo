"""Compatibility entry point for the monorepo's single-source export."""
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.argv.extend(["--pack-embed", "--verify-clean"])
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/export_services.py"), run_name="__main__")

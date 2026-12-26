"""Temporary media cleanup helpers."""

from __future__ import annotations

import shutil
from pathlib import Path


def clear_temp_root(path: Path | str) -> None:
    """Remove stale children of the configured temporary media directory."""
    root = Path(path)
    root.mkdir(parents=True, exist_ok=True)
    for child in root.iterdir():
        if child.is_symlink() or child.is_file():
            child.unlink(missing_ok=True)
        elif child.is_dir():
            shutil.rmtree(child, ignore_errors=True)

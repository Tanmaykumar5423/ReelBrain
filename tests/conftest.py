from __future__ import annotations

from pathlib import Path

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark tests in the unit suite so the documented gate selects them."""
    unit_root = Path(__file__).parent / "unit"
    for item in items:
        if Path(item.path).is_relative_to(unit_root):
            item.add_marker(pytest.mark.unit)

"""Tests for scripts/test_inventory.py: the requirement mapping from the test plan."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def load_script() -> ModuleType:
    """Import scripts/test_inventory.py as a module."""
    path = ROOT / "scripts" / "test_inventory.py"
    spec = importlib.util.spec_from_file_location("test_inventory", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PLAN = """
## 2. Tests that exist

| Requirement | Existing tests | What they cover | Still missing |
|---|---|---|---|
| FR-09 | `test_a`: `test_one`; `test_b`: `test_two` | x | y |
| FR-12, NFR-04 | `test_a`: `test_three` | x | y |
| NFR-08 | `.github/workflows/ci.yml` | x | — |

## 3. Tests that are missing

| FR-99 | `test_c` | x | y |
"""


def test_modules_get_the_requirements_of_every_row_that_names_them() -> None:
    mapping = load_script().requirement_map(PLAN, {"test_a", "test_b", "test_c"})
    assert mapping == {"test_a": {"FR-09", "FR-12", "NFR-04"}, "test_b": {"FR-09"}}


def test_function_names_and_section_3_are_not_modules() -> None:
    mapping = load_script().requirement_map(PLAN, {"test_one", "test_c"})
    assert mapping == {"test_one": {"FR-09"}}


def test_requirements_sort_fr_before_nfr_by_number() -> None:
    key = load_script().requirement_key
    assert sorted(["NFR-04", "FR-12", "FR-9"], key=key) == ["FR-9", "FR-12", "NFR-04"]

"""Structural smoke checks: every data file parses and is well-formed.

These only prove the files are readable. Semantic checks (references resolve,
names are unique, prefixes are valid) belong to the validator in src/.
"""

import csv
import json
import re
from pathlib import Path

import pytest

from conftest import DATA_DIR

CSV_FILES = sorted(DATA_DIR.glob("*.csv"))
JSON_FILES = sorted(DATA_DIR.glob("*.json"))


def test_dataset_present() -> None:
    assert CSV_FILES, "no CSV files found in data/"


@pytest.mark.parametrize("path", CSV_FILES, ids=lambda p: p.name)
def test_csv_is_rectangular(path: Path) -> None:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    header, body = rows[0], rows[1:]
    assert body, "header only, no data rows"
    assert len(header) == len(set(header)), "duplicate column names"
    ragged = [n for n, row in enumerate(body, start=2) if len(row) != len(header)]
    assert not ragged, f"rows with the wrong column count (line numbers): {ragged[:10]}"


@pytest.mark.parametrize("path", JSON_FILES, ids=lambda p: p.name)
def test_json_parses(path: Path) -> None:
    json.loads(path.read_text(encoding="utf-8-sig"))


@pytest.mark.parametrize("path", CSV_FILES, ids=lambda p: p.name)
def test_file_carries_load_order_prefix(path: Path) -> None:
    # A letter slots a file in between two numbers without renumbering the rest:
    # 07_locations < 07a_rack_roles < 07b_rack_types < 08_racks when sorted by name.
    assert re.match(r"^\d{2}[a-z]?_", path.name), "expected an NN_ or NNa_ load-order prefix"

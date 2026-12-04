"""Offline pre-flight checks for ``data/``.

Validation never imports pynetbox and never touches the network. It reads the CSV files, checks
every row against its schema (:mod:`netbox_sot_bootstrap.models`), then checks that every
reference points at an object the dataset defines. It collects every problem and returns them
all together, so one run shows everything that needs fixing.

Covered so far: tenants, site groups, regions, sites and locations. More files are added one
at a time.
"""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from netbox_sot_bootstrap.models import (
    LocationRow,
    RegionRow,
    SiteGroupRow,
    SiteRow,
    TenantRow,
)

REGIONS = "01_regions.csv"
SITES = "05_sites.csv"
LOCATIONS = "07_locations.csv"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Issue:
    """One problem, pointing at the exact cell. ``line`` 0 means the file as a whole."""

    file: str
    line: int
    column: str
    value: str
    message: str
    severity: Severity = Severity.ERROR

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        column = f" [{self.column}]" if self.column else ""
        value = f" {self.value!r}" if self.value else ""
        return f"{self.severity}: {where}{column}{value}: {self.message}"


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)
    rows_checked: dict[str, int] = field(default_factory=dict)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.WARNING]

    def error(self, file: str, line: int, column: str, value: str, message: str) -> None:
        self.issues.append(Issue(file, line, column, value, message))

    def warn(self, file: str, line: int, column: str, value: str, message: str) -> None:
        self.issues.append(Issue(file, line, column, value, message, Severity.WARNING))


@dataclass(frozen=True)
class Table:
    """A CSV file read into ``(line number, row)`` pairs. Cell values are stripped."""

    name: str
    rows: list[tuple[int, dict[str, str]]]


def read_table(path: Path, required: Iterable[str], report: Report) -> Table | None:
    """Read a CSV file, or report why it cannot be used and return ``None``."""
    if not path.is_file():
        report.error(path.name, 0, "", "", "file not found")
        return None

    # utf-8-sig drops the byte-order mark Excel adds, which would otherwise become part of
    # the first column's name.
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        header = [cell.strip() for cell in next(reader, [])]
        missing = [column for column in required if column not in header]
        for column in missing:
            report.error(path.name, 1, column, "", "required column is missing")
        if missing:
            return None

        rows: list[tuple[int, dict[str, str]]] = []
        for cells in reader:
            line = reader.line_num  # the real file line, even if a cell spans several lines
            if not any(cell.strip() for cell in cells):
                continue
            if len(cells) != len(header):
                report.error(
                    path.name,
                    line,
                    "",
                    "",
                    f"row has {len(cells)} values but the header has {len(header)}",
                )
                continue
            rows.append((line, {h: c.strip() for h, c in zip(header, cells, strict=True)}))

    report.rows_checked[path.name] = len(rows)
    return Table(path.name, rows)


def _describe(error: ErrorDetails) -> str:
    """Turn a Pydantic error into a message a data editor understands."""
    kind = error["type"]
    if kind in {"missing", "string_type"}:
        return "must not be empty"
    if kind == "string_pattern_mismatch":
        return "may only contain lowercase letters, digits, '-' and '_'"
    if kind == "literal_error":
        return f"must be one of {error.get('ctx', {}).get('expected', '')}"
    return error["msg"]


def check_schema(table: Table, model: type[BaseModel], report: Report) -> None:
    for line, row in table.rows:
        try:
            model.model_validate(row)
        except ValidationError as exc:
            for error in exc.errors():
                column = str(error["loc"][0]) if error["loc"] else ""
                report.error(table.name, line, column, row.get(column, ""), _describe(error))


def load(path: Path, model: type[BaseModel], report: Report) -> Table | None:
    """Read a file and check each row against its schema."""
    table = read_table(path, model.model_fields, report)
    if table is not None:
        check_schema(table, model, report)
    return table


class FirstSeen:
    """Remembers the line where each key first appeared, so duplicates point at both rows."""

    def __init__(self) -> None:
        self._lines: dict[tuple[str, ...], int] = {}

    def __contains__(self, key: object) -> bool:
        return key in self._lines

    def claim(self, key: tuple[str, ...], line: int) -> int | None:
        """Record ``key``; if it was already taken, return the line that took it."""
        first = self._lines.setdefault(key, line)
        return None if first == line else first


def _claim_unique(
    report: Report,
    table: Table,
    line: int,
    seen: FirstSeen,
    key: tuple[str, ...],
    column: str,
    what: str,
) -> None:
    first = seen.claim(key, line)
    if first is not None:
        report.error(
            table.name, line, column, key[-1], f"duplicate {what}, first used on line {first}"
        )


@dataclass
class Lookup:
    """Names from an optional file that other files point at, such as tenants or site groups.

    The file is found by pattern (for example ``*_tenants.csv``) and fully validated itself.
    If no such file exists, references to it cannot be checked, so they are summed up as a
    single warning per column instead of one error per row.
    """

    what: str
    pattern: str
    file: str | None = None
    names: frozenset[str] = frozenset()
    unchecked: dict[tuple[str, str], Counter[str]] = field(default_factory=dict)

    @classmethod
    def find(
        cls, data_dir: Path, what: str, pattern: str, model: type[BaseModel], report: Report
    ) -> Lookup:
        matches = sorted(data_dir.glob(pattern))
        if not matches:
            return cls(what, pattern)
        for extra in matches[1:]:
            report.error(extra.name, 0, "", "", f"more than one {what} file; keep only one")
        table = load(matches[0], model, report)
        names = check_tree(table, report, what) if table else set()
        return cls(what, pattern, matches[0].name, frozenset(names))

    def check(self, report: Report, file: str, line: int, column: str, value: str) -> None:
        if not value:
            return
        if self.file is None:
            self.unchecked.setdefault((file, column), Counter())[value] += 1
        elif value not in self.names:
            report.error(file, line, column, value, f"{self.what} is not defined in {self.file}")

    def report_unchecked(self, report: Report) -> None:
        for (file, column), values in self.unchecked.items():
            report.warn(
                file,
                0,
                column,
                ", ".join(sorted(values)),
                f"not checked: no {self.what} file ({self.pattern}) in data/ yet; "
                f"used by {values.total()} rows",
            )


def check_tree(table: Table, report: Report, what: str) -> set[str]:
    """Names and slugs are unique, and an optional ``parent`` is defined above its children.

    Used for regions and site groups (which nest inside their own file) and for tenants
    (which have no parent column, so only the uniqueness checks apply).
    """
    every_name = {row["name"] for _, row in table.rows if row["name"]}
    names, slugs = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        name, slug, parent = row["name"], row["slug"], row.get("parent", "")
        if parent:
            if parent == name:
                report.error(
                    table.name, line, "parent", parent, f"a {what} cannot be its own parent"
                )
            elif (parent,) not in names:
                if parent in every_name:
                    message = f"parent {what} is defined further down; move it above this row"
                else:
                    message = f"parent {what} is not defined in {table.name}"
                report.error(table.name, line, "parent", parent, message)
        if name:
            _claim_unique(report, table, line, names, (name,), "name", f"{what} name")
        if slug:
            _claim_unique(report, table, line, slugs, (slug,), "slug", f"{what} slug")

    return every_name


def check_sites(
    table: Table,
    report: Report,
    regions: set[str] | None,
    site_groups: Lookup,
    tenants: Lookup,
) -> set[str]:
    names, slugs = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        region = row["region"]
        if regions is not None and region and region not in regions:
            report.error(table.name, line, "region", region, f"region is not defined in {REGIONS}")
        if row["name"]:
            _claim_unique(report, table, line, names, (row["name"],), "name", "site name")
        if row["slug"]:
            _claim_unique(report, table, line, slugs, (row["slug"],), "slug", "site slug")
        site_groups.check(report, table.name, line, "group", row["group"])
        tenants.check(report, table.name, line, "tenant", row["tenant"])

    return {row["name"] for _, row in table.rows if row["name"]}


def check_locations(
    table: Table,
    report: Report,
    sites: set[str] | None,
    tenants: Lookup,
) -> None:
    """Location names only need to be unique within their site, and a parent must share it."""
    every_key = {(row["site"], row["name"]) for _, row in table.rows}
    every_name = {name for _, name in every_key}
    names, slugs = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        site, name, slug, parent = row["site"], row["name"], row["slug"], row["parent"]
        if sites is not None and site and site not in sites:
            report.error(table.name, line, "site", site, f"site is not defined in {SITES}")
        if parent:
            if parent == name:
                message = "a location cannot be its own parent"
            elif (site, parent) in names:
                message = ""
            elif (site, parent) in every_key:
                message = "parent location is defined further down; move it above this row"
            elif parent in every_name:
                message = (
                    f"parent location exists, but not at site {site!r}; it must be the same site"
                )
            else:
                message = f"parent location is not defined in {LOCATIONS}"
            if message:
                report.error(table.name, line, "parent", parent, message)
        if site and name:
            _claim_unique(
                report, table, line, names, (site, name), "name", "location name at this site"
            )
        if site and slug:
            _claim_unique(
                report, table, line, slugs, (site, slug), "slug", "location slug at this site"
            )
        tenants.check(report, table.name, line, "tenant", row["tenant"])


def validate_dataset(data_dir: Path) -> Report:
    """Check ``data_dir`` and return every problem found. Never raises on bad data."""
    report = Report()
    site_groups = Lookup.find(data_dir, "site group", "*_site_groups.csv", SiteGroupRow, report)
    tenants = Lookup.find(data_dir, "tenant", "*_tenants.csv", TenantRow, report)

    # When a file is missing or unreadable, references to it are skipped (None) rather than
    # reported row by row: the "file not found" error already says what is wrong.
    region_names: set[str] | None = None
    site_names: set[str] | None = None

    if regions := load(data_dir / REGIONS, RegionRow, report):
        region_names = check_tree(regions, report, "region")
    if sites := load(data_dir / SITES, SiteRow, report):
        site_names = check_sites(sites, report, region_names, site_groups, tenants)
    if locations := load(data_dir / LOCATIONS, LocationRow, report):
        check_locations(locations, report, site_names, tenants)

    site_groups.report_unchecked(report)
    tenants.report_unchecked(report)
    report.issues.sort(key=lambda issue: (issue.file, issue.line))
    return report

"""Offline pre-flight checks for ``data/``.

Validation never imports pynetbox and never touches the network. It reads the CSV files, checks
every row against its schema (:mod:`netbox_sot_bootstrap.models`), then checks that every
reference points at an object the dataset defines. It collects every problem and returns them
all together, so one run shows everything that needs fixing.

Covered so far: tenants, site groups, regions, manufacturers, sites, locations, rack roles,
rack types, racks, providers, circuit types, provider accounts, provider networks and
circuits. More files are added one at a time.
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
    COLOR_PATTERN,
    CircuitRow,
    CircuitTypeRow,
    LocationRow,
    ManufacturerRow,
    ProviderAccountRow,
    ProviderNetworkRow,
    ProviderRow,
    RackRoleRow,
    RackRow,
    RackTypeRow,
    RegionRow,
    SiteGroupRow,
    SiteRow,
    TenantRow,
)

REGIONS = "01_regions.csv"
MANUFACTURERS = "02_manufacturers.csv"
SITES = "05_sites.csv"
LOCATIONS = "07_locations.csv"
RACK_ROLES = "07a_rack_roles.csv"
RACK_TYPES = "07b_rack_types.csv"
RACKS = "08_racks.csv"
PROVIDERS = "09_providers.csv"
CIRCUIT_TYPES = "09a_circuit_types.csv"
PROVIDER_ACCOUNTS = "10_provider_accounts.csv"
PROVIDER_NETWORKS = "11_provider_networks.csv"
CIRCUITS = "12_circuits.csv"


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
    if kind == "missing" or error["input"] is None:  # blank cells arrive as None
        return "must not be empty"
    if kind == "string_pattern_mismatch":
        if error.get("ctx", {}).get("pattern") == COLOR_PATTERN:
            return "must be 6 lowercase hex digits without '#', such as 9e9e9e"
        return "may only contain lowercase letters, digits, '-' and '_'"
    if kind == "int_parsing":
        return "must be a whole number"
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


def _check_ref(
    report: Report,
    table: Table,
    line: int,
    column: str,
    value: str,
    defined: set[str] | None,
    message: str,
) -> None:
    """Report ``value`` if it is set but not in ``defined``. ``None`` means "cannot check"."""
    if defined is not None and value and value not in defined:
        report.error(table.name, line, column, value, message)


def check_tree(table: Table, report: Report, what: str) -> set[str]:
    """Names and slugs are unique, and an optional ``parent`` is defined above its children.

    Used for regions and site groups (which nest inside their own file) and for tenants,
    manufacturers, rack roles, providers and circuit types (which have no parent column, so
    only the uniqueness checks apply).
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
        message = f"region is not defined in {REGIONS}"
        _check_ref(report, table, line, "region", row["region"], regions, message)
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
) -> set[tuple[str, str]]:
    """Location names only need to be unique within their site, and a parent must share it.

    Returns every ``(site, location name)`` pair, which is how racks point at a location.
    """
    every_key = {(row["site"], row["name"]) for _, row in table.rows}
    every_name = {name for _, name in every_key}
    names, slugs = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        site, name, slug, parent = row["site"], row["name"], row["slug"], row["parent"]
        _check_ref(report, table, line, "site", site, sites, f"site is not defined in {SITES}")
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

    return every_key


def check_rack_types(table: Table, report: Report, manufacturers: set[str] | None) -> set[str]:
    """Each rack type's manufacturer exists; models and slugs are unique in the whole file.

    NetBox only needs a model to be unique per manufacturer, but racks name their type by
    model alone, so two manufacturers sharing a model name would make that reference ambiguous.
    """
    models, slugs = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        message = f"manufacturer is not defined in {MANUFACTURERS}"
        _check_ref(report, table, line, "manufacturer", row["manufacturer"], manufacturers, message)
        if row["model"]:
            _claim_unique(report, table, line, models, (row["model"],), "model", "rack type model")
        if row["slug"]:
            _claim_unique(report, table, line, slugs, (row["slug"],), "slug", "rack type slug")

    return {row["model"] for _, row in table.rows if row["model"]}


def check_racks(
    table: Table,
    report: Report,
    sites: set[str] | None,
    locations: set[tuple[str, str]] | None,
    tenants: Lookup,
    rack_roles: set[str] | None,
    rack_types: set[str] | None,
) -> None:
    """A rack's site, location (at that site), tenant, role and type all exist.

    Rack names must be unique per site: devices find their rack by site and rack name.
    """
    location_names = {name for _, name in locations} if locations is not None else set()
    names = FirstSeen()

    for line, row in table.rows:
        site, name, location = row["site"], row["name"], row["location"]
        site_known = sites is None or site in sites
        _check_ref(report, table, line, "site", site, sites, f"site is not defined in {SITES}")

        # If the site itself is unknown, the site error above already explains the row.
        if location and site_known and locations is not None and (site, location) not in locations:
            if location in location_names:
                message = f"location exists, but not at site {site!r}; it must be the same site"
            else:
                message = f"location is not defined in {LOCATIONS}"
            report.error(table.name, line, "location", location, message)

        if site and name:
            _claim_unique(
                report, table, line, names, (site, name), "name", "rack name at this site"
            )
        tenants.check(report, table.name, line, "tenant", row["tenant"])
        message = f"rack role is not defined in {RACK_ROLES}"
        _check_ref(report, table, line, "role", row["role"], rack_roles, message)
        message = f"rack type is not defined in {RACK_TYPES}"
        _check_ref(report, table, line, "rack_type", row["rack_type"], rack_types, message)


def check_provider_accounts(
    table: Table, report: Report, providers: set[str] | None
) -> set[tuple[str, str]]:
    """Each account's provider exists; names and account numbers are unique per provider.

    Returns every ``(provider, account name)`` pair, which is how circuits point at an account.
    """
    names, numbers = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        provider, name, number = row["provider"], row["name"], row["account"]
        message = f"provider is not defined in {PROVIDERS}"
        _check_ref(report, table, line, "provider", provider, providers, message)
        if provider and name:
            what = "provider account name for this provider"
            _claim_unique(report, table, line, names, (provider, name), "name", what)
        if provider and number:
            what = "account number for this provider"
            _claim_unique(report, table, line, numbers, (provider, number), "account", what)

    return {(row["provider"], row["name"]) for _, row in table.rows if row["name"]}


def check_provider_networks(table: Table, report: Report, providers: set[str] | None) -> None:
    """Each network's provider exists; names are unique per provider."""
    names = FirstSeen()

    for line, row in table.rows:
        provider, name = row["provider"], row["name"]
        message = f"provider is not defined in {PROVIDERS}"
        _check_ref(report, table, line, "provider", provider, providers, message)
        if provider and name:
            what = "provider network name for this provider"
            _claim_unique(report, table, line, names, (provider, name), "name", what)


def check_circuits(
    table: Table,
    report: Report,
    providers: set[str] | None,
    circuit_types: set[str] | None,
    accounts: set[tuple[str, str]] | None,
) -> None:
    """A circuit's provider and type exist, and its account belongs to the same provider.

    Circuit IDs are unique per provider, as in NetBox.
    """
    account_owners: dict[str, list[str]] = {}
    for owner, name in sorted(accounts or ()):
        account_owners.setdefault(name, []).append(owner)
    cids = FirstSeen()

    for line, row in table.rows:
        provider, cid, account = row["provider"], row["cid"], row["provider_account"]
        provider_known = providers is None or provider in providers
        message = f"provider is not defined in {PROVIDERS}"
        _check_ref(report, table, line, "provider", provider, providers, message)
        message = f"circuit type is not defined in {CIRCUIT_TYPES}"
        _check_ref(report, table, line, "type", row["type"], circuit_types, message)

        # If the provider itself is unknown, the provider error above already explains the row.
        if (
            account
            and provider_known
            and accounts is not None
            and (provider, account) not in accounts
        ):
            if owners := account_owners.get(account):
                message = (
                    f"provider account belongs to {', '.join(map(repr, owners))}, "
                    f"not {provider!r}; it must be the circuit's provider"
                )
            else:
                message = f"provider account is not defined in {PROVIDER_ACCOUNTS}"
            report.error(table.name, line, "provider_account", account, message)

        if provider and cid:
            what = "circuit ID for this provider"
            _claim_unique(report, table, line, cids, (provider, cid), "cid", what)


def validate_dataset(data_dir: Path) -> Report:
    """Check ``data_dir`` and return every problem found. Never raises on bad data."""
    report = Report()
    site_groups = Lookup.find(data_dir, "site group", "*_site_groups.csv", SiteGroupRow, report)
    tenants = Lookup.find(data_dir, "tenant", "*_tenants.csv", TenantRow, report)

    # When a file is missing or unreadable, references to it are skipped (None) rather than
    # reported row by row: the "file not found" error already says what is wrong.
    region_names: set[str] | None = None
    manufacturer_names: set[str] | None = None
    site_names: set[str] | None = None
    location_keys: set[tuple[str, str]] | None = None
    rack_role_names: set[str] | None = None
    rack_type_models: set[str] | None = None
    provider_names: set[str] | None = None
    circuit_type_names: set[str] | None = None
    account_keys: set[tuple[str, str]] | None = None

    if regions := load(data_dir / REGIONS, RegionRow, report):
        region_names = check_tree(regions, report, "region")
    if manufacturers := load(data_dir / MANUFACTURERS, ManufacturerRow, report):
        manufacturer_names = check_tree(manufacturers, report, "manufacturer")
    if sites := load(data_dir / SITES, SiteRow, report):
        site_names = check_sites(sites, report, region_names, site_groups, tenants)
    if locations := load(data_dir / LOCATIONS, LocationRow, report):
        location_keys = check_locations(locations, report, site_names, tenants)
    if rack_roles := load(data_dir / RACK_ROLES, RackRoleRow, report):
        rack_role_names = check_tree(rack_roles, report, "rack role")
    if rack_types := load(data_dir / RACK_TYPES, RackTypeRow, report):
        rack_type_models = check_rack_types(rack_types, report, manufacturer_names)
    if racks := load(data_dir / RACKS, RackRow, report):
        check_racks(
            racks, report, site_names, location_keys, tenants, rack_role_names, rack_type_models
        )
    if providers := load(data_dir / PROVIDERS, ProviderRow, report):
        provider_names = check_tree(providers, report, "provider")
    if circuit_types := load(data_dir / CIRCUIT_TYPES, CircuitTypeRow, report):
        circuit_type_names = check_tree(circuit_types, report, "circuit type")
    if accounts := load(data_dir / PROVIDER_ACCOUNTS, ProviderAccountRow, report):
        account_keys = check_provider_accounts(accounts, report, provider_names)
    if networks := load(data_dir / PROVIDER_NETWORKS, ProviderNetworkRow, report):
        check_provider_networks(networks, report, provider_names)
    if circuits := load(data_dir / CIRCUITS, CircuitRow, report):
        check_circuits(circuits, report, provider_names, circuit_type_names, account_keys)

    site_groups.report_unchecked(report)
    tenants.report_unchecked(report)
    report.issues.sort(key=lambda issue: (issue.file, issue.line))
    return report

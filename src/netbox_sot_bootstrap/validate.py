"""Offline pre-flight checks for ``data/``.

Validation never imports pynetbox and never touches the network. It reads the CSV files, checks
every row against its schema (:mod:`netbox_sot_bootstrap.models`), then checks that every
reference points at an object the dataset defines. It collects every problem and returns them
all together, so one run shows everything that needs fixing.

Covered so far: tenants, site groups, regions, manufacturers, sites, locations, rack roles,
rack types, racks, providers, circuit types, provider accounts, provider networks, circuits,
VRFs, IPAM roles, VLAN groups, VLANs, prefixes, device roles, platforms, device types (YAML),
devices, power panels, power feeds, PDUs, port channels, cables, cluster types, clusters,
cluster hosts, virtual machines, VM addresses, WLAN groups, wireless LANs, config contexts
(JSON), contact roles, contacts and contact assignments: every file in ``data/``.
"""

from __future__ import annotations

import csv
import ipaddress
import json
import math
import re
from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from netbox_sot_bootstrap.models import (
    COLOR_PATTERN,
    FIBRE_CABLES,
    INTERFACE_TYPE_PATTERN,
    LAG,
    CableRow,
    CircuitRow,
    CircuitTypeRow,
    ClusterHostRow,
    ClusterRow,
    ClusterTypeRow,
    ConfigContextFile,
    ContactAssignmentRow,
    ContactRoleRow,
    ContactRow,
    DeviceRoleRow,
    DeviceRow,
    DeviceTypeFile,
    DeviceWithPlatformRow,
    IpamRoleRow,
    LocationRow,
    ManufacturerRow,
    PduRow,
    PlatformRow,
    PortChannelRow,
    PowerFeedRow,
    PowerPanelRow,
    PrefixRow,
    ProviderAccountRow,
    ProviderNetworkRow,
    ProviderRow,
    RackRoleRow,
    RackRow,
    RackTypeRow,
    RegionRow,
    SiteGroupRow,
    SitePrefixRow,
    SiteRow,
    TenantRow,
    VirtualMachineRow,
    VlanGroupRow,
    VlanRow,
    VmAddressRow,
    VrfRow,
    WirelessLanGroupRow,
    WirelessLanRow,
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
VLAN_GROUPS = "06_vlan_groups.csv"
VRFS = "12a_vrfs.csv"
IPAM_ROLES = "12b_ipam_roles.csv"
VLANS = "13_vlans.csv"
CONTAINER_PREFIXES = "14_prefix_scoped.csv"
SITE_PREFIXES = "15_prefixes_with_vlan.csv"
DEVICE_ROLES = "03_device_roles.csv"
PLATFORMS = "04_device_platforms.csv"
DEVICE_TYPES = "device_types"  # a folder of YAML files, one per model
RACKED_DEVICES = "16_devices_with_rack.csv"
HOSTS = "17_devices_with_rack_position.csv"
POWER_PANELS = "18_power_panels.csv"
POWER_FEEDS = "19_power_feeds.csv"
PDUS = "20_pdus.csv"
PORT_CHANNELS = "21_portchannel.csv"
CABLES = "22_cables.csv"
CLUSTER_TYPES = "22a_cluster_types.csv"
CLUSTERS = "23_clusters.csv"
CLUSTER_HOSTS = "24_device_mapping.csv"
VIRTUAL_MACHINES = "25_virtual_machines.csv"
VM_ADDRESSES = "26_vm_ip_assignment.csv"
WLAN_GROUPS = "27_wlan_groups.csv"
WIRELESS_LANS = "28_wireless_lans.csv"
CONFIG_CONTEXTS = "29_config_context_*.json"  # one file per context
CONTACT_ROLES = "29a_contact_roles.csv"
CONTACTS = "29b_contacts.csv"
CONTACT_ASSIGNMENTS = "30_contact_assignments.csv"

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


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
        pattern = error.get("ctx", {}).get("pattern")
        if pattern == COLOR_PATTERN:
            return "must be 6 lowercase hex digits without '#', such as 9e9e9e"
        if pattern == INTERFACE_TYPE_PATTERN:
            return "must be a NetBox interface type, such as 1000base-t or lag"
        return "may only contain lowercase letters, digits, '-' and '_'"
    if kind == "int_parsing":
        return "must be a whole number"
    if kind == "decimal_parsing":
        return "must be a number"
    if kind == "extra_forbidden":
        return "is not a known key; settings belong under data"
    if kind == "value_error":  # raised by our own validators, already worded for people
        return error["msg"].removeprefix("Value error, ")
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
    defined: Collection[str] | None,
    message: str,
) -> None:
    """Report ``value`` if it is set but not in ``defined``. ``None`` means "cannot check"."""
    if defined is not None and value and value not in defined:
        report.error(table.name, line, column, value, message)


def check_tree(table: Table, report: Report, what: str) -> set[str]:
    """Names and slugs are unique, and an optional ``parent`` is defined above its children.

    Used for regions and site groups (which nest inside their own file) and for tenants,
    manufacturers, rack roles, providers, circuit types, IPAM roles and VLAN groups (which have
    no parent column, so only the uniqueness checks apply).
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


def _check_location(
    report: Report,
    table: Table,
    line: int,
    site: str,
    location: str,
    locations: set[tuple[str, str]] | None,
) -> None:
    """``location`` (if set) exists at ``site``. Call only when the site itself is known."""
    if not location or locations is None or (site, location) in locations:
        return
    if any(name == location for _, name in locations):
        message = f"location exists, but not at site {site!r}; it must be the same site"
    else:
        message = f"location is not defined in {LOCATIONS}"
    report.error(table.name, line, "location", location, message)


@dataclass(frozen=True)
class RackInfo:
    location: str
    height: int | None  # rack units; None when the rack type is unknown


def check_rack_types(
    table: Table, report: Report, manufacturers: set[str] | None
) -> dict[str, int | None]:
    """Each rack type's manufacturer exists; models and slugs are unique in the whole file.

    NetBox only needs a model to be unique per manufacturer, but racks name their type by
    model alone, so two manufacturers sharing a model name would make that reference ambiguous.
    Returns ``{model: height in rack units}``.
    """
    models, slugs = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        message = f"manufacturer is not defined in {MANUFACTURERS}"
        _check_ref(report, table, line, "manufacturer", row["manufacturer"], manufacturers, message)
        if row["model"]:
            _claim_unique(report, table, line, models, (row["model"],), "model", "rack type model")
        if row["slug"]:
            _claim_unique(report, table, line, slugs, (row["slug"],), "slug", "rack type slug")

    return {row["model"]: _as_int(row["u_height"]) for _, row in table.rows if row["model"]}


def check_racks(
    table: Table,
    report: Report,
    sites: set[str] | None,
    locations: set[tuple[str, str]] | None,
    tenants: Lookup,
    rack_roles: set[str] | None,
    rack_types: dict[str, int | None] | None,
) -> dict[tuple[str, str], RackInfo]:
    """A rack's site, location (at that site), tenant, role and type all exist.

    Rack names must be unique per site: devices find their rack by site and rack name.
    Returns ``{(site, rack name): RackInfo}``.
    """
    names = FirstSeen()
    racks: dict[tuple[str, str], RackInfo] = {}

    for line, row in table.rows:
        site, name, location = row["site"], row["name"], row["location"]
        _check_ref(report, table, line, "site", site, sites, f"site is not defined in {SITES}")
        # If the site itself is unknown, the site error above already explains the row.
        if sites is None or site in sites:
            _check_location(report, table, line, site, location, locations)

        if site and name:
            height = (rack_types or {}).get(row["rack_type"])
            racks.setdefault((site, name), RackInfo(location, height))
            _claim_unique(
                report, table, line, names, (site, name), "name", "rack name at this site"
            )
        tenants.check(report, table.name, line, "tenant", row["tenant"])
        message = f"rack role is not defined in {RACK_ROLES}"
        _check_ref(report, table, line, "role", row["role"], rack_roles, message)
        message = f"rack type is not defined in {RACK_TYPES}"
        _check_ref(report, table, line, "rack_type", row["rack_type"], rack_types, message)

    return racks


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


# --- IPAM ------------------------------------------------------------------------------------


def _as_int(text: str) -> int | None:
    """A cell as a whole number, or ``None`` (the row schema reports bad numbers)."""
    return int(text) if text.isdigit() else None


def _inside(inner: Network, outer: Network) -> bool:
    if isinstance(inner, ipaddress.IPv4Network) and isinstance(outer, ipaddress.IPv4Network):
        return inner.subnet_of(outer)
    if isinstance(inner, ipaddress.IPv6Network) and isinstance(outer, ipaddress.IPv6Network):
        return inner.subnet_of(outer)
    return False


def check_vrfs(table: Table, report: Report) -> set[str]:
    """VRF names and route distinguishers are unique."""
    names, rds = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        if row["name"]:
            _claim_unique(report, table, line, names, (row["name"],), "name", "VRF name")
        if row["rd"]:
            _claim_unique(report, table, line, rds, (row["rd"],), "rd", "route distinguisher")

    return {row["name"] for _, row in table.rows if row["name"]}


def check_vlan_groups(
    table: Table, report: Report, sites: set[str] | None
) -> dict[str, str | None]:
    """Names and slugs are unique, a group's site exists, and a site has at most one group.

    Prefixes give a site and a VID; the VLAN is that VID in the site's group, so a second
    group at the same site would make that ambiguous. Returns ``{group name: site}``.
    """
    check_tree(table, report, "VLAN group")
    per_site = FirstSeen()

    for line, row in table.rows:
        site = row["site"]
        _check_ref(report, table, line, "site", site, sites, f"site is not defined in {SITES}")
        if site and row["name"]:
            what = "VLAN group for this site"
            _claim_unique(report, table, line, per_site, (site,), "site", what)

    return {row["name"]: row["site"] or None for _, row in table.rows if row["name"]}


def check_vlans(
    table: Table,
    report: Report,
    groups: dict[str, str | None] | None,
    roles: set[str] | None,
) -> dict[str, set[int]]:
    """A VLAN's group and role exist; VIDs and names are unique within a group.

    Returns ``{group name: VIDs}``.
    """
    group_names = set(groups) if groups is not None else None
    vids, names = FirstSeen(), FirstSeen()
    found: dict[str, set[int]] = {}

    for line, row in table.rows:
        group, name, vid = row["group"], row["name"], _as_int(row["vid"])
        message = f"VLAN group is not defined in {VLAN_GROUPS}"
        _check_ref(report, table, line, "group", group, group_names, message)
        message = f"role is not defined in {IPAM_ROLES}"
        _check_ref(report, table, line, "role", row["role"], roles, message)
        if group and vid is not None:
            what = "VID in this VLAN group"
            _claim_unique(report, table, line, vids, (group, str(vid)), "vid", what)
            found.setdefault(group, set()).add(vid)
        if group and name:
            what = "VLAN name in this VLAN group"
            _claim_unique(report, table, line, names, (group, name), "name", what)

    return found


def _check_prefixes(
    table: Table, report: Report, vrfs: set[str] | None
) -> list[tuple[int, dict[str, str], Network]]:
    """Checks every prefix file shares: the VRF exists and no prefix appears twice in a VRF.

    Returns the rows whose prefix is a valid network (the row schema reports the rest).
    """
    seen = FirstSeen()
    parsed: list[tuple[int, dict[str, str], Network]] = []

    for line, row in table.rows:
        vrf = row["vrf"]
        _check_ref(report, table, line, "vrf", vrf, vrfs, f"VRF is not defined in {VRFS}")
        try:
            network = ipaddress.ip_network(row["prefix"])
        except ValueError:
            continue
        if "/" not in row["prefix"]:
            continue
        key = (vrf, str(network))
        _claim_unique(report, table, line, seen, key, "prefix", "prefix in this VRF")
        parsed.append((line, row, network))

    return parsed


def check_container_prefixes(
    table: Table, report: Report, vrfs: set[str] | None
) -> dict[str, list[Network]]:
    """Returns the ``container`` prefixes per VRF (``""`` is the global table)."""
    containers: dict[str, list[Network]] = {}
    for _, row, network in _check_prefixes(table, report, vrfs):
        if row["status"] == "container":
            containers.setdefault(row["vrf"], []).append(network)
    return containers


def _report_overlaps(
    table: Table, report: Report, parsed: list[tuple[int, dict[str, str], Network]]
) -> None:
    """Two prefixes in one VRF must not overlap. Exact duplicates are reported elsewhere."""
    by_vrf: dict[str, list[tuple[Network, int]]] = {}
    for line, row, network in parsed:
        by_vrf.setdefault(row["vrf"], []).append((network, line))

    for networks in by_vrf.values():
        # Sorted by start address, a prefix overlaps an earlier one exactly when it starts
        # before the furthest end seen so far.
        networks.sort(key=lambda n: (n[0].version, int(n[0].network_address), n[0].prefixlen))
        widest: tuple[Network, int] | None = None
        for network, line in networks:
            if widest is not None and widest[0].version == network.version:
                start, end = int(network.network_address), int(widest[0].broadcast_address)
                if start <= end and network != widest[0]:
                    message = f"overlaps {widest[0]} on line {widest[1]}"
                    report.error(table.name, line, "prefix", str(network), message)
            if (
                widest is None
                or widest[0].version != network.version
                or int(network.broadcast_address) > int(widest[0].broadcast_address)
            ):
                widest = (network, line)


def check_site_prefixes(
    table: Table,
    report: Report,
    vrfs: set[str] | None,
    sites: set[str] | None,
    groups: dict[str, str | None] | None,
    vlans: dict[str, set[int]] | None,
    containers: dict[str, list[Network]] | None,
) -> list[tuple[str, str, Network]]:
    """A site prefix's site exists, its VLAN is in that site's VLAN group, it sits inside a
    container prefix of the same VRF, and it overlaps no other site prefix in that VRF.

    Returns ``(vrf, site, network)`` for every valid prefix: IP addresses must sit in one.
    """
    site_group: dict[str, str] = {}
    for group, group_site in (groups or {}).items():
        if group_site:
            site_group.setdefault(group_site, group)
    parsed = _check_prefixes(table, report, vrfs)

    for line, row, network in parsed:
        vrf, site, vid = row["vrf"], row["site"], _as_int(row["vlan"])
        _check_ref(report, table, line, "site", site, sites, f"site is not defined in {SITES}")
        site_known = sites is None or site in sites

        # If the site itself is unknown, the site error above already explains the row.
        if vid is not None and site and site_known and groups is not None and vlans is not None:
            vlan_group = site_group.get(site)
            if vlan_group is None:
                message = f"site {site!r} has no VLAN group in {VLAN_GROUPS}"
            elif vid not in vlans.get(vlan_group, set()):
                message = (
                    f"VLAN {vid} is not defined in {vlan_group!r}, the VLAN group of site {site!r}"
                )
            else:
                message = ""
            if message:
                report.error(table.name, line, "vlan", row["vlan"], message)

        # An unknown VRF has no containers; the VRF error already explains the row.
        if containers is not None and (vrfs is None or not vrf or vrf in vrfs):
            where = f"VRF {vrf!r}" if vrf else "the global table"
            if network in containers.get(vrf, []):
                message = f"already defined as a container in {CONTAINER_PREFIXES}"
                report.error(table.name, line, "prefix", row["prefix"], message)
            elif not any(_inside(network, outer) for outer in containers.get(vrf, [])):
                message = f"not inside any container prefix of {where} in {CONTAINER_PREFIXES}"
                report.error(table.name, line, "prefix", row["prefix"], message)

    _report_overlaps(table, report, parsed)
    return [(row["vrf"], row["site"], network) for _, row, network in parsed]


# --- devices ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class DeviceTypeInfo:
    model: str
    u_height: float
    full_depth: bool
    interfaces: dict[str, str]  # interface name -> type, such as 'Ethernet1/1' -> '25gbase-x-sfp28'


def _scalar(value: object) -> str:
    """A value worth showing in a report: scalars only, never a whole mapping or list."""
    return str(value) if isinstance(value, str | int | float | bool) else ""


def load_device_types(
    folder: Path, report: Report, manufacturers: set[str] | None
) -> dict[tuple[str, str], DeviceTypeInfo] | None:
    """Read and check every YAML file under ``data/device_types/``.

    Each file matches :class:`~netbox_sot_bootstrap.models.DeviceTypeFile`; its manufacturer
    exists; model and slug are unique per manufacturer (NetBox's rule; devices name both);
    interface names are unique within the file. Returns ``{(manufacturer, model): info}``,
    or ``None`` when the folder is missing.
    """
    label = f"{folder.name}/"
    if not folder.is_dir():
        report.error(label, 0, "", "", "folder not found")
        return None

    paths = sorted(p for p in folder.rglob("*") if p.suffix in {".yaml", ".yml"})
    first_model: dict[tuple[str, str], str] = {}
    first_slug: dict[tuple[str, str], str] = {}
    found: dict[tuple[str, str], DeviceTypeInfo] = {}

    for path in paths:
        name = path.relative_to(folder.parent).as_posix()
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            line = mark.line + 1 if mark is not None else 0
            problem = getattr(exc, "problem", None) or "cannot be parsed"
            report.error(name, line, "", "", f"not valid YAML: {problem}")
            continue
        if not isinstance(data, dict):
            report.error(name, 0, "", "", "must be a YAML mapping of keys to values")
            continue
        try:
            device_type = DeviceTypeFile.model_validate(data)
        except ValidationError as exc:
            for error in exc.errors():
                column = ".".join(str(part) for part in error["loc"])
                if error["type"] == "missing":
                    report.error(name, 0, column, "", "is required")
                else:
                    report.error(name, 0, column, _scalar(error["input"]), _describe(error))
            continue

        maker, model = device_type.manufacturer, device_type.model
        if manufacturers is not None and maker not in manufacturers:
            message = f"manufacturer is not defined in {MANUFACTURERS}"
            report.error(name, 0, "manufacturer", maker, message)
        for key, first, column, what in (
            ((maker, model), first_model, "model", "device type model for this manufacturer"),
            ((maker, device_type.slug), first_slug, "slug", "device type slug"),
        ):
            if key in first:
                report.error(
                    name, 0, column, key[1], f"duplicate {what}, first used in {first[key]}"
                )
            else:
                first[key] = name
        seen: dict[str, int] = {}
        interfaces: dict[str, str] = {}
        for index, interface in enumerate(device_type.interfaces):
            earlier = seen.setdefault(interface.name, index)
            if earlier != index:
                column = f"interfaces.{index}.name"
                message = f"duplicate interface name, first used at interfaces.{earlier}"
                report.error(name, 0, column, interface.name, message)
            interfaces.setdefault(interface.name, interface.type)
        found.setdefault(
            (maker, model),
            DeviceTypeInfo(model, device_type.u_height, device_type.is_full_depth, interfaces),
        )

    report.rows_checked[label] = len(paths)
    return found


def check_platforms(table: Table, report: Report, manufacturers: set[str] | None) -> dict[str, str]:
    """Names and slugs are unique; a platform's manufacturer (optional) exists.

    Returns ``{platform: manufacturer}`` (``""`` when the platform is not tied to one).
    """
    check_tree(table, report, "platform")
    for line, row in table.rows:
        message = f"manufacturer is not defined in {MANUFACTURERS}"
        _check_ref(report, table, line, "manufacturer", row["manufacturer"], manufacturers, message)
    return {row["name"]: row["manufacturer"] for _, row in table.rows if row["name"]}


@dataclass
class DeviceContext:
    """What device rows are checked against. One context is shared by every device file, so
    names and rack units are unique across files, not just within one.
    """

    sites: set[str] | None
    locations: set[tuple[str, str]] | None
    racks: dict[tuple[str, str], RackInfo] | None
    tenants: Lookup
    roles: set[str] | None
    manufacturers: set[str] | None
    device_types: dict[tuple[str, str], DeviceTypeInfo] | None
    platforms: dict[str, str] | None
    names: dict[str, tuple[str, int]] = field(default_factory=dict)  # name -> (file, line)
    units: dict[tuple[str, str, int, str], str] = field(default_factory=dict)  # -> device
    # Every device by name, with its type (None when the type is unknown): what interfaces
    # and cables are checked against.
    types: dict[str, DeviceTypeInfo | None] = field(default_factory=dict)
    device_sites: dict[str, str] = field(default_factory=dict)  # for cluster membership


def _check_rack(
    report: Report,
    table: Table,
    line: int,
    site: str,
    rack: str,
    location: str,
    racks: dict[tuple[str, str], RackInfo] | None,
) -> RackInfo | None:
    """``rack`` (if set) exists at ``site`` and, when the row names a location, is in it.

    Call only when the site itself is known. Returns the rack, or ``None`` if there is none.
    """
    if not rack or racks is None:
        return None
    info = racks.get((site, rack))
    if info is None:
        if any(rack_name == rack for _, rack_name in racks):
            message = f"rack exists, but not at site {site!r}; it must be the same site"
        else:
            message = f"rack is not defined in {RACKS}"
        report.error(table.name, line, "rack", rack, message)
        return None
    if location and info.location and location != info.location:
        message = f"rack {rack!r} is in location {info.location!r}, not {location!r}"
        report.error(table.name, line, "location", location, message)
    return info


def _check_placement(
    report: Report,
    table: Table,
    line: int,
    row: dict[str, str],
    ctx: DeviceContext,
    device_type: DeviceTypeInfo | None,
) -> None:
    """The rack is at the device's site and location, and the device fits in free units."""
    name, site, rack, face = row["name"], row["site"], row["rack"], row["face"]
    position_text = row.get("position", "")  # 20_pdus.csv has no position column
    position = _as_int(position_text)

    if position_text and not rack:
        report.error(table.name, line, "position", position_text, "a rack position needs a rack")
        return
    if face and not rack:
        report.error(table.name, line, "face", face, "a rack face needs a rack")
        return
    if position_text and not face:
        report.error(table.name, line, "face", "", "a rack position needs a face (front or rear)")
        return

    info = _check_rack(report, table, line, site, rack, row["location"], ctx.racks)
    if info is None or position is None or device_type is None or face not in {"front", "rear"}:
        return

    if device_type.u_height == 0:
        message = "a 0U device type cannot have a rack position"
        report.error(table.name, line, "position", position_text, message)
        return
    top = position + math.ceil(device_type.u_height) - 1
    if info.height is not None and top > info.height:
        message = f"needs U{position} to U{top}, but rack {rack!r} is only {info.height}U"
        report.error(table.name, line, "position", position_text, message)
        return

    # A full-depth device blocks the same units on both faces of the rack.
    faces = ("front", "rear") if device_type.full_depth else (face,)
    wanted = [(site, rack, unit, f) for unit in range(position, top + 1) for f in faces]
    for key in wanted:
        if holder := ctx.units.get(key):
            message = f"U{key[2]} ({key[3]}) of rack {rack!r} is already taken by {holder!r}"
            report.error(table.name, line, "position", row["position"], message)
            return
    for key in wanted:
        ctx.units[key] = name


def check_devices(table: Table, report: Report, ctx: DeviceContext) -> None:
    """A device's site, location, rack, tenant, role, type and platform exist and agree.

    Device names are unique across every device file: cables point at devices by name.
    """
    for line, row in table.rows:
        name, site, maker, model = row["name"], row["site"], row["manufacturer"], row["device_type"]
        _check_ref(report, table, line, "site", site, ctx.sites, f"site is not defined in {SITES}")
        site_known = ctx.sites is None or site in ctx.sites
        if site_known:
            _check_location(report, table, line, site, row["location"], ctx.locations)
        ctx.tenants.check(report, table.name, line, "tenant", row["tenant"])
        message = f"device role is not defined in {DEVICE_ROLES}"
        _check_ref(report, table, line, "role", row["role"], ctx.roles, message)
        message = f"manufacturer is not defined in {MANUFACTURERS}"
        _check_ref(report, table, line, "manufacturer", maker, ctx.manufacturers, message)

        # If the manufacturer is unknown, its error above already explains the device type.
        device_type = None
        maker_known = ctx.manufacturers is None or maker in ctx.manufacturers
        if ctx.device_types is not None and model and maker and maker_known:
            device_type = ctx.device_types.get((maker, model))
            if device_type is None:
                message = f"device type is not defined in {DEVICE_TYPES}/{maker}/"
                report.error(table.name, line, "device_type", model, message)

        platform = row.get("platform", "")
        if platform and ctx.platforms is not None:
            if platform not in ctx.platforms:
                message = f"platform is not defined in {PLATFORMS}"
                report.error(table.name, line, "platform", platform, message)
            elif (owner := ctx.platforms[platform]) and maker and owner != maker:
                message = f"platform is for manufacturer {owner!r}, not {maker!r}"
                report.error(table.name, line, "platform", platform, message)

        if name:
            ctx.types.setdefault(name, device_type)
            ctx.device_sites.setdefault(name, site)
            first = ctx.names.setdefault(name, (table.name, line))
            if first != (table.name, line):
                where = f"line {first[1]}" if first[0] == table.name else f"{first[0]}:{first[1]}"
                message = f"duplicate device name, first used on {where}"
                report.error(table.name, line, "name", name, message)

        if site_known:
            _check_placement(report, table, line, row, ctx, device_type)


# --- power -----------------------------------------------------------------------------------


def check_power_panels(
    table: Table,
    report: Report,
    sites: set[str] | None,
    locations: set[tuple[str, str]] | None,
) -> dict[tuple[str, str], str]:
    """A panel's site and location (at that site) exist; names are unique per site, as in NetBox.

    Returns ``{(site, panel name): location}``, which is how feeds find their panel.
    """
    names = FirstSeen()

    for line, row in table.rows:
        site, name = row["site"], row["name"]
        _check_ref(report, table, line, "site", site, sites, f"site is not defined in {SITES}")
        if sites is None or site in sites:
            _check_location(report, table, line, site, row["location"], locations)
        if site and name:
            what = "power panel name at this site"
            _claim_unique(report, table, line, names, (site, name), "name", what)

    return {(row["site"], row["name"]): row["location"] for _, row in table.rows if row["name"]}


def check_power_feeds(
    table: Table,
    report: Report,
    sites: set[str] | None,
    locations: set[tuple[str, str]] | None,
    panels: dict[tuple[str, str], str] | None,
    racks: dict[tuple[str, str], RackInfo] | None,
) -> None:
    """A feed's panel and rack are at its site and location; names are unique per panel.

    Electrical sense: only a DC feed may have a negative voltage (NetBox's rule), and a DC
    feed has no phases, so it cannot be three-phase.
    """
    names = FirstSeen()

    for line, row in table.rows:
        name, site, panel, location = row["name"], row["site"], row["power_panel"], row["location"]
        _check_ref(report, table, line, "site", site, sites, f"site is not defined in {SITES}")

        # If the site itself is unknown, the site error above already explains the row.
        if sites is None or site in sites:
            _check_location(report, table, line, site, location, locations)
            if panel and panels is not None:
                if (site, panel) not in panels:
                    if any(panel_name == panel for _, panel_name in panels):
                        message = f"power panel exists, but not at site {site!r}"
                        message += "; it must be the same site"
                    else:
                        message = f"power panel is not defined in {POWER_PANELS}"
                    report.error(table.name, line, "power_panel", panel, message)
                elif location and (where := panels[(site, panel)]) and where != location:
                    message = f"power panel {panel!r} is in location {where!r}, not {location!r}"
                    report.error(table.name, line, "location", location, message)
            _check_rack(report, table, line, site, row["rack"], location, racks)

        if row["supply"] == "dc" and row["phase"] == "three-phase":
            message = "a DC feed has no phases; use single-phase or an AC supply"
            report.error(table.name, line, "phase", row["phase"], message)
        voltage = row["voltage"]
        if row["supply"] == "ac" and voltage.startswith("-") and voltage[1:].isdigit():
            message = "only a DC feed can have a negative voltage"
            report.error(table.name, line, "voltage", voltage, message)

        if site and panel and name:
            what = "power feed name on this panel"
            _claim_unique(report, table, line, names, (site, panel, name), "name", what)


# --- interfaces and cables -------------------------------------------------------------------

DEVICE_FILES = f"{RACKED_DEVICES}, {HOSTS} or {PDUS}"


def _is_rj45(interface_type: str) -> bool:
    """A copper twisted-pair port, such as 1000base-t, 10gbase-t or 100base-tx."""
    return re.search(r"base-t(x|1)?$", interface_type) is not None


def check_port_channels(
    table: Table, report: Report, devices: dict[str, DeviceTypeInfo | None] | None
) -> dict[str, set[str]]:
    """LAGs and their member interfaces.

    A LAG (type ``lag``) is a new, virtual interface: it may not reuse a physical interface's
    name and cannot itself join a LAG. Any other row is a physical interface: it must exist in
    the device's type with the same type, and its LAG must be defined above it on the same
    device. Interfaces are unique per device. Returns ``{device: LAG names}``.
    """
    every_lag = {(row["device"], row["name"]) for _, row in table.rows if row["type"] == LAG}
    lags: dict[str, set[str]] = {}
    seen = FirstSeen()

    for line, row in table.rows:
        device, name, kind, lag = row["device"], row["name"], row["type"], row["lag_name"]
        if devices is not None and device and device not in devices:
            message = f"device is not defined in {DEVICE_FILES}"
            report.error(table.name, line, "device", device, message)
            continue
        if device and name:
            what = "interface on this device"
            _claim_unique(report, table, line, seen, (device, name), "name", what)
        device_type = devices.get(device) if devices is not None else None

        if kind == LAG:
            if lag:
                message = "a LAG cannot be a member of another LAG"
                report.error(table.name, line, "lag_name", lag, message)
            if device_type is not None and name in device_type.interfaces:
                message = (
                    f"a LAG cannot reuse the name of a physical interface of "
                    f"device type {device_type.model!r}"
                )
                report.error(table.name, line, "name", name, message)
            if device and name:
                lags.setdefault(device, set()).add(name)
            continue

        # A malformed type is already reported by the row schema.
        if device_type is not None and name and re.fullmatch(INTERFACE_TYPE_PATTERN, kind):
            expected = device_type.interfaces.get(name)
            if expected is None:
                message = f"not an interface of device type {device_type.model!r}"
                report.error(table.name, line, "name", name, message)
            elif expected != kind:
                message = f"device type {device_type.model!r} defines {name} as {expected!r}"
                report.error(table.name, line, "type", kind, message)
        if lag and lag not in lags.get(device, set()):
            if (device, lag) in every_lag:
                message = "LAG is defined further down; move it above this row"
            else:
                message = f"LAG is not defined for this device in {PORT_CHANNELS}"
            report.error(table.name, line, "lag_name", lag, message)

    return lags


def check_cables(
    table: Table,
    report: Report,
    devices: dict[str, DeviceTypeInfo | None] | None,
    lags: dict[str, set[str]],
) -> None:
    """Both ends exist, are physical interfaces, and carry no other cable.

    Also: a cable cannot loop back to the same interface, a length needs a unit, and a fibre
    cable cannot end on a copper RJ-45 port.
    """
    cabled = FirstSeen()

    for line, row in table.rows:
        ends: list[tuple[str, str, str, str | None]] = []  # (side, device, interface, type)
        for side in ("a", "b"):
            device, name = row[f"side_{side}_device"], row[f"side_{side}_name"]
            device_column, name_column = f"side_{side}_device", f"side_{side}_name"
            if not device or not name:
                continue
            if devices is not None and device not in devices:
                message = f"device is not defined in {DEVICE_FILES}"
                report.error(table.name, line, device_column, device, message)
                continue
            if name in lags.get(device, set()):
                message = "a LAG is virtual and cannot be cabled; cable its member interfaces"
                report.error(table.name, line, name_column, name, message)
                continue
            device_type = devices.get(device) if devices is not None else None
            port_type = None
            if device_type is not None:
                port_type = device_type.interfaces.get(name)
                if port_type is None:
                    message = f"not an interface of device type {device_type.model!r}"
                    report.error(table.name, line, name_column, name, message)
                    continue
            ends.append((side, device, name, port_type))

        if len(ends) == 2 and ends[0][1:3] == ends[1][1:3]:
            message = "a cable cannot connect an interface to itself"
            report.error(table.name, line, "side_b_name", ends[1][2], message)
            continue

        cable_type = row["type"]
        fibre = cable_type.split("-")[0] in FIBRE_CABLES
        for side, device, name, port_type in ends:
            column = f"side_{side}_name"
            first = cabled.claim((device, name), line)
            if first is not None:
                message = f"interface already has a cable, on line {first}"
                report.error(table.name, line, column, name, message)
            if fibre and port_type and _is_rj45(port_type):
                message = (
                    f"a fibre cable ({cable_type}) cannot end on a copper RJ-45 port ({port_type})"
                )
                report.error(table.name, line, column, name, message)

        if row["length"] and not row["length_unit"]:
            report.error(table.name, line, "length_unit", "", "a cable length needs a unit")


# --- virtualization --------------------------------------------------------------------------


def check_clusters(
    table: Table, report: Report, cluster_types: set[str] | None, sites: set[str] | None
) -> dict[str, str]:
    """A cluster's type and site exist; names are unique, as hosts and VMs name their cluster.

    Returns ``{cluster: site}`` (``""`` when the cluster has no site).
    """
    names = FirstSeen()

    for line, row in table.rows:
        message = f"cluster type is not defined in {CLUSTER_TYPES}"
        _check_ref(report, table, line, "type", row["type"], cluster_types, message)
        _check_ref(
            report, table, line, "site", row["site"], sites, f"site is not defined in {SITES}"
        )
        if row["name"]:
            _claim_unique(report, table, line, names, (row["name"],), "name", "cluster name")

    return {row["name"]: row["site"] for _, row in table.rows if row["name"]}


def _check_cluster_site(
    report: Report,
    table: Table,
    line: int,
    column: str,
    value: str,
    site: str,
    cluster: str,
    clusters: dict[str, str],
) -> None:
    """``site`` is the cluster's site, when the cluster has one (NetBox's rule)."""
    cluster_site = clusters.get(cluster)
    if cluster_site and site and site != cluster_site:
        message = f"is at site {site!r}, but cluster {cluster!r} is at site {cluster_site!r}"
        report.error(table.name, line, column, value, message)


def check_cluster_hosts(
    table: Table,
    report: Report,
    devices: dict[str, str] | None,
    clusters: dict[str, str] | None,
) -> None:
    """Each host is a defined device at its cluster's site; a device joins one cluster only.

    ``devices`` maps every device name to its site.
    """
    hosts = FirstSeen()

    for line, row in table.rows:
        device, cluster = row["device_name"], row["cluster_name"]
        device_known = devices is None or device in devices
        if not device_known:
            message = f"device is not defined in {DEVICE_FILES}"
            report.error(table.name, line, "device_name", device, message)
        message = f"cluster is not defined in {CLUSTERS}"
        _check_ref(report, table, line, "cluster_name", cluster, clusters, message)
        if devices is not None and device_known and clusters is not None:
            site = devices.get(device, "")
            _check_cluster_site(report, table, line, "device_name", device, site, cluster, clusters)
        if device:
            first = hosts.claim((device,), line)
            if first is not None:
                message = f"a device joins one cluster only; it is already mapped on line {first}"
                report.error(table.name, line, "device_name", device, message)


def check_virtual_machines(
    table: Table,
    report: Report,
    sites: set[str] | None,
    clusters: dict[str, str] | None,
    platforms: dict[str, str] | None,
    tenants: Lookup,
) -> dict[str, str]:
    """A VM's site, cluster, platform and tenant exist, and the VM is at its cluster's site.

    VM names are unique: IP addresses point at VMs by name. Returns ``{VM name: site}``.
    """
    names = FirstSeen()

    for line, row in table.rows:
        name, site, cluster = row["name"], row["site"], row["cluster"]
        _check_ref(report, table, line, "site", site, sites, f"site is not defined in {SITES}")
        message = f"cluster is not defined in {CLUSTERS}"
        _check_ref(report, table, line, "cluster", cluster, clusters, message)
        message = f"platform is not defined in {PLATFORMS}"
        _check_ref(report, table, line, "platform", row["platform"], platforms, message)
        tenants.check(report, table.name, line, "tenant", row["tenant"])
        if clusters is not None and (sites is None or site in sites):
            _check_cluster_site(report, table, line, "site", site, site, cluster, clusters)
        if name:
            _claim_unique(report, table, line, names, (name,), "name", "virtual machine name")

    return {row["name"]: row["site"] for _, row in table.rows if row["name"]}


def check_vm_addresses(
    table: Table,
    report: Report,
    vms: dict[str, str] | None,
    vrfs: set[str] | None,
    prefixes: list[tuple[str, str, Network]] | None,
    tenants: Lookup,
) -> None:
    """Each address is on a defined VM, unique in its VRF, and sits in a prefix of the VM's
    site in that VRF, with the prefix's length. IPv4 network and broadcast addresses cannot
    be assigned to an interface (NetBox's rule).
    """
    seen = FirstSeen()

    for line, row in table.rows:
        vm, vrf, text = row["vm_name"], row["vrf"], row["address"]
        message = f"virtual machine is not defined in {VIRTUAL_MACHINES}"
        _check_ref(report, table, line, "vm_name", vm, vms, message)
        _check_ref(report, table, line, "vrf", vrf, vrfs, f"VRF is not defined in {VRFS}")
        tenants.check(report, table.name, line, "tenant", row["tenant"])
        if "/" not in text:
            continue  # the row schema reports it
        try:
            address = ipaddress.ip_interface(text)
        except ValueError:
            continue

        network = address.network
        if address.version == 4 and network.prefixlen < 31:
            if address.ip == network.network_address:
                message = f"is the network address of {network}; it cannot be assigned"
                report.error(table.name, line, "address", text, message)
                continue
            if address.ip == network.broadcast_address:
                message = f"is the broadcast address of {network}; it cannot be assigned"
                report.error(table.name, line, "address", text, message)
                continue

        what = "IP address in this VRF"
        _claim_unique(report, table, line, seen, (vrf, str(address.ip)), "address", what)

        # If the VM or VRF is unknown, the errors above already explain the row.
        site = (vms or {}).get(vm)
        if prefixes is None or site is None or (vrfs is not None and vrf and vrf not in vrfs):
            continue
        holders = [n for v, s, n in prefixes if v == vrf and s == site and address.ip in n]
        where = f"VRF {vrf!r}" if vrf else "the global table"
        if not holders:
            message = f"not inside any prefix of site {site!r} in {where} in {SITE_PREFIXES}"
            report.error(table.name, line, "address", text, message)
        elif (best := max(holders, key=lambda n: n.prefixlen)) != network:
            message = f"sits in {best}, so it needs /{best.prefixlen}"
            report.error(table.name, line, "address", text, message)


# --- wireless --------------------------------------------------------------------------------


def vlan_groups_by_name(table: Table) -> dict[str, list[str]]:
    """Every VLAN name with the VLAN groups that use it, each group once, in file order."""
    found: dict[str, dict[str, None]] = {}
    for _, row in table.rows:
        if row["name"]:
            found.setdefault(row["name"], {})[row["group"]] = None
    return {name: list(groups) for name, groups in found.items()}


def check_wireless_lans(
    table: Table,
    report: Report,
    groups: set[str] | None,
    vlans: dict[str, list[str]] | None,
    tenants: Lookup,
) -> None:
    """A wireless LAN's group, VLAN and tenant exist; SSIDs are unique; open means unencrypted.

    SSIDs are unique because the loader finds a wireless LAN by its SSID. The VLAN is found by
    name, so that name must belong to exactly one VLAN group.
    """
    ssids = FirstSeen()

    for line, row in table.rows:
        message = f"WLAN group is not defined in {WLAN_GROUPS}"
        _check_ref(report, table, line, "group", row["group"], groups, message)
        vlan = row["vlan"]
        if vlan and vlans is not None:
            owners = vlans.get(vlan, [])
            if not owners:
                report.error(table.name, line, "vlan", vlan, f"VLAN is not defined in {VLANS}")
            elif len(owners) > 1:
                message = (
                    f"VLAN name is used in {len(owners)} VLAN groups "
                    f"({', '.join(map(repr, owners))}); rename one so it can be found by name"
                )
                report.error(table.name, line, "vlan", vlan, message)
        tenants.check(report, table.name, line, "tenant", row["tenant"])
        if row["auth_type"] == "open" and row["auth_cipher"] not in {"", "auto"}:
            message = "an open network has no encryption; use auto or leave it blank"
            report.error(table.name, line, "auth_cipher", row["auth_cipher"], message)
        if row["ssid"]:
            _claim_unique(report, table, line, ssids, (row["ssid"],), "ssid", "SSID")


# --- config contexts -------------------------------------------------------------------------

# Key names that suggest a credential, which does not belong in a git-tracked source of truth.
SECRET_KEY = re.compile(r"community|passw(or)?d|secret|token|api_?key|private_?key", re.I)
IP_LIST_KEYS = ("dns", "syslog")  # settings whose values must be IP addresses


def _secret_keys(value: object, path: str) -> Iterable[str]:
    """The path of every key under ``value`` whose name suggests a credential."""
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}"
            if SECRET_KEY.search(str(key)):
                yield here
            yield from _secret_keys(item, here)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _secret_keys(item, f"{path}.{index}")


def _is_ip_address(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def load_config_contexts(data_dir: Path, report: Report, regions: set[str] | None) -> None:
    """Check every ``29_config_context_*.json`` file.

    Each is a JSON object in NetBox's config-context shape; names are unique; every region it
    applies to exists; no key under ``data`` looks like a credential; ``dns`` and ``syslog``
    are lists of IP addresses.
    """
    paths = sorted(data_dir.glob(CONFIG_CONTEXTS))
    first_name: dict[str, str] = {}

    for path in paths:
        name = path.name
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            report.error(name, exc.lineno, "", "", f"not valid JSON: {exc.msg}")
            continue
        if not isinstance(raw, dict):
            report.error(name, 0, "", "", "must be a JSON object")
            continue
        try:
            context = ConfigContextFile.model_validate(raw)
        except ValidationError as exc:
            for error in exc.errors():
                column = ".".join(str(part) for part in error["loc"])
                if error["type"] == "missing":
                    report.error(name, 0, column, "", "is required")
                else:
                    report.error(name, 0, column, _scalar(error["input"]), _describe(error))
            continue

        if (first := first_name.setdefault(context.name, name)) != name:
            message = f"duplicate config context name, first used in {first}"
            report.error(name, 0, "name", context.name, message)
        for index, region in enumerate(context.regions):
            if regions is not None and region not in regions:
                message = f"region is not defined in {REGIONS}"
                report.error(name, 0, f"regions.{index}", region, message)
        for where in _secret_keys(context.data, "data"):
            message = "looks like a credential; keep secrets out of the source of truth"
            report.error(name, 0, where, "", message)
        for key in IP_LIST_KEYS:
            values = context.data.get(key)
            if values is None:
                continue
            if not isinstance(values, list):
                message = "must be a list of IP addresses"
                report.error(name, 0, f"data.{key}", _scalar(values), message)
                continue
            for index, value in enumerate(values):
                if not _is_ip_address(value):
                    column = f"data.{key}.{index}"
                    report.error(name, 0, column, _scalar(value), "is not an IP address")

    report.rows_checked[CONFIG_CONTEXTS] = len(paths)


# --- contacts --------------------------------------------------------------------------------


def check_contacts(table: Table, report: Report) -> set[str]:
    """Contact names are unique: assignments point at contacts by name."""
    names = FirstSeen()
    for line, row in table.rows:
        if row["name"]:
            _claim_unique(report, table, line, names, (row["name"],), "name", "contact name")
    return {row["name"] for _, row in table.rows if row["name"]}


def check_contact_assignments(
    table: Table,
    report: Report,
    sites: set[str] | None,
    contacts: set[str] | None,
    roles: set[str] | None,
) -> None:
    """The object, contact and role exist; a contact holds a role at an object once (NetBox's
    rule); an object has at most one primary contact per role.
    """
    seen, primaries = FirstSeen(), FirstSeen()

    for line, row in table.rows:
        kind, target, contact, role = (
            row["object_type"],
            row["object_name"],
            row["contact"],
            row["role"],
        )
        if kind == "site":
            message = f"site is not defined in {SITES}"
            _check_ref(report, table, line, "object_name", target, sites, message)
        message = f"contact is not defined in {CONTACTS}"
        _check_ref(report, table, line, "contact", contact, contacts, message)
        message = f"contact role is not defined in {CONTACT_ROLES}"
        _check_ref(report, table, line, "role", role, roles, message)

        if kind and target and contact and role:
            first = seen.claim((kind, target, contact, role), line)
            if first is not None:
                message = f"this contact already has this role here, on line {first}"
                report.error(table.name, line, "contact", contact, message)
        if row["priority"] == "primary" and kind and target and role:
            first = primaries.claim((kind, target, role), line)
            if first is not None:
                message = f"{kind} {target!r} already has a primary {role!r}, on line {first}"
                report.error(table.name, line, "priority", "primary", message)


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
    rack_type_models: dict[str, int | None] | None = None
    rack_info: dict[tuple[str, str], RackInfo] | None = None
    device_role_names: set[str] | None = None
    platform_makers: dict[str, str] | None = None
    provider_names: set[str] | None = None
    circuit_type_names: set[str] | None = None
    account_keys: set[tuple[str, str]] | None = None
    vlan_groups: dict[str, str | None] | None = None
    vrf_names: set[str] | None = None
    ipam_role_names: set[str] | None = None
    vlan_ids: dict[str, set[int]] | None = None
    containers: dict[str, list[Network]] | None = None

    if regions := load(data_dir / REGIONS, RegionRow, report):
        region_names = check_tree(regions, report, "region")
    if manufacturers := load(data_dir / MANUFACTURERS, ManufacturerRow, report):
        manufacturer_names = check_tree(manufacturers, report, "manufacturer")
    if device_roles := load(data_dir / DEVICE_ROLES, DeviceRoleRow, report):
        device_role_names = check_tree(device_roles, report, "device role")
    if platforms := load(data_dir / PLATFORMS, PlatformRow, report):
        platform_makers = check_platforms(platforms, report, manufacturer_names)
    device_types = load_device_types(data_dir / DEVICE_TYPES, report, manufacturer_names)
    if sites := load(data_dir / SITES, SiteRow, report):
        site_names = check_sites(sites, report, region_names, site_groups, tenants)
    if groups := load(data_dir / VLAN_GROUPS, VlanGroupRow, report):
        vlan_groups = check_vlan_groups(groups, report, site_names)
    if locations := load(data_dir / LOCATIONS, LocationRow, report):
        location_keys = check_locations(locations, report, site_names, tenants)
    if rack_roles := load(data_dir / RACK_ROLES, RackRoleRow, report):
        rack_role_names = check_tree(rack_roles, report, "rack role")
    if rack_types := load(data_dir / RACK_TYPES, RackTypeRow, report):
        rack_type_models = check_rack_types(rack_types, report, manufacturer_names)
    if racks := load(data_dir / RACKS, RackRow, report):
        rack_info = check_racks(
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
    if vrfs := load(data_dir / VRFS, VrfRow, report):
        vrf_names = check_vrfs(vrfs, report)
    if ipam_roles := load(data_dir / IPAM_ROLES, IpamRoleRow, report):
        ipam_role_names = check_tree(ipam_roles, report, "role")
    vlan_names: dict[str, list[str]] | None = None
    if vlans := load(data_dir / VLANS, VlanRow, report):
        vlan_ids = check_vlans(vlans, report, vlan_groups, ipam_role_names)
        vlan_names = vlan_groups_by_name(vlans)
    if supernets := load(data_dir / CONTAINER_PREFIXES, PrefixRow, report):
        containers = check_container_prefixes(supernets, report, vrf_names)
    site_prefixes: list[tuple[str, str, Network]] | None = None
    if prefixes := load(data_dir / SITE_PREFIXES, SitePrefixRow, report):
        site_prefixes = check_site_prefixes(
            prefixes, report, vrf_names, site_names, vlan_groups, vlan_ids, containers
        )

    devices = DeviceContext(
        sites=site_names,
        locations=location_keys,
        racks=rack_info,
        tenants=tenants,
        roles=device_role_names,
        manufacturers=manufacturer_names,
        device_types=device_types,
        platforms=platform_makers,
    )
    # Interfaces and cables can only say "device not defined" if every device file loaded.
    all_devices_loaded = True
    if racked := load(data_dir / RACKED_DEVICES, DeviceWithPlatformRow, report):
        check_devices(racked, report, devices)
    else:
        all_devices_loaded = False
    if hosts := load(data_dir / HOSTS, DeviceRow, report):
        check_devices(hosts, report, devices)
    else:
        all_devices_loaded = False

    panel_locations: dict[tuple[str, str], str] | None = None
    if panels := load(data_dir / POWER_PANELS, PowerPanelRow, report):
        panel_locations = check_power_panels(panels, report, site_names, location_keys)
    if feeds := load(data_dir / POWER_FEEDS, PowerFeedRow, report):
        check_power_feeds(feeds, report, site_names, location_keys, panel_locations, rack_info)
    if pdus := load(data_dir / PDUS, PduRow, report):
        check_devices(pdus, report, devices)  # PDUs are devices: same names, racks and types
    else:
        all_devices_loaded = False

    device_index = devices.types if all_devices_loaded else None
    lags: dict[str, set[str]] = {}
    if port_channels := load(data_dir / PORT_CHANNELS, PortChannelRow, report):
        lags = check_port_channels(port_channels, report, device_index)
    if cables := load(data_dir / CABLES, CableRow, report):
        check_cables(cables, report, device_index, lags)

    cluster_type_names: set[str] | None = None
    cluster_sites: dict[str, str] | None = None
    vm_sites: dict[str, str] | None = None
    if cluster_types := load(data_dir / CLUSTER_TYPES, ClusterTypeRow, report):
        cluster_type_names = check_tree(cluster_types, report, "cluster type")
    if clusters := load(data_dir / CLUSTERS, ClusterRow, report):
        cluster_sites = check_clusters(clusters, report, cluster_type_names, site_names)
    if hosts_map := load(data_dir / CLUSTER_HOSTS, ClusterHostRow, report):
        device_site_index = devices.device_sites if all_devices_loaded else None
        check_cluster_hosts(hosts_map, report, device_site_index, cluster_sites)
    if vms := load(data_dir / VIRTUAL_MACHINES, VirtualMachineRow, report):
        vm_sites = check_virtual_machines(
            vms, report, site_names, cluster_sites, platform_makers, tenants
        )
    if addresses := load(data_dir / VM_ADDRESSES, VmAddressRow, report):
        check_vm_addresses(addresses, report, vm_sites, vrf_names, site_prefixes, tenants)

    wlan_group_names: set[str] | None = None
    if wlan_groups := load(data_dir / WLAN_GROUPS, WirelessLanGroupRow, report):
        wlan_group_names = check_tree(wlan_groups, report, "WLAN group")
    if wireless_lans := load(data_dir / WIRELESS_LANS, WirelessLanRow, report):
        check_wireless_lans(wireless_lans, report, wlan_group_names, vlan_names, tenants)

    load_config_contexts(data_dir, report, region_names)
    contact_role_names: set[str] | None = None
    contact_names: set[str] | None = None
    if contact_roles := load(data_dir / CONTACT_ROLES, ContactRoleRow, report):
        contact_role_names = check_tree(contact_roles, report, "contact role")
    if contacts := load(data_dir / CONTACTS, ContactRow, report):
        contact_names = check_contacts(contacts, report)
    if assignments := load(data_dir / CONTACT_ASSIGNMENTS, ContactAssignmentRow, report):
        check_contact_assignments(
            assignments, report, site_names, contact_names, contact_role_names
        )

    site_groups.report_unchecked(report)
    tenants.report_unchecked(report)
    report.issues.sort(key=lambda issue: (issue.file, issue.line))
    return report

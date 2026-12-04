"""Validator tests. Each test builds a tiny dataset in a temp folder and breaks one thing."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from netbox_sot_bootstrap.cli import app
from netbox_sot_bootstrap.validate import Issue, Severity, validate_dataset

REGIONS_HEADER = "name,parent,slug,description"
SITES_HEADER = "name,slug,status,region,group,tenant,description"
LOCATIONS_HEADER = "name,site,parent,slug,status,tenant,description"
TENANTS_HEADER = "name,slug,description"
SITE_GROUPS_HEADER = "name,slug,parent,description"
MANUFACTURERS_HEADER = "name,slug,description"
RACK_ROLES_HEADER = "name,slug,color,description"
RACK_TYPES_HEADER = "manufacturer,model,slug,form_factor,width,u_height,description"
RACKS_HEADER = "site,name,status,location,tenant,role,rack_type"
PROVIDERS_HEADER = "name,slug,description"
CIRCUIT_TYPES_HEADER = "name,slug,description"
ACCOUNTS_HEADER = "name,account,provider,description"
NETWORKS_HEADER = "name,provider,description"
CIRCUITS_HEADER = "cid,provider,type,provider_account,status,commit_rate"
VLAN_GROUPS_HEADER = "name,slug,site,description"
VRFS_HEADER = "name,rd,description"
IPAM_ROLES_HEADER = "name,slug,weight,description"
VLANS_HEADER = "name,vid,group,role,description,status"
CONTAINERS_HEADER = "prefix,vrf,status,description"
SITE_PREFIXES_HEADER = "prefix,vrf,status,site,vlan,description"

GOOD_REGIONS = [
    "Europe,,europe,Continent",
    "France,Europe,france,Country",
    "Paris,France,paris,City",
]
GOOD_SITES = [
    "FR-PAR-DC1,fr-par-dc1,active,Paris,,,Paris DC",
    "FR-PAR-BO1,fr-par-bo1,active,Paris,,,Paris office",
]
GOOD_LOCATIONS = [
    "Floor 01,FR-PAR-DC1,,floor-01-dc1,active,,",
    "Room A,FR-PAR-DC1,Floor 01,room-a-dc1,active,,",
    "Floor 01,FR-PAR-BO1,,floor-01-bo1,active,,",  # same name, other site: allowed
]
GOOD_MANUFACTURERS = ["APC,apc,", "Panduit,panduit,"]
GOOD_RACK_ROLES = ["Compute,compute,2196f3,", "Core Networking,core-networking,aa1409,"]
GOOD_RACK_TYPES = [
    "APC,NetShelter SX,netshelter-sx,4-post-cabinet,19,42,",
    "Panduit,Net-Access N-Type,net-access-n-type,4-post-cabinet,19,48,",
]
GOOD_RACKS = [
    "FR-PAR-DC1,RK-01,active,Room A,,Compute,NetShelter SX",
    "FR-PAR-DC1,RK-02,active,Floor 01,,Core Networking,Net-Access N-Type",
    "FR-PAR-BO1,RK-01,planned,,,,",  # same name, other site; everything optional left blank
]
GOOD_PROVIDERS = ["Orange,orange,", "NTT,ntt,"]
GOOD_CIRCUIT_TYPES = ["MPLS,mpls,", "Direct Internet Access,dia,"]
GOOD_ACCOUNTS = ["ORANGE-FR,FR-001,Orange,", "NTT-JP,JP-001,NTT,"]
GOOD_NETWORKS = [
    "Orange IP,Orange,",
    "Global IP,NTT,",
    "Global IP,Orange,",  # same name, other provider: allowed
]
GOOD_CIRCUITS = [
    "CIR-001,Orange,MPLS,ORANGE-FR,active,100000",
    "CIR-001,NTT,Direct Internet Access,NTT-JP,planned,",  # same ID, other provider: allowed
    "CIR-002,NTT,MPLS,,active,",  # account and commit rate are optional
]
GOOD_VLAN_GROUPS = ["DC1-VLANS,dc1-vlans,FR-PAR-DC1,", "BO1-VLANS,bo1-vlans,FR-PAR-BO1,"]
GOOD_VRFS = ["CORP,65000:1,", "GUEST,,"]  # a route distinguisher is optional
GOOD_IPAM_ROLES = ["Users,users,1000,", "Voice,voice,1000,"]
GOOD_VLANS = [
    "USERS-DC1,100,DC1-VLANS,Users,,active",
    "VOICE-DC1,110,DC1-VLANS,Voice,,active",
    "USERS-BO1,100,BO1-VLANS,Users,,active",  # same VID, other group: allowed
]
GOOD_CONTAINERS = [
    "10.0.0.0/16,CORP,container,",
    "172.16.0.0/16,GUEST,container,",
    "10.0.0.0/16,GUEST,container,",  # same prefix, other VRF: allowed
]
GOOD_SITE_PREFIXES = [
    "10.0.1.0/24,CORP,active,FR-PAR-DC1,100,",
    "10.0.2.0/24,CORP,active,FR-PAR-DC1,110,",
    "10.0.3.0/24,CORP,active,FR-PAR-BO1,100,",
    "172.16.1.0/24,GUEST,active,FR-PAR-BO1,,",  # no VLAN: allowed
]

# Files that point at sites, emptied by tests that shrink 05_sites.csv.
SITE_DEPENDENT = {
    "07_locations.csv": LOCATIONS_HEADER,
    "08_racks.csv": RACKS_HEADER,
    "06_vlan_groups.csv": VLAN_GROUPS_HEADER,
    "13_vlans.csv": VLANS_HEADER,
    "15_prefixes_with_vlan.csv": SITE_PREFIXES_HEADER,
}


def write(folder: Path, name: str, header: str, rows: list[str], bom: bool = False) -> None:
    text = "\n".join([header, *rows]) + "\n"
    (folder / name).write_text(text, encoding="utf-8-sig" if bom else "utf-8")


def clear_site_dependents(folder: Path) -> None:
    for name, header in SITE_DEPENDENT.items():
        write(folder, name, header, [])


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    write(tmp_path, "01_regions.csv", REGIONS_HEADER, GOOD_REGIONS)
    write(tmp_path, "05_sites.csv", SITES_HEADER, GOOD_SITES)
    write(tmp_path, "07_locations.csv", LOCATIONS_HEADER, GOOD_LOCATIONS)
    write(tmp_path, "02_manufacturers.csv", MANUFACTURERS_HEADER, GOOD_MANUFACTURERS)
    write(tmp_path, "07a_rack_roles.csv", RACK_ROLES_HEADER, GOOD_RACK_ROLES)
    write(tmp_path, "07b_rack_types.csv", RACK_TYPES_HEADER, GOOD_RACK_TYPES)
    write(tmp_path, "08_racks.csv", RACKS_HEADER, GOOD_RACKS)
    write(tmp_path, "09_providers.csv", PROVIDERS_HEADER, GOOD_PROVIDERS)
    write(tmp_path, "09a_circuit_types.csv", CIRCUIT_TYPES_HEADER, GOOD_CIRCUIT_TYPES)
    write(tmp_path, "10_provider_accounts.csv", ACCOUNTS_HEADER, GOOD_ACCOUNTS)
    write(tmp_path, "11_provider_networks.csv", NETWORKS_HEADER, GOOD_NETWORKS)
    write(tmp_path, "12_circuits.csv", CIRCUITS_HEADER, GOOD_CIRCUITS)
    write(tmp_path, "06_vlan_groups.csv", VLAN_GROUPS_HEADER, GOOD_VLAN_GROUPS)
    write(tmp_path, "12a_vrfs.csv", VRFS_HEADER, GOOD_VRFS)
    write(tmp_path, "12b_ipam_roles.csv", IPAM_ROLES_HEADER, GOOD_IPAM_ROLES)
    write(tmp_path, "13_vlans.csv", VLANS_HEADER, GOOD_VLANS)
    write(tmp_path, "14_prefix_scoped.csv", CONTAINERS_HEADER, GOOD_CONTAINERS)
    write(tmp_path, "15_prefixes_with_vlan.csv", SITE_PREFIXES_HEADER, GOOD_SITE_PREFIXES)
    return tmp_path


def only_error(data_dir: Path) -> Issue:
    report = validate_dataset(data_dir)
    assert len(report.errors) == 1, "\n".join(str(i) for i in report.errors)
    return report.errors[0]


# --- the happy path -------------------------------------------------------------------------


def test_good_dataset_is_clean(dataset: Path) -> None:
    report = validate_dataset(dataset)
    assert report.issues == []
    assert report.rows_checked == {
        "01_regions.csv": 3,
        "02_manufacturers.csv": 2,
        "05_sites.csv": 2,
        "07_locations.csv": 3,
        "07a_rack_roles.csv": 2,
        "07b_rack_types.csv": 2,
        "08_racks.csv": 3,
        "09_providers.csv": 2,
        "09a_circuit_types.csv": 2,
        "10_provider_accounts.csv": 2,
        "11_provider_networks.csv": 3,
        "12_circuits.csv": 3,
        "06_vlan_groups.csv": 2,
        "12a_vrfs.csv": 2,
        "12b_ipam_roles.csv": 2,
        "13_vlans.csv": 3,
        "14_prefix_scoped.csv": 3,
        "15_prefixes_with_vlan.csv": 4,
    }


def test_excel_byte_order_mark_is_ignored(dataset: Path) -> None:
    write(dataset, "01_regions.csv", REGIONS_HEADER, GOOD_REGIONS, bom=True)
    assert validate_dataset(dataset).issues == []


# --- file and row shape ---------------------------------------------------------------------


def test_missing_file(dataset: Path) -> None:
    (dataset / "07_locations.csv").unlink()
    error = only_error(dataset)
    assert (error.file, error.line, error.message) == ("07_locations.csv", 0, "file not found")


def test_missing_column(dataset: Path) -> None:
    write(dataset, "01_regions.csv", "name,parent,description", ["Europe,,Continent"])
    errors = validate_dataset(dataset).errors
    assert [(e.file, e.line, e.column) for e in errors] == [("01_regions.csv", 1, "slug")]


def test_row_with_wrong_number_of_values(dataset: Path) -> None:
    write(dataset, "01_regions.csv", REGIONS_HEADER, [*GOOD_REGIONS, "Spain,Europe,spain"])
    error = only_error(dataset)
    assert (error.line, error.message) == (5, "row has 3 values but the header has 4")


# --- row schema -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bad_row", "column", "message"),
    [
        ("Spain,Europe,,Country", "slug", "must not be empty"),
        (",Europe,spain,Country", "name", "must not be empty"),
        ("Spain,Europe,Spain!,Country", "slug", "may only contain lowercase"),
        ("Spain,Europe,spain," + "x" * 201, "description", "at most 200 characters"),
    ],
)
def test_region_row_schema(dataset: Path, bad_row: str, column: str, message: str) -> None:
    write(dataset, "01_regions.csv", REGIONS_HEADER, [*GOOD_REGIONS, bad_row])
    error = only_error(dataset)
    assert (error.line, error.column) == (5, column)
    assert message in error.message


def test_site_status_must_be_a_netbox_choice(dataset: Path) -> None:
    write(dataset, "05_sites.csv", SITES_HEADER, ["FR-PAR-DC1,fr-par-dc1,Live,Paris,,,"])
    clear_site_dependents(dataset)
    error = only_error(dataset)
    assert (error.file, error.column, error.value) == ("05_sites.csv", "status", "Live")
    assert "'active'" in error.message


# --- regions --------------------------------------------------------------------------------


def test_region_parent_not_defined(dataset: Path) -> None:
    write(dataset, "01_regions.csv", REGIONS_HEADER, [*GOOD_REGIONS, "Texas,United States,texas,"])
    error = only_error(dataset)
    assert (error.line, error.column, error.value) == (5, "parent", "United States")
    assert error.message == "parent region is not defined in 01_regions.csv"


def test_region_parent_below_child(dataset: Path) -> None:
    write(dataset, "01_regions.csv", REGIONS_HEADER, [GOOD_REGIONS[1], GOOD_REGIONS[0]])
    write(dataset, "05_sites.csv", SITES_HEADER, [])
    clear_site_dependents(dataset)
    error = only_error(dataset)
    assert error.line == 2
    assert "further down" in error.message


def test_region_cannot_be_its_own_parent(dataset: Path) -> None:
    write(dataset, "01_regions.csv", REGIONS_HEADER, [*GOOD_REGIONS, "Loop,Loop,loop,"])
    assert "its own parent" in only_error(dataset).message


def test_duplicate_region_slug_points_at_first_use(dataset: Path) -> None:
    write(dataset, "01_regions.csv", REGIONS_HEADER, [*GOOD_REGIONS, "Paris 2,France,paris,"])
    error = only_error(dataset)
    assert (error.line, error.column) == (5, "slug")
    assert error.message == "duplicate region slug, first used on line 4"


# --- sites ----------------------------------------------------------------------------------


def test_site_region_not_defined(dataset: Path) -> None:
    write(dataset, "05_sites.csv", SITES_HEADER, [*GOOD_SITES, "X-1,x-1,active,Atlantis,,,"])
    error = only_error(dataset)
    assert (error.file, error.column, error.value) == ("05_sites.csv", "region", "Atlantis")


def test_duplicate_site_name(dataset: Path) -> None:
    write(dataset, "05_sites.csv", SITES_HEADER, [*GOOD_SITES, "FR-PAR-DC1,other,active,Paris,,,"])
    assert only_error(dataset).message == "duplicate site name, first used on line 2"


def test_missing_regions_file_does_not_cascade(dataset: Path) -> None:
    (dataset / "01_regions.csv").unlink()
    assert only_error(dataset).message == "file not found"


# --- locations ------------------------------------------------------------------------------


def test_location_site_not_defined(dataset: Path) -> None:
    write(dataset, "07_locations.csv", LOCATIONS_HEADER, ["Floor 01,NOPE,,floor-01,active,,"])
    write(dataset, "08_racks.csv", RACKS_HEADER, [])
    error = only_error(dataset)
    assert (error.column, error.value) == ("site", "NOPE")


def test_location_name_repeats_within_one_site(dataset: Path) -> None:
    extra = "Floor 01,FR-PAR-DC1,,floor-01-again,active,,"
    write(dataset, "07_locations.csv", LOCATIONS_HEADER, [*GOOD_LOCATIONS, extra])
    assert (
        only_error(dataset).message == "duplicate location name at this site, first used on line 2"
    )


def test_location_parent_must_be_at_the_same_site(dataset: Path) -> None:
    extra = "Room B,FR-PAR-BO1,Room A,room-b-bo1,active,,"
    write(dataset, "07_locations.csv", LOCATIONS_HEADER, [*GOOD_LOCATIONS, extra])
    assert "not at site 'FR-PAR-BO1'" in only_error(dataset).message


def test_location_parent_not_defined(dataset: Path) -> None:
    extra = "Room B,FR-PAR-DC1,Basement,room-b-dc1,active,,"
    write(dataset, "07_locations.csv", LOCATIONS_HEADER, [*GOOD_LOCATIONS, extra])
    assert only_error(dataset).message == "parent location is not defined in 07_locations.csv"


# --- tenants and site groups ----------------------------------------------------------------


def test_tenant_without_tenants_file_is_one_warning(dataset: Path) -> None:
    rows = [r.replace(",,,", ",,Ops,") for r in GOOD_SITES]
    write(dataset, "05_sites.csv", SITES_HEADER, rows)
    report = validate_dataset(dataset)
    assert report.errors == []
    [warning] = report.warnings
    assert (warning.severity, warning.column, warning.value) == (Severity.WARNING, "tenant", "Ops")
    assert "used by 2 rows" in warning.message


def test_tenant_checked_once_tenants_file_exists(dataset: Path) -> None:
    write(dataset, "00_tenants.csv", TENANTS_HEADER, ["IT Operations,it-operations,"])
    rows = [
        GOOD_SITES[0].replace(",,,", ",,IT Operations,"),
        GOOD_SITES[1].replace(",,,", ",,Ops,"),
    ]
    write(dataset, "05_sites.csv", SITES_HEADER, rows)
    error = only_error(dataset)
    assert (error.line, error.value, error.message) == (
        3,
        "Ops",
        "tenant is not defined in 00_tenants.csv",
    )


def test_site_group_checked_once_site_groups_file_exists(dataset: Path) -> None:
    write(dataset, "00_site_groups.csv", SITE_GROUPS_HEADER, ["Data Center,data-center,,"])
    rows = [GOOD_SITES[0].replace(",,,", ",Data Center,,"), GOOD_SITES[1].replace(",,,", ",HQ,,")]
    write(dataset, "05_sites.csv", SITES_HEADER, rows)
    error = only_error(dataset)
    assert (error.column, error.value) == ("group", "HQ")


def test_tenants_file_is_validated_itself(dataset: Path) -> None:
    write(dataset, "00_tenants.csv", TENANTS_HEADER, ["Ops,ops,", "Ops 2,ops,"])
    error = only_error(dataset)
    assert (error.file, error.line) == ("00_tenants.csv", 3)
    assert error.message == "duplicate tenant slug, first used on line 2"


def test_site_group_parent_must_be_above(dataset: Path) -> None:
    rows = ["Branch Office,branch-office,Offices,", "Offices,offices,,"]
    write(dataset, "00_site_groups.csv", SITE_GROUPS_HEADER, rows)
    error = only_error(dataset)
    assert error.message == "parent site group is defined further down; move it above this row"


def test_two_tenants_files_is_an_error(dataset: Path) -> None:
    write(dataset, "00_tenants.csv", TENANTS_HEADER, ["Ops,ops,"])
    write(dataset, "02_tenants.csv", TENANTS_HEADER, ["Ops,ops,"])
    error = only_error(dataset)
    assert (error.file, error.message) == (
        "02_tenants.csv",
        "more than one tenant file; keep only one",
    )


# --- manufacturers, rack roles and rack types -----------------------------------------------


def test_duplicate_manufacturer_slug(dataset: Path) -> None:
    write(dataset, "02_manufacturers.csv", MANUFACTURERS_HEADER, [*GOOD_MANUFACTURERS, "X,apc,"])
    error = only_error(dataset)
    assert (error.file, error.line, error.message) == (
        "02_manufacturers.csv",
        4,
        "duplicate manufacturer slug, first used on line 2",
    )


@pytest.mark.parametrize("color", ["#2196f3", "2196F3", "blue", ""])
def test_rack_role_color_is_six_lowercase_hex_digits(dataset: Path, color: str) -> None:
    write(dataset, "07a_rack_roles.csv", RACK_ROLES_HEADER, [*GOOD_RACK_ROLES, f"Lab,lab,{color},"])
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("07a_rack_roles.csv", 4, "color")
    expected = "must not be empty" if not color else "6 lowercase hex digits"
    assert expected in error.message


def test_duplicate_rack_role_name(dataset: Path) -> None:
    extra = "Compute,compute-2,2196f3,"
    write(dataset, "07a_rack_roles.csv", RACK_ROLES_HEADER, [*GOOD_RACK_ROLES, extra])
    assert only_error(dataset).message == "duplicate rack role name, first used on line 2"


@pytest.mark.parametrize(
    ("bad_row", "column", "message"),
    [
        ("APC,Wall,wall,wall-cabinet,20,12,", "width", "must be one of 10, 19, 21 or 23"),
        ("APC,Wall,wall,wall-cabinet,19,0,", "u_height", "greater than or equal to 1"),
        ("APC,Wall,wall,wall-cabinet,19,101,", "u_height", "less than or equal to 100"),
        ("APC,Wall,wall,wall-cabinet,19,12U,", "u_height", "must be a whole number"),
        ("APC,Wall,wall,wall-cabinet,19,,", "u_height", "must not be empty"),
        ("APC,Wall,wall,wall-mount,19,12,", "form_factor", "'wall-cabinet'"),
        ("APC,,wall,wall-cabinet,19,12,", "model", "must not be empty"),
    ],
)
def test_rack_type_row_schema(dataset: Path, bad_row: str, column: str, message: str) -> None:
    write(dataset, "07b_rack_types.csv", RACK_TYPES_HEADER, [*GOOD_RACK_TYPES, bad_row])
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("07b_rack_types.csv", 4, column)
    assert message in error.message


def test_rack_type_manufacturer_not_defined(dataset: Path) -> None:
    extra = "Rittal,VX IT,vx-it,4-post-cabinet,19,42,"
    write(dataset, "07b_rack_types.csv", RACK_TYPES_HEADER, [*GOOD_RACK_TYPES, extra])
    error = only_error(dataset)
    assert (error.column, error.value, error.message) == (
        "manufacturer",
        "Rittal",
        "manufacturer is not defined in 02_manufacturers.csv",
    )


def test_rack_type_model_unique_across_manufacturers(dataset: Path) -> None:
    # NetBox would allow this, but racks name their type by model alone.
    extra = "Panduit,NetShelter SX,panduit-netshelter-sx,4-post-cabinet,19,42,"
    write(dataset, "07b_rack_types.csv", RACK_TYPES_HEADER, [*GOOD_RACK_TYPES, extra])
    assert only_error(dataset).message == "duplicate rack type model, first used on line 2"


# --- racks ----------------------------------------------------------------------------------


def write_racks(dataset: Path, *extra: str) -> None:
    write(dataset, "08_racks.csv", RACKS_HEADER, [*GOOD_RACKS, *extra])


def test_rack_status_uses_netbox_rack_choices(dataset: Path) -> None:
    write_racks(dataset, "FR-PAR-DC1,RK-03,retired,,,,")  # a site status, not a rack status
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("08_racks.csv", 5, "status")
    assert "'deprecated'" in error.message


def test_rack_site_not_defined_is_one_error(dataset: Path) -> None:
    write_racks(dataset, "FR-NOPE,RK-03,active,Floor 01,,,")
    error = only_error(dataset)  # the location is not reported as well
    assert (error.column, error.value, error.message) == (
        "site",
        "FR-NOPE",
        "site is not defined in 05_sites.csv",
    )


def test_rack_location_must_be_at_the_same_site(dataset: Path) -> None:
    write_racks(dataset, "FR-PAR-BO1,RK-03,active,Room A,,,")
    error = only_error(dataset)
    assert (error.column, error.value) == ("location", "Room A")
    assert error.message == (
        "location exists, but not at site 'FR-PAR-BO1'; it must be the same site"
    )


def test_rack_location_not_defined(dataset: Path) -> None:
    write_racks(dataset, "FR-PAR-DC1,RK-03,active,Basement,,,")
    assert only_error(dataset).message == "location is not defined in 07_locations.csv"


def test_rack_role_not_defined(dataset: Path) -> None:
    write_racks(dataset, "FR-PAR-DC1,RK-03,active,,,Storage,")
    error = only_error(dataset)
    assert (error.column, error.value, error.message) == (
        "role",
        "Storage",
        "rack role is not defined in 07a_rack_roles.csv",
    )


def test_rack_type_not_defined(dataset: Path) -> None:
    write_racks(dataset, "FR-PAR-DC1,RK-03,active,,,,NetShelter SX 42U")
    error = only_error(dataset)
    assert (error.column, error.value, error.message) == (
        "rack_type",
        "NetShelter SX 42U",
        "rack type is not defined in 07b_rack_types.csv",
    )


def test_duplicate_rack_name_at_one_site(dataset: Path) -> None:
    write_racks(dataset, "FR-PAR-DC1,RK-01,active,Floor 01,,,")
    error = only_error(dataset)
    assert (error.line, error.message) == (
        5,
        "duplicate rack name at this site, first used on line 2",
    )


def test_rack_tenant_without_tenants_file_is_a_warning(dataset: Path) -> None:
    write_racks(dataset, "FR-PAR-DC1,RK-03,active,,Ops,,")
    report = validate_dataset(dataset)
    assert report.errors == []
    [warning] = report.warnings
    assert (warning.file, warning.column, warning.value) == ("08_racks.csv", "tenant", "Ops")


@pytest.mark.parametrize(
    "missing", ["02_manufacturers.csv", "07a_rack_roles.csv", "07b_rack_types.csv"]
)
def test_missing_rack_definitions_do_not_cascade(dataset: Path, missing: str) -> None:
    (dataset / missing).unlink()
    error = only_error(dataset)
    assert (error.file, error.message) == (missing, "file not found")


# --- providers, circuit types, provider accounts and networks -------------------------------


def test_duplicate_provider_name(dataset: Path) -> None:
    write(dataset, "09_providers.csv", PROVIDERS_HEADER, [*GOOD_PROVIDERS, "NTT,ntt-2,"])
    error = only_error(dataset)
    assert (error.file, error.line, error.message) == (
        "09_providers.csv",
        4,
        "duplicate provider name, first used on line 3",
    )


def test_duplicate_circuit_type_slug(dataset: Path) -> None:
    extra = "Point-to-Point,mpls,"
    write(dataset, "09a_circuit_types.csv", CIRCUIT_TYPES_HEADER, [*GOOD_CIRCUIT_TYPES, extra])
    assert only_error(dataset).message == "duplicate circuit type slug, first used on line 2"


def write_accounts(dataset: Path, *extra: str) -> None:
    write(dataset, "10_provider_accounts.csv", ACCOUNTS_HEADER, [*GOOD_ACCOUNTS, *extra])


def test_account_provider_not_defined(dataset: Path) -> None:
    write_accounts(dataset, "ATT-US,US-001,AT&T,")
    error = only_error(dataset)
    assert (error.file, error.column, error.value, error.message) == (
        "10_provider_accounts.csv",
        "provider",
        "AT&T",
        "provider is not defined in 09_providers.csv",
    )


def test_account_number_unique_per_provider(dataset: Path) -> None:
    write_accounts(dataset, "ORANGE-FR-2,FR-001,Orange,")
    error = only_error(dataset)
    assert (error.line, error.column) == (4, "account")
    assert error.message == "duplicate account number for this provider, first used on line 2"


def test_account_number_may_repeat_across_providers(dataset: Path) -> None:
    write_accounts(dataset, "NTT-JP-2,FR-001,NTT,")
    assert validate_dataset(dataset).issues == []


def test_account_name_unique_per_provider(dataset: Path) -> None:
    write_accounts(dataset, "ORANGE-FR,FR-002,Orange,")
    error = only_error(dataset)
    assert (error.line, error.column) == (4, "name")
    assert "duplicate provider account name for this provider" in error.message


def test_network_provider_not_defined(dataset: Path) -> None:
    extra = "Lumen IP,Lumen,"
    write(dataset, "11_provider_networks.csv", NETWORKS_HEADER, [*GOOD_NETWORKS, extra])
    error = only_error(dataset)
    assert (error.file, error.column, error.value) == (
        "11_provider_networks.csv",
        "provider",
        "Lumen",
    )


def test_network_name_unique_per_provider(dataset: Path) -> None:
    extra = "Orange IP,Orange,again"
    write(dataset, "11_provider_networks.csv", NETWORKS_HEADER, [*GOOD_NETWORKS, extra])
    assert (
        only_error(dataset).message
        == "duplicate provider network name for this provider, first used on line 2"
    )


# --- circuits -------------------------------------------------------------------------------


def write_circuits(dataset: Path, *extra: str) -> None:
    write(dataset, "12_circuits.csv", CIRCUITS_HEADER, [*GOOD_CIRCUITS, *extra])


def test_circuit_status_uses_netbox_circuit_choices(dataset: Path) -> None:
    write_circuits(dataset, "CIR-009,NTT,MPLS,,decommissioning,")  # a site status
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("12_circuits.csv", 5, "status")
    assert "'decommissioned'" in error.message


@pytest.mark.parametrize(
    ("rate", "message"),
    [
        ("0", "greater than or equal to 1"),
        ("-5", "greater than or equal to 1"),
        ("10G", "must be a whole number"),
        ("2147483648", "less than or equal to 2147483647"),
    ],
)
def test_circuit_commit_rate_is_whole_kbps(dataset: Path, rate: str, message: str) -> None:
    write_circuits(dataset, f"CIR-009,NTT,MPLS,,active,{rate}")
    error = only_error(dataset)
    assert (error.column, error.value) == ("commit_rate", rate)
    assert message in error.message


def test_circuit_provider_not_defined_is_one_error(dataset: Path) -> None:
    write_circuits(dataset, "CIR-009,AT&T,MPLS,ATT-US,active,")
    error = only_error(dataset)  # the unknown account is not reported as well
    assert (error.column, error.value, error.message) == (
        "provider",
        "AT&T",
        "provider is not defined in 09_providers.csv",
    )


def test_circuit_type_not_defined(dataset: Path) -> None:
    write_circuits(dataset, "CIR-009,NTT,Dark Fibre,,active,")
    error = only_error(dataset)
    assert (error.column, error.value, error.message) == (
        "type",
        "Dark Fibre",
        "circuit type is not defined in 09a_circuit_types.csv",
    )


def test_circuit_account_must_belong_to_its_provider(dataset: Path) -> None:
    write_circuits(dataset, "CIR-009,NTT,MPLS,ORANGE-FR,active,")
    error = only_error(dataset)
    assert (error.column, error.value) == ("provider_account", "ORANGE-FR")
    assert error.message == (
        "provider account belongs to 'Orange', not 'NTT'; it must be the circuit's provider"
    )


def test_circuit_account_not_defined(dataset: Path) -> None:
    write_circuits(dataset, "CIR-009,NTT,MPLS,NTT-US,active,")
    assert only_error(dataset).message == (
        "provider account is not defined in 10_provider_accounts.csv"
    )


def test_duplicate_circuit_id_for_one_provider(dataset: Path) -> None:
    write_circuits(dataset, "CIR-001,Orange,MPLS,,active,")
    error = only_error(dataset)
    assert (error.line, error.column) == (5, "cid")
    assert error.message == "duplicate circuit ID for this provider, first used on line 2"


@pytest.mark.parametrize(
    "missing", ["09_providers.csv", "09a_circuit_types.csv", "10_provider_accounts.csv"]
)
def test_missing_circuit_definitions_do_not_cascade(dataset: Path, missing: str) -> None:
    (dataset / missing).unlink()
    error = only_error(dataset)
    assert (error.file, error.message) == (missing, "file not found")


# --- VRFs, IPAM roles, VLAN groups and VLANs ------------------------------------------------


def test_vlan_group_site_not_defined(dataset: Path) -> None:
    extra = "X-VLANS,x-vlans,FR-NOPE,"
    write(dataset, "06_vlan_groups.csv", VLAN_GROUPS_HEADER, [*GOOD_VLAN_GROUPS, extra])
    error = only_error(dataset)
    assert (error.file, error.column, error.value) == ("06_vlan_groups.csv", "site", "FR-NOPE")


def test_one_vlan_group_per_site(dataset: Path) -> None:
    extra = "DC1-MORE,dc1-more,FR-PAR-DC1,"
    write(dataset, "06_vlan_groups.csv", VLAN_GROUPS_HEADER, [*GOOD_VLAN_GROUPS, extra])
    error = only_error(dataset)
    assert (error.line, error.column) == (4, "site")
    assert error.message == "duplicate VLAN group for this site, first used on line 2"


def test_duplicate_route_distinguisher(dataset: Path) -> None:
    write(dataset, "12a_vrfs.csv", VRFS_HEADER, [*GOOD_VRFS, "LAB,65000:1,"])
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("12a_vrfs.csv", 4, "rd")
    assert error.message == "duplicate route distinguisher, first used on line 2"


def test_route_distinguisher_length(dataset: Path) -> None:
    write(dataset, "12a_vrfs.csv", VRFS_HEADER, [*GOOD_VRFS, "LAB,65000:12345678901234567,"])
    assert "at most 21 characters" in only_error(dataset).message


def test_ipam_role_weight_is_a_number(dataset: Path) -> None:
    write(dataset, "12b_ipam_roles.csv", IPAM_ROLES_HEADER, [*GOOD_IPAM_ROLES, "IoT,iot,heavy,"])
    error = only_error(dataset)
    assert (error.column, error.message) == ("weight", "must be a whole number")


def write_vlans(dataset: Path, *extra: str) -> None:
    write(dataset, "13_vlans.csv", VLANS_HEADER, [*GOOD_VLANS, *extra])


@pytest.mark.parametrize(
    ("bad_row", "column", "message"),
    [
        ("WIFI,0,DC1-VLANS,,,active", "vid", "greater than or equal to 1"),
        ("WIFI,4095,DC1-VLANS,,,active", "vid", "less than or equal to 4094"),
        ("WIFI,ten,DC1-VLANS,,,active", "vid", "must be a whole number"),
        ("WIFI,120,DC1-VLANS,,,retired", "status", "'deprecated'"),
        ("W" * 65 + ",120,DC1-VLANS,,,active", "name", "at most 64 characters"),
    ],
)
def test_vlan_row_schema(dataset: Path, bad_row: str, column: str, message: str) -> None:
    write_vlans(dataset, bad_row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("13_vlans.csv", 5, column)
    assert message in error.message


def test_vlan_group_not_defined(dataset: Path) -> None:
    write_vlans(dataset, "WIFI,120,HQ-VLANS,,,active")
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "group",
        "VLAN group is not defined in 06_vlan_groups.csv",
    )


def test_vlan_role_not_defined(dataset: Path) -> None:
    write_vlans(dataset, "CAM,130,DC1-VLANS,Cameras,,active")
    error = only_error(dataset)
    assert (error.column, error.value, error.message) == (
        "role",
        "Cameras",
        "role is not defined in 12b_ipam_roles.csv",
    )


def test_duplicate_vid_in_one_group(dataset: Path) -> None:
    write_vlans(dataset, "USERS-2,100,DC1-VLANS,,,active")
    error = only_error(dataset)
    assert (error.line, error.column) == (5, "vid")
    assert error.message == "duplicate VID in this VLAN group, first used on line 2"


def test_duplicate_vlan_name_in_one_group(dataset: Path) -> None:
    write_vlans(dataset, "USERS-DC1,120,DC1-VLANS,,,active")
    assert only_error(dataset).message == (
        "duplicate VLAN name in this VLAN group, first used on line 2"
    )


# --- prefixes -------------------------------------------------------------------------------


def write_prefixes(dataset: Path, *extra: str) -> None:
    write(
        dataset,
        "15_prefixes_with_vlan.csv",
        SITE_PREFIXES_HEADER,
        [*GOOD_SITE_PREFIXES, *extra],
    )


@pytest.mark.parametrize(
    ("bad_prefix", "message"),
    [
        ("10.0.9.1/24", "has host bits set; the network is 10.0.9.0/24"),
        ("10.0.9.0", "needs a prefix length, such as 10.1.1.0/24"),
        ("10.0.300.0/24", "is not an IP network such as 10.1.1.0/24"),
    ],
)
def test_prefix_must_be_a_network(dataset: Path, bad_prefix: str, message: str) -> None:
    write_prefixes(dataset, f"{bad_prefix},CORP,active,FR-PAR-DC1,,")
    error = only_error(dataset)  # no follow-up errors for a prefix that cannot be read
    assert (error.line, error.column, error.value) == (6, "prefix", bad_prefix)
    assert error.message == message


def test_prefix_status_uses_netbox_prefix_choices(dataset: Path) -> None:
    write_prefixes(dataset, "10.0.9.0/24,CORP,planned,FR-PAR-DC1,,")
    error = only_error(dataset)
    assert error.column == "status"
    assert "'container'" in error.message


def test_prefix_vrf_not_defined_is_one_error(dataset: Path) -> None:
    write_prefixes(dataset, "10.0.9.0/24,LAB,active,FR-PAR-DC1,,")
    error = only_error(dataset)  # not also "not inside any container"
    assert (error.column, error.value, error.message) == (
        "vrf",
        "LAB",
        "VRF is not defined in 12a_vrfs.csv",
    )


def test_container_vrf_not_defined(dataset: Path) -> None:
    extra = "10.1.0.0/16,LAB,container,"
    write(dataset, "14_prefix_scoped.csv", CONTAINERS_HEADER, [*GOOD_CONTAINERS, extra])
    error = only_error(dataset)
    assert (error.file, error.column, error.value) == ("14_prefix_scoped.csv", "vrf", "LAB")


def test_duplicate_prefix_in_one_vrf(dataset: Path) -> None:
    write_prefixes(dataset, "10.0.1.0/24,CORP,active,FR-PAR-BO1,,")
    error = only_error(dataset)
    assert (error.line, error.column) == (6, "prefix")
    assert error.message == "duplicate prefix in this VRF, first used on line 2"


def test_same_prefix_in_another_vrf_is_allowed(dataset: Path) -> None:
    write_prefixes(dataset, "10.0.1.0/24,GUEST,active,FR-PAR-BO1,,")
    assert validate_dataset(dataset).issues == []


def test_prefixes_must_not_overlap(dataset: Path) -> None:
    write_prefixes(dataset, "10.0.1.128/25,CORP,active,FR-PAR-DC1,,")
    error = only_error(dataset)
    assert (error.line, error.value, error.message) == (
        6,
        "10.0.1.128/25",
        "overlaps 10.0.1.0/24 on line 2",
    )


def test_site_prefix_must_sit_inside_a_container(dataset: Path) -> None:
    write_prefixes(dataset, "192.168.1.0/24,CORP,active,FR-PAR-DC1,,")
    assert only_error(dataset).message == (
        "not inside any container prefix of VRF 'CORP' in 14_prefix_scoped.csv"
    )


def test_global_table_prefix_needs_a_global_container(dataset: Path) -> None:
    write_prefixes(dataset, "10.0.9.0/24,,active,FR-PAR-DC1,,")
    assert only_error(dataset).message == (
        "not inside any container prefix of the global table in 14_prefix_scoped.csv"
    )


def test_prefix_site_not_defined_is_one_error(dataset: Path) -> None:
    write_prefixes(dataset, "10.0.9.0/24,CORP,active,FR-NOPE,100,")
    error = only_error(dataset)  # the VLAN is not reported as well
    assert (error.column, error.value) == ("site", "FR-NOPE")


def test_prefix_vlan_must_be_in_the_sites_vlan_group(dataset: Path) -> None:
    write_prefixes(dataset, "10.0.9.0/24,CORP,active,FR-PAR-BO1,110,")  # 110 exists at DC1 only
    error = only_error(dataset)
    assert (error.column, error.value) == ("vlan", "110")
    assert error.message == (
        "VLAN 110 is not defined in 'BO1-VLANS', the VLAN group of site 'FR-PAR-BO1'"
    )


def test_prefix_vlan_at_a_site_without_vlan_group(dataset: Path) -> None:
    write(dataset, "06_vlan_groups.csv", VLAN_GROUPS_HEADER, GOOD_VLAN_GROUPS[:1])
    write(dataset, "13_vlans.csv", VLANS_HEADER, GOOD_VLANS[:2])
    error = only_error(dataset)
    assert (error.line, error.column) == (4, "vlan")
    assert error.message == "site 'FR-PAR-BO1' has no VLAN group in 06_vlan_groups.csv"


@pytest.mark.parametrize(
    "missing",
    ["06_vlan_groups.csv", "12a_vrfs.csv", "12b_ipam_roles.csv", "14_prefix_scoped.csv"],
)
def test_missing_ipam_definitions_do_not_cascade(dataset: Path, missing: str) -> None:
    (dataset / missing).unlink()
    error = only_error(dataset)
    assert (error.file, error.message) == (missing, "file not found")


# --- command line ---------------------------------------------------------------------------

runner = CliRunner()


def test_cli_exit_code_0_when_clean(dataset: Path) -> None:
    result = runner.invoke(app, ["validate", "--data-dir", str(dataset)])
    assert result.exit_code == 0, result.output
    assert "0 error(s)" in result.output


def test_cli_exit_code_1_on_errors(dataset: Path) -> None:
    (dataset / "05_sites.csv").unlink()
    result = runner.invoke(app, ["validate", "--data-dir", str(dataset)])
    assert result.exit_code == 1
    assert "1 error(s)" in result.output


def test_cli_exit_code_2_when_folder_missing(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", "--data-dir", str(tmp_path / "nope")])
    assert result.exit_code == 2


# --- the real dataset -----------------------------------------------------------------------


def test_real_dataset_is_clean(data_dir: Path) -> None:
    report = validate_dataset(data_dir)
    assert report.issues == [], "\n".join(str(i) for i in report.issues)
    assert set(report.rows_checked) == {
        "00_site_groups.csv",
        "00_tenants.csv",
        "01_regions.csv",
        "02_manufacturers.csv",
        "05_sites.csv",
        "07_locations.csv",
        "07a_rack_roles.csv",
        "07b_rack_types.csv",
        "08_racks.csv",
        "09_providers.csv",
        "09a_circuit_types.csv",
        "10_provider_accounts.csv",
        "11_provider_networks.csv",
        "12_circuits.csv",
        "06_vlan_groups.csv",
        "12a_vrfs.csv",
        "12b_ipam_roles.csv",
        "13_vlans.csv",
        "14_prefix_scoped.csv",
        "15_prefixes_with_vlan.csv",
    }

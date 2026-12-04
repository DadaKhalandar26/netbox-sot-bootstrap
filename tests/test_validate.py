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


def write(folder: Path, name: str, header: str, rows: list[str], bom: bool = False) -> None:
    text = "\n".join([header, *rows]) + "\n"
    (folder / name).write_text(text, encoding="utf-8-sig" if bom else "utf-8")


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    write(tmp_path, "01_regions.csv", REGIONS_HEADER, GOOD_REGIONS)
    write(tmp_path, "05_sites.csv", SITES_HEADER, GOOD_SITES)
    write(tmp_path, "07_locations.csv", LOCATIONS_HEADER, GOOD_LOCATIONS)
    write(tmp_path, "02_manufacturers.csv", MANUFACTURERS_HEADER, GOOD_MANUFACTURERS)
    write(tmp_path, "07a_rack_roles.csv", RACK_ROLES_HEADER, GOOD_RACK_ROLES)
    write(tmp_path, "07b_rack_types.csv", RACK_TYPES_HEADER, GOOD_RACK_TYPES)
    write(tmp_path, "08_racks.csv", RACKS_HEADER, GOOD_RACKS)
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
    write(dataset, "07_locations.csv", LOCATIONS_HEADER, [])
    write(dataset, "08_racks.csv", RACKS_HEADER, [])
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
    write(dataset, "07_locations.csv", LOCATIONS_HEADER, [])
    write(dataset, "08_racks.csv", RACKS_HEADER, [])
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
    }

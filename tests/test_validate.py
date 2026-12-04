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


def write(folder: Path, name: str, header: str, rows: list[str], bom: bool = False) -> None:
    text = "\n".join([header, *rows]) + "\n"
    (folder / name).write_text(text, encoding="utf-8-sig" if bom else "utf-8")


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    write(tmp_path, "01_regions.csv", REGIONS_HEADER, GOOD_REGIONS)
    write(tmp_path, "05_sites.csv", SITES_HEADER, GOOD_SITES)
    write(tmp_path, "07_locations.csv", LOCATIONS_HEADER, GOOD_LOCATIONS)
    return tmp_path


def only_error(data_dir: Path) -> Issue:
    report = validate_dataset(data_dir)
    assert len(report.errors) == 1, "\n".join(str(i) for i in report.errors)
    return report.errors[0]


# --- the happy path -------------------------------------------------------------------------


def test_good_dataset_is_clean(dataset: Path) -> None:
    report = validate_dataset(dataset)
    assert report.issues == []
    assert report.rows_checked == {"01_regions.csv": 3, "05_sites.csv": 2, "07_locations.csv": 3}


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
        "05_sites.csv",
        "07_locations.csv",
    }

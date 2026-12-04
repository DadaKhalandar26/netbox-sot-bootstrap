"""The loader against an in-memory NetBox: create, update, leave alone, and never duplicate."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fake_netbox import FakeNetBox
from netbox_sot_bootstrap import cli
from netbox_sot_bootstrap.engine import (
    BATCH_SIZE,
    CHANGELOG_MESSAGE,
    Action,
    FieldChange,
    LoadError,
    apply_changes,
    find_file,
    make_plan,
    read_rows,
)
from netbox_sot_bootstrap.netbox import NetBoxError, Settings, parse_version
from netbox_sot_bootstrap.specs import SPECS


def rows_in(data_dir: Path) -> dict[str, int]:
    counts = {}
    for spec in SPECS:
        path = find_file(data_dir, spec.file)
        assert path is not None
        counts[path.name] = len(read_rows(path, spec.model))
    return counts


@pytest.fixture
def loaded(data_dir: Path) -> FakeNetBox:
    """A NetBox that already holds files 00_ → 08_."""
    nb = FakeNetBox()
    apply_changes(nb, data_dir, SPECS)
    return nb


@pytest.fixture
def data_copy(data_dir: Path, tmp_path: Path) -> Path:
    copy = tmp_path / "data"
    shutil.copytree(data_dir, copy)
    return copy


# --- specs ---------------------------------------------------------------------------------------


def test_specs_follow_load_order(data_dir: Path) -> None:
    names = [path.name for spec in SPECS if (path := find_file(data_dir, spec.file))]
    assert len(names) == len(SPECS), "every spec has its file in data/"
    assert names == sorted(names), "specs must be listed in NN_ file order"


def test_specs_have_unique_kinds() -> None:
    kinds = [spec.kind for spec in SPECS]
    assert len(kinds) == len(set(kinds))


# --- plan ----------------------------------------------------------------------------------------


def test_plan_on_empty_netbox_creates_every_row_and_writes_nothing(data_dir: Path) -> None:
    nb = FakeNetBox()
    plan = make_plan(nb, data_dir, SPECS)

    assert {f.file: f.count(Action.CREATE) for f in plan.files} == rows_in(data_dir)
    assert plan.total(Action.UPDATE) == plan.total(Action.UNCHANGED) == 0
    assert nb.writes == 0
    # Each endpoint is listed once, however many rows point at it.
    listed = [endpoint for method, endpoint, _ in nb.calls if method == "fetch_all"]
    assert len(listed) == len(set(listed)) == len(SPECS)


def test_plan_shows_names_not_ids(data_dir: Path) -> None:
    plan = make_plan(FakeNetBox(), data_dir, SPECS)
    sites = next(f for f in plan.files if f.file == "05_sites.csv")
    chicago = next(c for c in sites.changes if c.key == ("US-CHI-DC1",))
    assert FieldChange("region", "", "Chicago (new)") in chicago.fields
    assert FieldChange("status", "", "active") in chicago.fields


def test_plan_marks_a_reference_to_an_object_still_to_create(data_dir: Path) -> None:
    nb = FakeNetBox()
    nb.add("dcim.sites", name="US-CHI-DC1", slug="us-chi-dc1", status="active")

    plan = make_plan(nb, data_dir, SPECS)
    sites = next(f for f in plan.files if f.file == "05_sites.csv")
    chicago = next(c for c in sites.changes if c.key == ("US-CHI-DC1",))
    assert chicago.action is Action.UPDATE
    assert FieldChange("region", "", "Chicago (new)") in chicago.fields
    assert sites.count(Action.CREATE) == len(sites.changes) - 1  # adopted, not duplicated


# --- apply ---------------------------------------------------------------------------------------


def test_apply_then_plan_again_changes_nothing(data_dir: Path) -> None:
    """The idempotency proof: a second run finds nothing to do and sends nothing."""
    nb = FakeNetBox()
    done = apply_changes(nb, data_dir, SPECS)
    assert done.total(Action.CREATE) == sum(rows_in(data_dir).values())

    writes = nb.writes
    again = make_plan(nb, data_dir, SPECS)
    assert not again.has_changes
    assert again.total(Action.UNCHANGED) == sum(rows_in(data_dir).values())

    apply_changes(nb, data_dir, SPECS)
    assert nb.writes == writes


def test_apply_resolves_names_to_ids(loaded: FakeNetBox) -> None:
    chicago = loaded.find("dcim.regions", name="Chicago")
    site = loaded.find("dcim.sites", name="US-CHI-DC1")
    assert site["region"] == chicago["id"]
    assert site["tenant"] == loaded.find("tenancy.tenants", name="IT Operations")["id"]

    group = loaded.find("ipam.vlan-groups", name="US-CHI-DC1-VLANS")
    assert (group["scope_type"], group["scope_id"]) == ("dcim.site", site["id"])

    rack = loaded.find("dcim.racks", name="RK-US-CHI-DC1-SRV-01")
    hall = loaded.find("dcim.locations", name="Data Hall 01", site=site["id"])
    assert (rack["site"], rack["location"]) == (site["id"], hall["id"])
    assert rack["rack_type"] == loaded.find("dcim.rack-types", model="NetShelter SX")["id"]


def test_parents_are_created_in_an_earlier_request_than_children(loaded: FakeNetBox) -> None:
    # The fake refuses a parent ID that does not exist yet, so loading at all proves the
    # order; the regions tree (continent → country → state → city) needs several requests.
    region_requests = [n for m, e, n in loaded.calls if (m, e) == ("create", "dcim.regions")]
    assert len(region_requests) >= 3
    city = loaded.find("dcim.regions", name="Chicago")
    assert city["parent"] is not None


def test_requests_are_batched(loaded: FakeNetBox, data_dir: Path) -> None:
    racks = rows_in(data_dir)["08_racks.csv"]
    sizes = [n for m, e, n in loaded.calls if (m, e) == ("create", "dcim.racks")]
    assert sum(sizes) == racks
    assert max(sizes) <= BATCH_SIZE
    assert len(sizes) == -(-racks // BATCH_SIZE)  # ceiling division


def test_drift_is_updated_and_only_the_changed_field_is_sent(
    loaded: FakeNetBox, data_dir: Path
) -> None:
    site = loaded.find("dcim.sites", name="US-CHI-DC1")
    original = site["description"]
    site["description"] = "edited by hand"

    plan = make_plan(loaded, data_dir, SPECS)
    changed = [(f.file, c) for f in plan.files for c in f.changes if c.action is Action.UPDATE]
    assert len(changed) == 1
    file, change = changed[0]
    assert (file, change.key) == ("05_sites.csv", ("US-CHI-DC1",))
    assert change.fields == (FieldChange("description", "edited by hand", original),)

    apply_changes(loaded, data_dir, SPECS)
    method, endpoint, payloads = loaded.sent[-1]
    assert (method, endpoint) == ("update", "dcim.sites")
    assert payloads == [
        {"id": site["id"], "description": original, "changelog_message": CHANGELOG_MESSAGE}
    ]
    assert not make_plan(loaded, data_dir, SPECS).has_changes


def test_a_wrong_reference_is_shown_by_name_and_corrected(
    loaded: FakeNetBox, data_dir: Path
) -> None:
    site = loaded.find("dcim.sites", name="US-CHI-DC1")
    site["region"] = loaded.find("dcim.regions", name="Los Angeles")["id"]

    plan = make_plan(loaded, data_dir, SPECS)
    change = next(c for f in plan.files for c in f.changes if c.action is Action.UPDATE)
    assert change.fields == (FieldChange("region", "Los Angeles", "Chicago"),)

    apply_changes(loaded, data_dir, SPECS)
    assert site["region"] == loaded.find("dcim.regions", name="Chicago")["id"]


def test_objects_netbox_already_has_are_adopted_not_duplicated(data_dir: Path) -> None:
    nb = FakeNetBox()
    nb.add("dcim.manufacturers", name="Cisco", slug="cisco")
    apply_changes(nb, data_dir, SPECS)

    assert len([m for m in nb.tables["dcim.manufacturers"].values() if m["name"] == "Cisco"]) == 1


def test_objects_only_in_netbox_are_left_alone(loaded: FakeNetBox, data_dir: Path) -> None:
    extra = loaded.add("tenancy.tenants", name="Lab", slug="lab")
    assert not make_plan(loaded, data_dir, SPECS).has_changes
    apply_changes(loaded, data_dir, SPECS)
    assert loaded.tables["tenancy.tenants"][extra["id"]] == extra


# --- errors --------------------------------------------------------------------------------------


def test_a_reference_found_nowhere_is_an_error_with_its_line(data_copy: Path) -> None:
    (data_copy / "00_tenants.csv").unlink()

    with pytest.raises(LoadError, match=r"05_sites\.csv:2: tenant 'IT Operations' is not in"):
        make_plan(FakeNetBox(), data_copy, SPECS)


def test_a_missing_optional_file_is_skipped_when_netbox_has_its_objects(data_copy: Path) -> None:
    (data_copy / "00_tenants.csv").unlink()
    nb = FakeNetBox()
    nb.add("tenancy.tenants", name="IT Operations", slug="it-operations")

    plan = make_plan(nb, data_copy, SPECS)
    assert plan.missing == ["*_tenants.csv"]


def test_two_netbox_objects_with_one_name_are_an_error(data_dir: Path) -> None:
    nb = FakeNetBox()
    nb.add("dcim.regions", name="Chicago", slug="chicago")
    nb.add("dcim.regions", name="Chicago", slug="chicago-2")

    with pytest.raises(LoadError, match="more than one region 'Chicago'"):
        make_plan(nb, data_dir, SPECS)


def test_a_refused_request_stops_the_run_after_the_files_before_it(data_dir: Path) -> None:
    nb = FakeNetBox()
    nb.fail_on = "dcim.sites"

    with pytest.raises(LoadError, match=r"05_sites\.csv: could not create in dcim\.sites"):
        apply_changes(nb, data_dir, SPECS)
    assert nb.tables["dcim.regions"]  # loaded before the failure
    assert not nb.tables["dcim.racks"]  # never reached

    nb.fail_on = None  # a re-run picks up where it stopped
    apply_changes(nb, data_dir, SPECS)
    assert not make_plan(nb, data_dir, SPECS).has_changes


# --- settings ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"), [("4.2", (4, 2)), ("4.2.3", (4, 2)), ("v4.10-beta1", (4, 10))]
)
def test_parse_version(text: str, expected: tuple[int, int]) -> None:
    assert parse_version(text) == expected


def test_settings_need_url_and_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("NETBOX_URL", raising=False)
    monkeypatch.delenv("NETBOX_TOKEN", raising=False)
    with pytest.raises(NetBoxError, match="NETBOX_URL and NETBOX_TOKEN not set"):
        Settings.from_env()


def test_settings_never_show_the_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NETBOX_URL", "https://netbox.lab/")
    monkeypatch.setenv("NETBOX_TOKEN", "not-a-real-token")
    monkeypatch.setenv("NETBOX_VERIFY_TLS", "false")
    settings = Settings.from_env()
    assert (settings.url, settings.verify_tls) == ("https://netbox.lab", False)
    assert "not-a-real-token" not in repr(settings)


# --- command line --------------------------------------------------------------------------------

runner = CliRunner()


@pytest.fixture(autouse=True)
def wide_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rich wraps at the terminal width; keep messages on one line so tests can find them."""
    monkeypatch.setenv("COLUMNS", "250")


@pytest.fixture
def fake_connect(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeNetBox:
    nb = FakeNetBox()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NETBOX_URL", "https://netbox.lab")
    monkeypatch.setenv("NETBOX_TOKEN", "not-a-real-token")
    monkeypatch.setattr(cli, "connect", lambda settings: nb)
    return nb


def test_cli_plan(fake_connect: FakeNetBox, data_dir: Path) -> None:
    result = runner.invoke(cli.app, ["plan", "-d", str(data_dir)])
    assert result.exit_code == 0, result.output
    assert f"Plan: {sum(rows_in(data_dir).values())} to create, 0 to update" in result.output
    assert "not loaded yet" in result.output
    assert fake_connect.writes == 0

    result = runner.invoke(cli.app, ["plan", "-d", str(data_dir), "--detailed-exitcode"])
    assert result.exit_code == 2


def test_cli_apply_asks_first(fake_connect: FakeNetBox, data_dir: Path) -> None:
    result = runner.invoke(cli.app, ["apply", "-d", str(data_dir)], input="n\n")
    assert result.exit_code == 1
    assert fake_connect.writes == 0

    result = runner.invoke(cli.app, ["apply", "-d", str(data_dir)], input="y\n")
    assert result.exit_code == 0, result.output
    assert "Applied:" in result.output

    result = runner.invoke(cli.app, ["apply", "-d", str(data_dir), "--yes"])
    assert result.exit_code == 0
    assert "No changes" in result.output
    result = runner.invoke(cli.app, ["plan", "-d", str(data_dir), "--detailed-exitcode"])
    assert result.exit_code == 0


def test_cli_refuses_bad_data_before_connecting(fake_connect: FakeNetBox, data_copy: Path) -> None:
    sites = data_copy / "05_sites.csv"
    sites.write_text(sites.read_text(encoding="utf-8").replace(",active,", ",open,", 1), "utf-8")

    result = runner.invoke(cli.app, ["apply", "-d", str(data_copy), "--yes"])
    assert result.exit_code == 1
    assert "Nothing was sent to NetBox" in result.output
    assert fake_connect.calls == []


def test_cli_without_settings_exits_2(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NETBOX_URL", raising=False)
    monkeypatch.delenv("NETBOX_TOKEN", raising=False)
    data = Path(__file__).resolve().parents[1] / "data"
    result = runner.invoke(cli.app, ["plan", "-d", str(data)])
    assert result.exit_code == 2
    assert "copy .env.example to .env" in result.output

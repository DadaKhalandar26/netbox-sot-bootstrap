"""The loader against an in-memory NetBox: create, update, leave alone, and never duplicate."""

from __future__ import annotations

import copy
import shutil
from pathlib import Path
from typing import Any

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
    source_name,
)
from netbox_sot_bootstrap.models import SitePrefixRow, WirelessLanRow
from netbox_sot_bootstrap.netbox import NetBoxError, Settings, parse_version
from netbox_sot_bootstrap.specs import SPECS


def rows_in(data_dir: Path) -> dict[str, int]:
    """Rows per spec, by the label the plan shows (``device_types (interfaces)``)."""
    counts = {}
    for spec in SPECS:
        path = find_file(data_dir, spec.file)
        assert path is not None
        rows = spec.read(path) if spec.read else read_rows(path, spec.model)
        name = source_name(data_dir, spec.file)
        counts[f"{name} ({spec.title})" if spec.title else name] = len(rows)
    return counts


# Rows of 21_portchannel.csv that add a physical port (which NetBox creates from the device
# type's templates along with the device) to a LAG: updates, not creates.
LAG_MEMBERS = 48
CLUSTER_HOSTS = "24_device_mapping.csv"
PRIMARY_IPS = "26_vm_ip_assignment.csv (primary IPv4)"


def updates_on_empty_netbox(data_dir: Path) -> dict[str, int]:
    """Rows that set fields on objects an earlier file (or NetBox itself) creates."""
    counts = rows_in(data_dir)
    return {
        "21_portchannel.csv": LAG_MEMBERS,
        CLUSTER_HOSTS: counts[CLUSTER_HOSTS],
        PRIMARY_IPS: counts[PRIMARY_IPS],
    }


def creates_on_empty_netbox(data_dir: Path) -> dict[str, int]:
    counts = rows_in(data_dir)
    for label, updates in updates_on_empty_netbox(data_dir).items():
        counts[label] -= updates
    return counts


@pytest.fixture(scope="module")
def _loaded_once(data_dir: Path) -> FakeNetBox:
    nb = FakeNetBox()
    apply_changes(nb, data_dir, SPECS)
    return nb


@pytest.fixture
def loaded(_loaded_once: FakeNetBox) -> FakeNetBox:
    """A NetBox that already holds everything the loader covers (a fresh copy per test)."""
    return copy.deepcopy(_loaded_once)


@pytest.fixture
def data_copy(data_dir: Path, tmp_path: Path) -> Path:
    copy = tmp_path / "data"
    shutil.copytree(data_dir, copy)
    return copy


# --- specs ---------------------------------------------------------------------------------------


def test_specs_follow_load_order(data_dir: Path) -> None:
    names = [path.name for spec in SPECS if (path := find_file(data_dir, spec.file))]
    assert len(names) == len(SPECS), "every spec has its file in data/"
    numbered = [name for name in names if name[:2].isdigit()]
    assert numbered == sorted(numbered), "specs must be listed in NN_ file order"
    # Device types (and their templates) load before the first device that uses them.
    assert names.index("device_types") < names.index("16_devices_with_rack.csv")


def test_specs_sharing_a_kind_share_its_endpoint_and_keys() -> None:
    by_kind: dict[str, set[tuple[str, object]]] = {}
    for spec in SPECS:
        by_kind.setdefault(spec.kind, set()).add((spec.endpoint, spec.record_key))
    assert all(len(sources) == 1 for sources in by_kind.values())
    assert [s.file for s in SPECS if s.kind == "device"] == [
        "16_devices_with_rack.csv",
        "17_devices_with_rack_position.csv",
        "20_pdus.csv",
        CLUSTER_HOSTS,  # sets each host's cluster
    ]


# --- plan ----------------------------------------------------------------------------------------


def test_plan_on_empty_netbox_creates_every_row_and_writes_nothing(data_dir: Path) -> None:
    nb = FakeNetBox()
    plan = make_plan(nb, data_dir, SPECS)

    assert {f.label: f.count(Action.CREATE) for f in plan.files} == creates_on_empty_netbox(
        data_dir
    )
    assert plan.total(Action.UPDATE) == sum(updates_on_empty_netbox(data_dir).values())
    assert plan.total(Action.UNCHANGED) == 0
    assert nb.writes == 0
    # Each kind is listed once, however many rows and files point at it.
    listed = [endpoint for method, endpoint, _ in nb.calls if method == "fetch_all"]
    assert sorted(listed) == sorted({spec.kind: spec.endpoint for spec in SPECS}.values())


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
    assert done.total(Action.CREATE) == sum(creates_on_empty_netbox(data_dir).values())
    assert done.total(Action.UPDATE) == sum(updates_on_empty_netbox(data_dir).values())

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


# --- circuits and IPAM ---------------------------------------------------------------------------


def test_a_circuit_uses_the_account_of_its_own_provider(loaded: FakeNetBox) -> None:
    lumen = loaded.find("circuits.providers", name="Lumen")
    account = loaded.find("circuits.provider-accounts", name="LUMEN-AWS-CC", provider=lumen["id"])
    circuit = loaded.find("circuits.circuits", cid="CIR-10002-CHI-MPLS")
    assert (circuit["provider"], circuit["provider_account"]) == (lumen["id"], account["id"])
    assert circuit["type"] == loaded.find("circuits.circuit-types", name="MPLS")["id"]
    assert circuit["commit_rate"] == 2_000_000


def test_vlans_are_known_by_group_and_vid(loaded: FakeNetBox, data_dir: Path) -> None:
    group = loaded.find("ipam.vlan-groups", name="US-CHI-DC1-VLANS")
    vlan = loaded.find("ipam.vlans", vid=10, group=group["id"])
    assert vlan["name"] == "DEVICE-MGMT-US-CHI-DC1"
    assert vlan["role"] == loaded.find("ipam.roles", name="Infrastructure")["id"]
    # VID 10 exists once per site group; each is its own VLAN.
    tens = [v for v in loaded.tables["ipam.vlans"].values() if v["vid"] == 10]
    assert len(tens) == len({v["group"] for v in tens}) > 1


def test_a_site_prefix_finds_its_vlan_in_its_sites_group(loaded: FakeNetBox) -> None:
    site = loaded.find("dcim.sites", name="US-CHI-DC1")
    corp = loaded.find("ipam.vrfs", name="CORP-VRF")
    prefix = loaded.find("ipam.prefixes", prefix="10.1.1.0/24", vrf=corp["id"])
    group = loaded.find("ipam.vlan-groups", name="US-CHI-DC1-VLANS")
    vlan = loaded.find("ipam.vlans", vid=10, group=group["id"])
    assert (prefix["scope_type"], prefix["scope_id"]) == ("dcim.site", site["id"])
    assert prefix["vlan"] == vlan["id"]

    container = loaded.find("ipam.prefixes", prefix="10.1.0.0/16", vrf=corp["id"])
    # 14_ has no site column, so the loader leaves a container's scope to NetBox.
    assert (container["status"], container.get("scope_type")) == ("container", None)


def test_the_same_network_in_another_vrf_is_another_prefix(data_dir: Path) -> None:
    nb = FakeNetBox()
    global_copy = nb.add("ipam.prefixes", prefix="10.1.1.0/24", vrf=None, status="active")

    plan = make_plan(nb, data_dir, SPECS)
    site_prefixes = next(f for f in plan.files if f.file == "15_prefixes_with_vlan.csv")
    assert site_prefixes.count(Action.CREATE) == len(site_prefixes.changes)
    apply_changes(nb, data_dir, SPECS)
    assert nb.tables["ipam.prefixes"][global_copy["id"]] == global_copy


def test_a_moved_vlan_is_shown_and_corrected(loaded: FakeNetBox, data_dir: Path) -> None:
    corp = loaded.find("ipam.vrfs", name="CORP-VRF")
    prefix = loaded.find("ipam.prefixes", prefix="10.1.1.0/24", vrf=corp["id"])
    right = prefix["vlan"]
    prefix["vlan"] = next(v for v in loaded.tables["ipam.vlans"] if v != right)

    plan = make_plan(loaded, data_dir, SPECS)
    change = next(c for f in plan.files for c in f.changes if c.action is Action.UPDATE)
    assert [f.name for f in change.fields] == ["vlan"]
    assert change.fields[0].new == "US-CHI-DC1-VLANS / 10"

    apply_changes(loaded, data_dir, SPECS)
    assert prefix["vlan"] == right


def test_a_site_without_vlan_group_is_a_load_error(tmp_path: Path) -> None:
    (tmp_path / "06_vlan_groups.csv").write_text("name,slug,site,description\n", "utf-8")
    spec = next(s for s in SPECS if s.kind == "site-prefix").bound(tmp_path)
    row = SitePrefixRow(prefix="10.9.9.0/24", status="active", site="NOWHERE", vlan=10)

    with pytest.raises(LoadError, match="site 'NOWHERE' has no VLAN group"):
        spec.desired(row)


# --- device types, devices and power -------------------------------------------------------------


def _device_type(nb: FakeNetBox, model: str) -> dict[str, Any]:
    return nb.find("dcim.device-types", model=model)


def test_device_types_come_from_the_yaml_files(loaded: FakeNetBox) -> None:
    pdu = _device_type(loaded, "AP8865")
    assert pdu["manufacturer"] == loaded.find("dcim.manufacturers", name="APC")["id"]
    assert (pdu["u_height"], pdu["is_full_depth"], pdu["part_number"]) == (0, False, "AP8865")
    assert len(loaded.tables["dcim.device-types"]) == 14


def test_every_component_template_is_loaded(loaded: FakeNetBox) -> None:
    pdu = _device_type(loaded, "AP8865")
    port = loaded.find("dcim.power-port-templates", device_type=pdu["id"], name="Power Port 1")
    outlet = loaded.find("dcim.power-outlet-templates", device_type=pdu["id"], name="Bank1-C13-1")
    assert (outlet["power_port"], outlet["feed_leg"]) == (port["id"], "A")
    assert loaded.find("dcim.console-port-templates", device_type=pdu["id"], name="Serial")

    c9300 = loaded.find("dcim.device-types", slug="cisco-c9300-48p")
    poe = loaded.find(
        "dcim.interface-templates", device_type=c9300["id"], name="GigabitEthernet1/0/1"
    )
    assert (poe["type"], poe["poe_mode"]) == ("1000base-t", "pse")
    assert "mgmt_only" not in poe  # the file leaves it out, so NetBox's default stands

    bays = [b for b in loaded.tables["dcim.module-bay-templates"].values() if "position" in b]
    assert bays and all(isinstance(b["position"], str) for b in bays)


def test_templates_are_loaded_before_the_first_device(loaded: FakeNetBox) -> None:
    # NetBox copies templates onto a device only when the device is created.
    creates = [e for m, e, _ in loaded.calls if m == "create"]
    last_template = max(i for i, e in enumerate(creates) if e.endswith("-templates"))
    assert last_template < creates.index("dcim.devices")


def test_devices_land_in_their_rack_position(loaded: FakeNetBox) -> None:
    site = loaded.find("dcim.sites", name="US-CHI-DC1")
    rack = loaded.find("dcim.racks", name="RK-US-CHI-DC1-CORE-01", site=site["id"])

    spine = loaded.find("dcim.devices", name="US-CHI-DC1-SPINE-01")
    assert (spine["rack"], spine["position"], spine["face"]) == (rack["id"], 1, "front")
    assert spine["platform"] == loaded.find("dcim.platforms", name="Cisco NX-OS")["id"]
    assert spine["role"] == loaded.find("dcim.device-roles", name="Spine Switch")["id"]

    host = loaded.find("dcim.devices", name="US-CHI-DC1-ESX-01")
    assert host["device_type"] == _device_type(loaded, "ProLiant DL380 Gen10")["id"]
    assert "platform" not in host  # 17_ has no platform column, so it is not managed

    pdu = loaded.find("dcim.devices", name="US-CHI-DC1-PDU-1A")
    assert (pdu["rack"], pdu["face"]) == (rack["id"], "rear")
    assert "position" not in pdu  # a 0U PDU has a face but no unit


def test_a_power_feed_is_known_by_site_panel_and_name(loaded: FakeNetBox) -> None:
    site = loaded.find("dcim.sites", name="US-CHI-DC1")
    panel = loaded.find("dcim.power-panels", name="US-CHI-DC1-PWR-PANEL-A", site=site["id"])
    feed = loaded.find("dcim.power-feeds", name="US-CHI-DC1-FEED-A-CORE-01")
    rack = loaded.find("dcim.racks", name="RK-US-CHI-DC1-CORE-01", site=site["id"])
    assert (feed["power_panel"], feed["rack"]) == (panel["id"], rack["id"])
    assert (feed["supply"], feed["phase"], feed["voltage"], feed["amperage"]) == (
        "ac",
        "three-phase",
        208,
        30,
    )


def test_a_feed_on_a_same_named_panel_elsewhere_is_not_adopted(data_dir: Path) -> None:
    nb = FakeNetBox()
    other = nb.add("dcim.sites", name="ELSEWHERE", slug="elsewhere", status="active")
    panel = nb.add("dcim.power-panels", name="US-CHI-DC1-PWR-PANEL-A", site=other["id"])
    stranger = nb.add("dcim.power-feeds", name="US-CHI-DC1-FEED-A-CORE-01", power_panel=panel["id"])

    plan = make_plan(nb, data_dir, SPECS)
    feeds = next(f for f in plan.files if f.file == "19_power_feeds.csv")
    assert feeds.count(Action.CREATE) == len(feeds.changes)
    apply_changes(nb, data_dir, SPECS)
    assert nb.tables["dcim.power-feeds"][stranger["id"]] == stranger


def test_a_moved_device_is_put_back(loaded: FakeNetBox, data_dir: Path) -> None:
    spine = loaded.find("dcim.devices", name="US-CHI-DC1-SPINE-01")
    spine["position"] = 30

    plan = make_plan(loaded, data_dir, SPECS)
    change = next(c for f in plan.files for c in f.changes if c.action is Action.UPDATE)
    assert change.fields == (FieldChange("position", "30", "1"),)
    apply_changes(loaded, data_dir, SPECS)
    assert spine["position"] == 1


def test_module_type_templates_are_left_alone(loaded: FakeNetBox, data_dir: Path) -> None:
    extra = loaded.add(
        "dcim.interface-templates", name="Gi0/0", type="1000base-t", module_type={"id": 7}
    )
    assert not make_plan(loaded, data_dir, SPECS).has_changes
    assert loaded.tables["dcim.interface-templates"][extra["id"]] == extra


# --- port channels and cables --------------------------------------------------------------------

LEAF = "US-CHI-DC1-LEAF-01"
CABLES_FILE = "22_cables.csv"


def _interface(nb: FakeNetBox, device: str, name: str) -> dict[str, Any]:
    return nb.find("dcim.interfaces", device=nb.find("dcim.devices", name=device)["id"], name=name)


def test_plan_knows_a_new_device_brings_its_template_interfaces(data_dir: Path) -> None:
    plan = make_plan(FakeNetBox(), data_dir, SPECS)
    lags = next(f for f in plan.files if f.file == "21_portchannel.csv")
    member = next(c for c in lags.changes if c.key == (LEAF, "Ethernet1/11"))

    assert member.action is Action.UPDATE  # NetBox creates the port with the device
    assert [f.name for f in member.fields] == ["lag", "description"]
    assert member.fields[0].new == f"{LEAF} / Port-channel1 (new)"
    assert lags.count(Action.CREATE) == len(lags.changes) - LAG_MEMBERS


def test_lags_are_created_and_members_join_them(loaded: FakeNetBox) -> None:
    lag = _interface(loaded, LEAF, "Port-channel1")
    member = _interface(loaded, LEAF, "Ethernet1/11")
    assert (lag["type"], lag.get("lag")) == ("lag", None)
    assert (member["type"], member["lag"]) == ("25gbase-x-sfp28", lag["id"])
    assert member["description"] == f"Member of Port-channel1 on {LEAF}"
    # The member was updated in place, not created a second time.
    same_name = [
        i for i in loaded.tables["dcim.interfaces"].values() if i["name"] == "Ethernet1/11"
    ]
    assert len([i for i in same_name if i["device"] == member["device"]]) == 1


def test_cables_connect_the_right_ends(loaded: FakeNetBox) -> None:
    leaf_port = _interface(loaded, LEAF, "Ethernet1/11")
    host_port = _interface(loaded, "US-CHI-DC1-ESX-01", "SFP28 1")
    cable = next(
        c
        for c in loaded.tables["dcim.cables"].values()
        if c["a_terminations"][0]["object_id"] == leaf_port["id"]
    )
    assert cable["b_terminations"] == [
        {"object_type": "dcim.interface", "object_id": host_port["id"]}
    ]
    assert (cable["type"], cable["color"], cable["length"], cable["length_unit"]) == (
        "smf-os2",
        "4caf50",
        10.0,
        "m",
    )
    assert len(loaded.tables["dcim.cables"]) == 48


def test_a_cable_entered_the_other_way_round_is_adopted(data_dir: Path) -> None:
    nb = FakeNetBox()
    apply_changes(nb, data_dir, SPECS)
    cable = next(iter(nb.tables["dcim.cables"].values()))
    cable["a_terminations"], cable["b_terminations"] = (
        cable["b_terminations"],
        cable["a_terminations"],
    )
    assert not make_plan(nb, data_dir, SPECS).has_changes


def test_only_a_cables_properties_are_updated(loaded: FakeNetBox, data_dir: Path) -> None:
    cable = next(iter(loaded.tables["dcim.cables"].values()))
    ends = (cable["a_terminations"], cable["b_terminations"])
    cable["color"] = "000000"

    plan = make_plan(loaded, data_dir, SPECS)
    change = next(c for f in plan.files for c in f.changes if c.action is Action.UPDATE)
    assert [f.name for f in change.fields] == ["color"]

    apply_changes(loaded, data_dir, SPECS)
    method, endpoint, payloads = loaded.sent[-1]
    assert (method, endpoint) == ("update", "dcim.cables")
    assert set(payloads[0]) == {"id", "color", "changelog_message"}  # ends are never re-sent
    assert (cable["a_terminations"], cable["b_terminations"]) == ends


def test_an_end_already_cabled_elsewhere_is_reported(data_dir: Path) -> None:
    nb = FakeNetBox()
    apply_changes(nb, data_dir, SPECS[: [s.file for s in SPECS].index(CABLES_FILE)])
    leaf_port = _interface(nb, LEAF, "Ethernet1/11")
    spare = _interface(nb, LEAF, "Ethernet1/40")
    nb.add(
        "dcim.cables",
        status="connected",
        a_terminations=[{"object_type": "dcim.interface", "object_id": leaf_port["id"]}],
        b_terminations=[{"object_type": "dcim.interface", "object_id": spare["id"]}],
    )

    with pytest.raises(LoadError, match=r"22_cables\.csv: .*already has a cable"):
        apply_changes(nb, data_dir, SPECS)


# --- virtualization ------------------------------------------------------------------------------

CLUSTER = "US-CHI-DC1-ESX-CLUSTER"
VM = "US-CHI-DC1-AD-01"
VM_ADDRESSES = "26_vm_ip_assignment.csv"


def _vm_interface(nb: FakeNetBox, vm: str, name: str) -> dict[str, Any]:
    machine = nb.find("virtualization.virtual-machines", name=vm)
    return nb.find("virtualization.interfaces", virtual_machine=machine["id"], name=name)


def _add_line(path: Path, line: str) -> None:
    path.write_text(path.read_text(encoding="utf-8").rstrip("\n") + f"\n{line}\n", "utf-8")


def test_clusters_hold_their_hosts_and_vms(loaded: FakeNetBox) -> None:
    site = loaded.find("dcim.sites", name="US-CHI-DC1")
    cluster = loaded.find("virtualization.clusters", name=CLUSTER)
    vsphere = loaded.find("virtualization.cluster-types", name="vSphere Cluster")
    assert (cluster["type"], cluster["status"]) == (vsphere["id"], "active")
    assert (cluster["scope_type"], cluster["scope_id"]) == ("dcim.site", site["id"])

    host = loaded.find("dcim.devices", name="US-CHI-DC1-ESX-01")
    assert host["cluster"] == cluster["id"]

    vm = loaded.find("virtualization.virtual-machines", name=VM)
    assert (vm["site"], vm["cluster"]) == (site["id"], cluster["id"])
    assert vm["platform"] == loaded.find("dcim.platforms", name="Windows Server 2025")["id"]
    assert (vm["vcpus"], vm["memory"], vm["disk"]) == (8.0, 16384, 1_000_000)


def test_each_vm_gets_its_interface_address_and_primary_ipv4(loaded: FakeNetBox) -> None:
    eth0 = _vm_interface(loaded, VM, "eth0")
    corp = loaded.find("ipam.vrfs", name="CORP-VRF")
    address = loaded.find("ipam.ip-addresses", address="10.1.51.11/24", vrf=corp["id"])
    assert (address["assigned_object_type"], address["assigned_object_id"]) == (
        "virtualization.vminterface",
        eth0["id"],
    )
    # The fake, like NetBox, refuses a primary IP that is not on the VM's own interface.
    vm = loaded.find("virtualization.virtual-machines", name=VM)
    assert vm["primary_ip4"] == address["id"]
    assert all(
        v.get("primary_ip4") for v in loaded.tables["virtualization.virtual-machines"].values()
    )


def test_plan_on_empty_netbox_sets_clusters_and_primary_ips_as_updates(data_dir: Path) -> None:
    plan = make_plan(FakeNetBox(), data_dir, SPECS)
    hosts = next(f for f in plan.files if f.label == CLUSTER_HOSTS)
    host = next(c for c in hosts.changes if c.key == ("US-CHI-DC1-ESX-01",))
    assert host.action is Action.UPDATE  # 17_ creates the device; 24_ puts it in its cluster
    assert host.fields == (FieldChange("cluster", "", f"{CLUSTER} (new)"),)

    primaries = next(f for f in plan.files if f.label == PRIMARY_IPS)
    primary = next(c for c in primaries.changes if c.key == (VM,))
    assert primary.fields == (FieldChange("primary_ip4", "", "CORP-VRF / 10.1.51.11 (new)"),)


def test_an_address_with_another_mask_is_corrected_not_duplicated(
    loaded: FakeNetBox, data_dir: Path
) -> None:
    corp = loaded.find("ipam.vrfs", name="CORP-VRF")
    address = loaded.find("ipam.ip-addresses", address="10.1.51.11/24", vrf=corp["id"])
    address["address"] = "10.1.51.11/32"

    plan = make_plan(loaded, data_dir, SPECS)
    change = next(c for f in plan.files for c in f.changes if c.action is Action.UPDATE)
    assert change.fields == (FieldChange("address", "10.1.51.11/32", "10.1.51.11/24"),)
    apply_changes(loaded, data_dir, SPECS)
    assert address["address"] == "10.1.51.11/24"
    assert len(loaded.tables["ipam.ip-addresses"]) == 60


def test_a_vm_with_two_ipv4_addresses_gets_no_primary(data_copy: Path) -> None:
    _add_line(data_copy / VM_ADDRESSES, f"{VM},eth1,10.1.51.99/24,CORP-VRF,active,,Backup")
    nb = FakeNetBox()
    apply_changes(nb, data_copy, SPECS)

    assert _vm_interface(nb, VM, "eth1")  # a second interface, created once
    # Which of several addresses is primary is for people to pick, so none is set.
    assert not nb.find("virtualization.virtual-machines", name=VM).get("primary_ip4")
    other = nb.find("virtualization.virtual-machines", name="US-CHI-DC1-AD-02")
    assert other["primary_ip4"]


def test_a_host_that_no_file_creates_is_an_error(data_copy: Path) -> None:
    _add_line(data_copy / CLUSTER_HOSTS, f"US-CHI-DC1-ESX-99,{CLUSTER}")
    with pytest.raises(
        LoadError, match=r"24_device_mapping\.csv:\d+: device 'US-CHI-DC1-ESX-99' is not in"
    ):
        make_plan(FakeNetBox(), data_copy, SPECS)


# --- wireless, config contexts and contacts ------------------------------------------------------

CHICAGO = "US-CHI-DC1"


def test_a_wireless_lan_finds_its_vlan_by_name(loaded: FakeNetBox) -> None:
    wlan = loaded.find("wireless.wireless-lans", ssid="US-LAX-BO1-CORP-WIFI")
    vlan = loaded.find("ipam.vlans", name="USR-WIFI-US-LAX-BO1")
    group = loaded.find("wireless.wireless-lan-groups", name="AMER-Corporate-WLAN")
    assert (wlan["vlan"], wlan["group"]) == (vlan["id"], group["id"])
    assert (wlan["auth_type"], wlan["auth_cipher"], wlan["status"]) == (
        "wpa-enterprise",
        "aes",
        "active",
    )
    assert len(loaded.tables["wireless.wireless-lans"]) == 159


def test_a_wireless_lan_with_an_unknown_vlan_is_a_load_error(tmp_path: Path) -> None:
    (tmp_path / "13_vlans.csv").write_text("name,vid,group,role,status,description\n", "utf-8")
    spec = next(s for s in SPECS if s.kind == "wireless-lan").bound(tmp_path)
    row = WirelessLanRow(ssid="LAB", status="active", vlan="NOWHERE")

    with pytest.raises(LoadError, match=r"VLAN 'NOWHERE' is not in 13_vlans\.csv"):
        spec.desired(row)


def test_config_contexts_apply_to_their_regions(loaded: FakeNetBox) -> None:
    amer = loaded.find("extras.config-contexts", name="AMER")
    regions = [
        loaded.find("dcim.regions", name=n)["id"] for n in ("North America", "South America")
    ]
    assert (amer["weight"], amer["is_active"], amer["regions"]) == (1000, True, regions)
    assert amer["data"]["ntp"] == ["0.us.pool.ntp.org", "1.us.pool.ntp.org"]
    assert len(loaded.tables["extras.config-contexts"]) == 4


def test_config_context_data_is_managed_whole(loaded: FakeNetBox, data_dir: Path) -> None:
    amer = loaded.find("extras.config-contexts", name="AMER")
    original = copy.deepcopy(amer["data"])
    amer["data"]["dns"] = ["9.9.9.9"]
    amer["data"]["added_by_hand"] = True

    plan = make_plan(loaded, data_dir, SPECS)
    change = next(c for f in plan.files for c in f.changes if c.action is Action.UPDATE)
    assert [f.name for f in change.fields] == ["data"]
    assert '"added_by_hand":true' in change.fields[0].old

    apply_changes(loaded, data_dir, SPECS)
    assert amer["data"] == original


def test_regions_in_another_order_are_unchanged(loaded: FakeNetBox, data_dir: Path) -> None:
    amer = loaded.find("extras.config-contexts", name="AMER")
    amer["regions"].reverse()
    assert not make_plan(loaded, data_dir, SPECS).has_changes


def test_contacts_are_assigned_to_their_sites(loaded: FakeNetBox) -> None:
    site = loaded.find("dcim.sites", name=CHICAGO)
    contact = loaded.find("tenancy.contacts", name="Ariadne Moore")
    role = loaded.find("tenancy.contact-roles", name="Technical Lead")
    assignment = loaded.find(
        "tenancy.contact-assignments", object_id=site["id"], contact=contact["id"]
    )
    assert (assignment["object_type"], assignment["role"], assignment["priority"]) == (
        "dcim.site",
        role["id"],
        "primary",
    )
    assert contact["email"] == "ariadne.moore@corp.example"
    assert len(loaded.tables["tenancy.contact-assignments"]) == 124


def test_a_contact_on_another_kind_of_object_is_left_alone(
    loaded: FakeNetBox, data_dir: Path
) -> None:
    # The same contact and role as a site row, on a device: another assignment.
    extra = loaded.add(
        "tenancy.contact-assignments",
        object_type="dcim.device",
        object_id=loaded.find("dcim.devices", name="US-CHI-DC1-SPINE-01")["id"],
        contact=loaded.find("tenancy.contacts", name="Ariadne Moore")["id"],
        role=loaded.find("tenancy.contact-roles", name="Technical Lead")["id"],
    )
    assert not make_plan(loaded, data_dir, SPECS).has_changes
    assert loaded.tables["tenancy.contact-assignments"][extra["id"]] == extra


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
    creates = sum(creates_on_empty_netbox(data_dir).values())
    updates = sum(updates_on_empty_netbox(data_dir).values())
    assert f"Plan: {creates} to create, {updates} to update" in result.output
    assert "not loaded yet" not in result.output  # the loader covers every data file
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

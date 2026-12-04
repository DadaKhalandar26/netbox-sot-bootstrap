"""Validator tests. Each test builds a tiny dataset in a temp folder and breaks one thing."""

from __future__ import annotations

import json
import shutil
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
GOOD_MANUFACTURERS = ["APC,apc,", "Panduit,panduit,", "Cisco,cisco,", "HPE,hpe,"]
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

DEVICE_ROLES_HEADER = "name,slug,color,description"
PLATFORMS_HEADER = "name,slug,manufacturer,description"
DEVICES_HEADER = (
    "name,role,description,device_type,manufacturer,site,location,rack,status,platform,tenant,"
    "position,face"
)
HOSTS_HEADER = (
    "name,role,description,device_type,manufacturer,site,location,rack,status,tenant,position,face"
)
GOOD_DEVICE_ROLES = [
    "Leaf Switch,leaf-switch,009688,",
    "Server,server,2196f3,",
    "AP,ap,8bc34a,",
    "PDU,pdu,37474f,",
]
GOOD_PLATFORMS = ["NX-OS,nx-os,Cisco,", "Linux,linux,,"]  # a platform's manufacturer is optional
# Device type files: {path under device_types/: YAML text}.
GOOD_DEVICE_TYPES = {
    "Cisco/leaf.yaml": (
        "manufacturer: Cisco\nmodel: Nexus 93180YC-FX\nslug: cisco-n9k-c93180yc-fx\n"
        "u_height: 1\nis_full_depth: false\npart_number: N9K-C93180YC-FX\n"
        "interfaces:\n  - {name: Ethernet1/1, type: 25gbase-x-sfp28}\n"
        "  - {name: Ethernet1/2, type: 25gbase-x-sfp28}\n"
        "  - {name: Ethernet1/3, type: 25gbase-x-sfp28}\n"
        "console-ports:\n  - {name: console, type: rj-45}\n"  # library keys we do not model
    ),
    "Cisco/spine.yaml": (
        "manufacturer: Cisco\nmodel: Nexus 9508\nslug: cisco-n9k-c9508\nu_height: 13\n"
        "is_full_depth: true\n"
    ),
    "Cisco/ap.yaml": (
        "manufacturer: Cisco\nmodel: Catalyst 9130AXI-E\nslug: c9130\nu_height: 0\n"
        "interfaces:\n  - {name: radio0, type: ieee802.11ax}\n"  # a dot in the type: allowed
    ),
    "HPE/dl380.yaml": (
        "manufacturer: HPE\nmodel: ProLiant DL380 Gen10\nslug: hpe-dl380-gen10\nu_height: 2\n"
        "interfaces:\n"
        "  - {name: Gig-E 1, type: 1000base-t}\n  - {name: Gig-E 2, type: 1000base-t}\n"
        "  - {name: SFP28 1, type: 25gbase-x-sfp28}\n  - {name: SFP28 2, type: 25gbase-x-sfp28}\n"
    ),  # is_full_depth defaults to true, as in NetBox
    "APC/pdu.yaml": (
        "manufacturer: APC\nmodel: AP8865\nslug: apc-ap8865\nu_height: 0\nis_full_depth: false\n"
    ),
}
GOOD_DEVICES = [
    "LEAF-01,Leaf Switch,,Nexus 93180YC-FX,Cisco,FR-PAR-DC1,Room A,RK-01,active,NX-OS,,40,front",
    # Half depth: another device may use the same unit on the other face.
    "LEAF-02,Leaf Switch,,Nexus 93180YC-FX,Cisco,FR-PAR-DC1,Room A,RK-01,active,NX-OS,,40,rear",
    # 13U and full depth: U1 to U13 of RK-02, both faces.
    "SPINE-01,Leaf Switch,,Nexus 9508,Cisco,FR-PAR-DC1,Floor 01,RK-02,active,NX-OS,,1,front",
    # Not racked: rack, position and face all blank.
    "AP-01,AP,,Catalyst 9130AXI-E,Cisco,FR-PAR-BO1,Floor 01,,active,,,,",
]
GOOD_HOSTS = ["ESX-01,Server,,ProLiant DL380 Gen10,HPE,FR-PAR-DC1,Room A,RK-01,active,,1,front"]

POWER_PANELS_HEADER = "name,site,location,description"
POWER_FEEDS_HEADER = (
    "name,site,location,power_panel,status,type,supply,phase,voltage,amperage,max_utilization,"
    "rack,description"
)
PDUS_HEADER = "name,role,description,device_type,manufacturer,site,location,rack,status,tenant,face"
GOOD_POWER_PANELS = [
    "PANEL-A,FR-PAR-DC1,Room A,",
    "PANEL-B,FR-PAR-DC1,Room A,",
    "PANEL-A,FR-PAR-BO1,,",  # same name, other site: allowed; location optional
]
GOOD_POWER_FEEDS = [
    "FEED-A,FR-PAR-DC1,Room A,PANEL-A,active,primary,ac,three-phase,208,30,80,RK-01,",
    "FEED-B,FR-PAR-DC1,Room A,PANEL-B,active,redundant,ac,three-phase,208,30,80,RK-01,",
    # Same name on another panel: allowed. DC with a negative voltage, no rack: allowed.
    "FEED-A,FR-PAR-DC1,Room A,PANEL-B,planned,primary,dc,single-phase,-48,20,80,,",
]
GOOD_PDUS = [
    # 0U on the rear rails: a face, no position; two PDUs may share a face.
    "PDU-1A,PDU,,AP8865,APC,FR-PAR-DC1,Room A,RK-01,active,,rear",
    "PDU-1B,PDU,,AP8865,APC,FR-PAR-DC1,Room A,RK-01,active,,rear",
]

PORT_CHANNELS_HEADER = "device,name,type,lag_name,description"
CABLES_HEADER = (
    "side_a_device,side_a_type,side_a_name,side_b_device,side_b_type,side_b_name,type,status,"
    "color,length,length_unit,description"
)
GOOD_PORT_CHANNELS = [
    "LEAF-01,Port-channel1,lag,,",
    "LEAF-01,Ethernet1/1,25gbase-x-sfp28,Port-channel1,",
    "LEAF-01,Ethernet1/2,25gbase-x-sfp28,Port-channel1,",
    "LEAF-02,Port-channel1,lag,,",  # same name, other device: allowed
]
GOOD_CABLES = [
    "LEAF-01,dcim.interface,Ethernet1/1,ESX-01,dcim.interface,SFP28 1,"
    "smf-os2,connected,4caf50,10,m,",
    "LEAF-01,dcim.interface,Ethernet1/2,ESX-01,dcim.interface,SFP28 2,mmf-om4,planned,,2.5,m,",
    # Copper to an SFP28 port is allowed (a copper SFP module); type and length are optional.
    "LEAF-02,dcim.interface,Ethernet1/1,ESX-01,dcim.interface,Gig-E 1,,connected,,,,",
]

CLUSTER_TYPES_HEADER = "name,slug,description"
CLUSTERS_HEADER = "name,type,site,status,description"
CLUSTER_HOSTS_HEADER = "device_name,cluster_name"
VMS_HEADER = "name,site,cluster,platform,vcpus,memory,disk,description,tenant"
VM_ADDRESSES_HEADER = "vm_name,interface,address,vrf,status,tenant,description"
GOOD_CLUSTER_TYPES = ["vSphere Cluster,vsphere-cluster,"]
GOOD_CLUSTERS = [
    "DC1-CLUSTER,vSphere Cluster,FR-PAR-DC1,active,",
    "LAB-CLUSTER,vSphere Cluster,,planned,",  # no site: its hosts and VMs may be anywhere
]
GOOD_CLUSTER_HOSTS = ["ESX-01,DC1-CLUSTER"]
GOOD_VMS = [
    "VM-01,FR-PAR-DC1,DC1-CLUSTER,Linux,8,16384,500000,,",
    "VM-02,FR-PAR-BO1,LAB-CLUSTER,,0.5,,,,",  # fractional vCPUs; platform and sizes optional
]
GOOD_VM_ADDRESSES = [
    "VM-01,eth0,10.0.1.11/24,CORP,active,,",
    "VM-01,eth1,10.0.2.11/24,CORP,active,,",  # a second interface on the same VM
    "VM-02,eth0,10.0.3.11/24,CORP,dhcp,,",
]

WLAN_GROUPS_HEADER = "name,slug,description"
WIRELESS_LANS_HEADER = "ssid,status,group,vlan,tenant,auth_type,auth_cipher"
GOOD_WLAN_GROUPS = ["EMEA-Corporate-WLAN,emea-corp-wlan,", "EMEA-Guest-WLAN,emea-guest-wlan,"]
GOOD_WIRELESS_LANS = [
    "DC1-CORP-WIFI,active,EMEA-Corporate-WLAN,USERS-DC1,,wpa-enterprise,aes",
    "BO1-GUEST-WIFI,active,EMEA-Guest-WLAN,USERS-BO1,,open,auto",
    "LAB-WIFI,disabled,,,,,",  # group, VLAN and security are optional
]

# Config context files: {file name: JSON object}.
GOOD_CONFIG_CONTEXTS: dict[str, dict[str, object]] = {
    "29_config_context_EU.json": {
        "name": "EU",
        "weight": 1000,
        "regions": ["Europe"],
        "data": {"dns": ["8.8.8.8"], "ntp": ["0.eu.pool.ntp.org"], "syslog": ["10.0.1.250"]},
    },
    # No regions: applies everywhere. Keys that merely contain "key" are not secrets.
    "29_config_context_GLOBAL.json": {
        "name": "GLOBAL",
        "weight": 100,
        "data": {"banner": "Authorised use only", "keyboard_layout": "us"},
    },
}
CONTACT_ROLES_HEADER = "name,slug,description"
CONTACTS_HEADER = "name,email"
ASSIGNMENTS_HEADER = "object_type,object_name,contact,role,priority"
GOOD_CONTACT_ROLES = ["Technical Lead,tech-lead,", "Operations Center (NOC),noc,"]
GOOD_CONTACTS = ["Ariadne Moore,ariadne.moore@corp.example", "Finnian O'Shea,"]  # email optional
GOOD_ASSIGNMENTS = [
    "site,FR-PAR-DC1,Ariadne Moore,Technical Lead,primary",
    "site,FR-PAR-DC1,Finnian O'Shea,Operations Center (NOC),secondary",
    "site,FR-PAR-BO1,Ariadne Moore,Technical Lead,primary",
    "site,FR-PAR-BO1,Finnian O'Shea,Technical Lead,",  # a second lead, not primary: allowed
]

# Files that point at sites, emptied by tests that shrink 05_sites.csv.
SITE_DEPENDENT = {
    "07_locations.csv": LOCATIONS_HEADER,
    "08_racks.csv": RACKS_HEADER,
    "06_vlan_groups.csv": VLAN_GROUPS_HEADER,
    "13_vlans.csv": VLANS_HEADER,
    "15_prefixes_with_vlan.csv": SITE_PREFIXES_HEADER,
    "16_devices_with_rack.csv": DEVICES_HEADER,
    "17_devices_with_rack_position.csv": HOSTS_HEADER,
    "18_power_panels.csv": POWER_PANELS_HEADER,
    "19_power_feeds.csv": POWER_FEEDS_HEADER,
    "20_pdus.csv": PDUS_HEADER,
    "21_portchannel.csv": PORT_CHANNELS_HEADER,
    "22_cables.csv": CABLES_HEADER,
    "23_clusters.csv": CLUSTERS_HEADER,
    "24_device_mapping.csv": CLUSTER_HOSTS_HEADER,
    "25_virtual_machines.csv": VMS_HEADER,
    "26_vm_ip_assignment.csv": VM_ADDRESSES_HEADER,
    "28_wireless_lans.csv": WIRELESS_LANS_HEADER,
    "30_contact_assignments.csv": ASSIGNMENTS_HEADER,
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
    write(tmp_path, "03_device_roles.csv", DEVICE_ROLES_HEADER, GOOD_DEVICE_ROLES)
    write(tmp_path, "04_device_platforms.csv", PLATFORMS_HEADER, GOOD_PLATFORMS)
    for path, text in GOOD_DEVICE_TYPES.items():
        write_device_type(tmp_path, path, text)
    write(tmp_path, "16_devices_with_rack.csv", DEVICES_HEADER, GOOD_DEVICES)
    write(tmp_path, "17_devices_with_rack_position.csv", HOSTS_HEADER, GOOD_HOSTS)
    write(tmp_path, "18_power_panels.csv", POWER_PANELS_HEADER, GOOD_POWER_PANELS)
    write(tmp_path, "19_power_feeds.csv", POWER_FEEDS_HEADER, GOOD_POWER_FEEDS)
    write(tmp_path, "20_pdus.csv", PDUS_HEADER, GOOD_PDUS)
    write(tmp_path, "21_portchannel.csv", PORT_CHANNELS_HEADER, GOOD_PORT_CHANNELS)
    write(tmp_path, "22_cables.csv", CABLES_HEADER, GOOD_CABLES)
    write(tmp_path, "22a_cluster_types.csv", CLUSTER_TYPES_HEADER, GOOD_CLUSTER_TYPES)
    write(tmp_path, "23_clusters.csv", CLUSTERS_HEADER, GOOD_CLUSTERS)
    write(tmp_path, "24_device_mapping.csv", CLUSTER_HOSTS_HEADER, GOOD_CLUSTER_HOSTS)
    write(tmp_path, "25_virtual_machines.csv", VMS_HEADER, GOOD_VMS)
    write(tmp_path, "26_vm_ip_assignment.csv", VM_ADDRESSES_HEADER, GOOD_VM_ADDRESSES)
    write(tmp_path, "27_wlan_groups.csv", WLAN_GROUPS_HEADER, GOOD_WLAN_GROUPS)
    write(tmp_path, "28_wireless_lans.csv", WIRELESS_LANS_HEADER, GOOD_WIRELESS_LANS)
    for name, context in GOOD_CONFIG_CONTEXTS.items():
        write_config_context(tmp_path, name, context)
    write(tmp_path, "29a_contact_roles.csv", CONTACT_ROLES_HEADER, GOOD_CONTACT_ROLES)
    write(tmp_path, "29b_contacts.csv", CONTACTS_HEADER, GOOD_CONTACTS)
    write(tmp_path, "30_contact_assignments.csv", ASSIGNMENTS_HEADER, GOOD_ASSIGNMENTS)
    return tmp_path


def write_config_context(folder: Path, name: str, context: object) -> None:
    """Write a config context file: a JSON value, or raw text when given a string."""
    text = context if isinstance(context, str) else json.dumps(context, indent=4)
    (folder / name).write_text(text, encoding="utf-8")


def write_device_type(folder: Path, path: str, text: str) -> None:
    target = folder / "device_types" / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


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
        "02_manufacturers.csv": 4,
        "03_device_roles.csv": 4,
        "04_device_platforms.csv": 2,
        "device_types/": 5,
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
        "16_devices_with_rack.csv": 4,
        "17_devices_with_rack_position.csv": 1,
        "18_power_panels.csv": 3,
        "19_power_feeds.csv": 3,
        "20_pdus.csv": 2,
        "21_portchannel.csv": 4,
        "22_cables.csv": 3,
        "22a_cluster_types.csv": 1,
        "23_clusters.csv": 2,
        "24_device_mapping.csv": 1,
        "25_virtual_machines.csv": 2,
        "26_vm_ip_assignment.csv": 3,
        "27_wlan_groups.csv": 2,
        "28_wireless_lans.csv": 3,
        "29_config_context_*.json": 2,
        "29a_contact_roles.csv": 2,
        "29b_contacts.csv": 2,
        "30_contact_assignments.csv": 4,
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
    clear_site_dependents(dataset)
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


# --- manufacturers, rack roles and rack types -----------------------------------------------


def test_duplicate_manufacturer_slug(dataset: Path) -> None:
    write(dataset, "02_manufacturers.csv", MANUFACTURERS_HEADER, [*GOOD_MANUFACTURERS, "X,apc,"])
    error = only_error(dataset)
    assert (error.file, error.line, error.message) == (
        "02_manufacturers.csv",
        6,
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
    without_bo1 = [row for row in GOOD_WIRELESS_LANS if "USERS-BO1" not in row]
    write(dataset, "28_wireless_lans.csv", WIRELESS_LANS_HEADER, without_bo1)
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


# --- device types (YAML) --------------------------------------------------------------------


def device_type_errors(dataset: Path) -> list[Issue]:
    return [e for e in validate_dataset(dataset).errors if e.file.startswith("device_types/")]


def test_device_type_not_valid_yaml(dataset: Path) -> None:
    write_device_type(dataset, "Cisco/bad.yaml", "manufacturer: Cisco\nmodel: [unclosed\n")
    error = only_error(dataset)
    assert error.file == "device_types/Cisco/bad.yaml"
    assert error.line > 0
    assert error.message.startswith("not valid YAML")


def test_device_type_must_be_a_mapping(dataset: Path) -> None:
    write_device_type(dataset, "Cisco/list.yaml", "- just\n- a list\n")
    assert only_error(dataset).message == "must be a YAML mapping of keys to values"


def test_device_type_u_height_is_required(dataset: Path) -> None:
    write_device_type(dataset, "Cisco/x.yaml", "manufacturer: Cisco\nmodel: X\nslug: x\n")
    error = only_error(dataset)
    assert (error.file, error.column, error.message) == (
        "device_types/Cisco/x.yaml",
        "u_height",
        "is required",
    )


def test_device_type_u_height_in_half_units(dataset: Path) -> None:
    write_device_type(
        dataset, "Cisco/x.yaml", "manufacturer: Cisco\nmodel: X\nslug: x\nu_height: 1.3\n"
    )
    error = only_error(dataset)
    assert (error.column, error.value) == ("u_height", "1.3")
    assert "multiple of 0.5" in error.message


def test_device_type_manufacturer_not_defined(dataset: Path) -> None:
    text = "manufacturer: Arista\nmodel: DCS-7050SX\nslug: dcs-7050sx\nu_height: 1\n"
    write_device_type(dataset, "Arista/7050.yaml", text)
    error = only_error(dataset)
    assert (error.column, error.value, error.message) == (
        "manufacturer",
        "Arista",
        "manufacturer is not defined in 02_manufacturers.csv",
    )


def test_duplicate_device_type_model(dataset: Path) -> None:
    text = "manufacturer: Cisco\nmodel: Nexus 9508\nslug: other-slug\nu_height: 13\n"
    write_device_type(dataset, "Cisco/spine-copy.yaml", text)
    error = only_error(dataset)
    assert error.file == "device_types/Cisco/spine.yaml"  # files are read in name order
    assert error.message == (
        "duplicate device type model for this manufacturer, "
        "first used in device_types/Cisco/spine-copy.yaml"
    )


def test_duplicate_interface_name_in_a_device_type(dataset: Path) -> None:
    text = (
        "manufacturer: Cisco\nmodel: X\nslug: x\nu_height: 1\ninterfaces:\n"
        "  - {name: Eth1, type: 1000base-t}\n  - {name: Eth1, type: 1000base-t}\n"
    )
    write_device_type(dataset, "Cisco/x.yaml", text)
    error = only_error(dataset)
    assert (error.column, error.value) == ("interfaces.1.name", "Eth1")
    assert error.message == "duplicate interface name, first used at interfaces.0"


def test_missing_device_types_folder_is_one_error(dataset: Path) -> None:
    shutil.rmtree(dataset / "device_types")
    error = only_error(dataset)
    assert (error.file, error.message) == ("device_types/", "folder not found")


# --- device roles and platforms -------------------------------------------------------------


def test_platform_manufacturer_not_defined(dataset: Path) -> None:
    write(
        dataset, "04_device_platforms.csv", PLATFORMS_HEADER, [*GOOD_PLATFORMS, "EOS,eos,Arista,"]
    )
    error = only_error(dataset)
    assert (error.file, error.column, error.value) == (
        "04_device_platforms.csv",
        "manufacturer",
        "Arista",
    )


def test_device_role_colour(dataset: Path) -> None:
    extra = "Router,router,red,"
    write(dataset, "03_device_roles.csv", DEVICE_ROLES_HEADER, [*GOOD_DEVICE_ROLES, extra])
    error = only_error(dataset)
    assert (error.file, error.column) == ("03_device_roles.csv", "color")


@pytest.mark.parametrize("missing", ["03_device_roles.csv", "04_device_platforms.csv"])
def test_missing_device_definitions_do_not_cascade(dataset: Path, missing: str) -> None:
    (dataset / missing).unlink()
    error = only_error(dataset)
    assert (error.file, error.message) == (missing, "file not found")


# --- devices --------------------------------------------------------------------------------


def write_devices(dataset: Path, *extra: str) -> None:
    write(dataset, "16_devices_with_rack.csv", DEVICES_HEADER, [*GOOD_DEVICES, *extra])


def device(
    name: str = "NEW-01",
    role: str = "Leaf Switch",
    device_type: str = "Nexus 93180YC-FX",
    maker: str = "Cisco",
    site: str = "FR-PAR-DC1",
    location: str = "",
    rack: str = "",
    status: str = "active",
    platform: str = "",
    position: str = "",
    face: str = "",
) -> str:
    """One 16_devices_with_rack.csv row; by default an unracked leaf at FR-PAR-DC1."""
    return (
        f"{name},{role},,{device_type},{maker},{site},{location},{rack},{status},{platform},,"
        f"{position},{face}"
    )


def test_device_status_uses_netbox_device_choices(dataset: Path) -> None:
    write_devices(dataset, device(status="retired"))
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("16_devices_with_rack.csv", 6, "status")
    assert "'decommissioning'" in error.message


def test_device_role_not_defined(dataset: Path) -> None:
    write_devices(dataset, device(role="Router"))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "role",
        "device role is not defined in 03_device_roles.csv",
    )


def test_device_type_not_defined(dataset: Path) -> None:
    write_devices(dataset, device(device_type="Nexus 9999"))
    error = only_error(dataset)
    assert (error.column, error.value, error.message) == (
        "device_type",
        "Nexus 9999",
        "device type is not defined in device_types/Cisco/",
    )


def test_device_type_belongs_to_its_manufacturer(dataset: Path) -> None:
    write_devices(dataset, device(device_type="Nexus 9508", maker="HPE"))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "device_type",
        "device type is not defined in device_types/HPE/",
    )


def test_device_manufacturer_not_defined_is_one_error(dataset: Path) -> None:
    write_devices(dataset, device(device_type="DCS-7050SX", maker="Arista"))
    error = only_error(dataset)  # the device type is not reported as well
    assert (error.column, error.value) == ("manufacturer", "Arista")


def test_device_platform_not_defined(dataset: Path) -> None:
    write_devices(dataset, device(platform="IOS-XR"))
    assert only_error(dataset).message == "platform is not defined in 04_device_platforms.csv"


def test_device_platform_must_match_its_manufacturer(dataset: Path) -> None:
    write_devices(
        dataset, device(device_type="ProLiant DL380 Gen10", maker="HPE", platform="NX-OS")
    )
    assert only_error(dataset).message == "platform is for manufacturer 'Cisco', not 'HPE'"


def test_platform_without_manufacturer_fits_any_device(dataset: Path) -> None:
    write_devices(
        dataset, device(device_type="ProLiant DL380 Gen10", maker="HPE", platform="Linux")
    )
    assert validate_dataset(dataset).issues == []


def test_device_location_must_be_at_its_site(dataset: Path) -> None:
    write_devices(dataset, device(site="FR-PAR-BO1", location="Room A"))
    assert "not at site 'FR-PAR-BO1'" in only_error(dataset).message


def test_duplicate_device_name_in_one_file(dataset: Path) -> None:
    write_devices(dataset, device(name="LEAF-01"))
    error = only_error(dataset)
    assert (error.line, error.message) == (6, "duplicate device name, first used on line 2")


def test_device_names_are_unique_across_files(dataset: Path) -> None:
    host = "LEAF-01,Server,,ProLiant DL380 Gen10,HPE,FR-PAR-DC1,,,active,,,"
    write(dataset, "17_devices_with_rack_position.csv", HOSTS_HEADER, [*GOOD_HOSTS, host])
    error = only_error(dataset)
    assert (error.file, error.message) == (
        "17_devices_with_rack_position.csv",
        "duplicate device name, first used on 16_devices_with_rack.csv:2",
    )


# --- rack placement -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        (device(position="5", face="front"), "position", "a rack position needs a rack"),
        (device(face="front"), "face", "a rack face needs a rack"),
        (
            device(rack="RK-01", position="5"),
            "face",
            "a rack position needs a face (front or rear)",
        ),
    ],
)
def test_rack_position_and_face_need_each_other(
    dataset: Path, row: str, column: str, message: str
) -> None:
    write_devices(dataset, row)
    error = only_error(dataset)
    assert (error.column, error.message) == (column, message)


def test_device_rack_not_defined(dataset: Path) -> None:
    write_devices(dataset, device(rack="RK-99"))
    error = only_error(dataset)
    assert (error.column, error.message) == ("rack", "rack is not defined in 08_racks.csv")


def test_device_rack_must_be_at_its_site(dataset: Path) -> None:
    write_devices(dataset, device(site="FR-PAR-BO1", rack="RK-02"))
    assert only_error(dataset).message == (
        "rack exists, but not at site 'FR-PAR-BO1'; it must be the same site"
    )


def test_device_location_must_match_its_rack(dataset: Path) -> None:
    write_devices(dataset, device(location="Floor 01", rack="RK-01"))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "location",
        "rack 'RK-01' is in location 'Room A', not 'Floor 01'",
    )


def test_device_must_fit_below_the_top_of_its_rack(dataset: Path) -> None:
    # A 13U device at U35 would need U35 to U47 of a 42U rack.
    write_devices(
        dataset, device(device_type="Nexus 9508", rack="RK-01", position="35", face="front")
    )
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "position",
        "needs U35 to U47, but rack 'RK-01' is only 42U",
    )


def test_two_devices_cannot_share_a_rack_unit(dataset: Path) -> None:
    write_devices(dataset, device(rack="RK-01", position="40", face="front"))
    error = only_error(dataset)
    assert (error.line, error.message) == (
        6,
        "U40 (front) of rack 'RK-01' is already taken by 'LEAF-01'",
    )


def test_full_depth_device_blocks_the_rear_too(dataset: Path) -> None:
    write_devices(dataset, device(rack="RK-02", position="5", face="rear"))
    assert only_error(dataset).message == (
        "U5 (rear) of rack 'RK-02' is already taken by 'SPINE-01'"
    )


def test_zero_u_device_cannot_have_a_position(dataset: Path) -> None:
    row = device(
        role="AP", device_type="Catalyst 9130AXI-E", rack="RK-01", position="10", face="front"
    )
    write_devices(dataset, row)
    assert only_error(dataset).message == "a 0U device type cannot have a rack position"


def test_rack_units_are_shared_across_device_files(dataset: Path) -> None:
    # ESX-01 in 17_ is 2U and full depth at U1 of RK-01; a leaf in 16_ already holds U2 front.
    write_devices(dataset, device(rack="RK-01", position="2", face="front"))
    error = only_error(dataset)
    assert (error.file, error.message) == (
        "17_devices_with_rack_position.csv",
        "U2 (front) of rack 'RK-01' is already taken by 'NEW-01'",
    )


# --- power panels ---------------------------------------------------------------------------


def write_panels(dataset: Path, *extra: str) -> None:
    write(dataset, "18_power_panels.csv", POWER_PANELS_HEADER, [*GOOD_POWER_PANELS, *extra])


def test_power_panel_site_not_defined_is_one_error(dataset: Path) -> None:
    write_panels(dataset, "PANEL-C,XX-NOPE-DC1,Room A,")
    error = only_error(dataset)  # the location is not reported as well
    assert (error.file, error.line, error.column) == ("18_power_panels.csv", 5, "site")


def test_power_panel_location_must_be_at_its_site(dataset: Path) -> None:
    write_panels(dataset, "PANEL-C,FR-PAR-BO1,Room A,")
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "location",
        "location exists, but not at site 'FR-PAR-BO1'; it must be the same site",
    )


def test_duplicate_power_panel_name_at_one_site(dataset: Path) -> None:
    write_panels(dataset, "PANEL-A,FR-PAR-DC1,,")
    error = only_error(dataset)
    assert (error.line, error.message) == (
        5,
        "duplicate power panel name at this site, first used on line 2",
    )


# --- power feeds ----------------------------------------------------------------------------


def write_feeds(dataset: Path, *extra: str) -> None:
    write(dataset, "19_power_feeds.csv", POWER_FEEDS_HEADER, [*GOOD_POWER_FEEDS, *extra])


def feed(
    name: str = "FEED-N",
    site: str = "FR-PAR-DC1",
    location: str = "Room A",
    panel: str = "PANEL-A",
    status: str = "active",
    kind: str = "primary",
    supply: str = "ac",
    phase: str = "three-phase",
    voltage: str = "208",
    amperage: str = "30",
    utilization: str = "80",
    rack: str = "RK-01",
) -> str:
    """One 19_power_feeds.csv row; by default a valid feed from PANEL-A to RK-01."""
    return (
        f"{name},{site},{location},{panel},{status},{kind},{supply},{phase},{voltage},"
        f"{amperage},{utilization},{rack},"
    )


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        (feed(status="retired"), "status", "'failed'"),
        (feed(kind="backup"), "type", "'redundant'"),
        (feed(supply="ups"), "supply", "'dc'"),
        (feed(phase="split-phase"), "phase", "'three-phase'"),
        (feed(voltage="0"), "voltage", "must not be 0"),
        (feed(voltage="208V"), "voltage", "must be a whole number"),
        (feed(amperage="0"), "amperage", "greater than or equal to 1"),
        (feed(utilization="120"), "max_utilization", "less than or equal to 100"),
        (feed(amperage=""), "amperage", "must not be empty"),
    ],
)
def test_power_feed_row_schema(dataset: Path, row: str, column: str, message: str) -> None:
    write_feeds(dataset, row)
    error = only_error(dataset)
    assert (error.line, error.column) == (5, column)
    assert message in error.message


def test_power_feed_panel_not_defined(dataset: Path) -> None:
    write_feeds(dataset, feed(panel="PANEL-Z"))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "power_panel",
        "power panel is not defined in 18_power_panels.csv",
    )


def test_power_feed_panel_must_be_at_its_site(dataset: Path) -> None:
    write_feeds(dataset, feed(site="FR-PAR-BO1", location="", panel="PANEL-B", rack=""))
    assert only_error(dataset).message == (
        "power panel exists, but not at site 'FR-PAR-BO1'; it must be the same site"
    )


def test_power_feed_location_must_match_its_panel(dataset: Path) -> None:
    write_feeds(dataset, feed(location="Floor 01", rack=""))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "location",
        "power panel 'PANEL-A' is in location 'Room A', not 'Floor 01'",
    )


def test_power_feed_rack_not_defined(dataset: Path) -> None:
    write_feeds(dataset, feed(rack="RK-99"))
    error = only_error(dataset)
    assert (error.column, error.message) == ("rack", "rack is not defined in 08_racks.csv")


def test_power_feed_rack_must_be_at_its_site(dataset: Path) -> None:
    write_feeds(dataset, feed(site="FR-PAR-BO1", location="", rack="RK-02"))
    assert only_error(dataset).message == (
        "rack exists, but not at site 'FR-PAR-BO1'; it must be the same site"
    )


def test_power_feed_location_must_match_its_rack(dataset: Path) -> None:
    write_feeds(dataset, feed(rack="RK-02"))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "location",
        "rack 'RK-02' is in location 'Floor 01', not 'Room A'",
    )


def test_power_feed_site_not_defined_is_one_error(dataset: Path) -> None:
    write_feeds(dataset, feed(site="XX-NOPE-DC1"))
    error = only_error(dataset)  # location, panel and rack are not reported as well
    assert (error.column, error.value) == ("site", "XX-NOPE-DC1")


def test_ac_power_feed_cannot_have_a_negative_voltage(dataset: Path) -> None:
    write_feeds(dataset, feed(voltage="-208"))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "voltage",
        "only a DC feed can have a negative voltage",
    )


def test_dc_power_feed_cannot_be_three_phase(dataset: Path) -> None:
    write_feeds(dataset, feed(supply="dc", voltage="-48"))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "phase",
        "a DC feed has no phases; use single-phase or an AC supply",
    )


def test_duplicate_power_feed_name_on_one_panel(dataset: Path) -> None:
    write_feeds(dataset, feed(name="FEED-A"))
    error = only_error(dataset)
    assert (error.line, error.message) == (
        5,
        "duplicate power feed name on this panel, first used on line 2",
    )


def test_missing_power_panels_file_does_not_cascade(dataset: Path) -> None:
    (dataset / "18_power_panels.csv").unlink()
    error = only_error(dataset)
    assert (error.file, error.message) == ("18_power_panels.csv", "file not found")


# --- PDUs -----------------------------------------------------------------------------------


def write_pdus(dataset: Path, *extra: str) -> None:
    write(dataset, "20_pdus.csv", PDUS_HEADER, [*GOOD_PDUS, *extra])


def pdu(
    name: str = "PDU-2A",
    device_type: str = "AP8865",
    site: str = "FR-PAR-DC1",
    location: str = "Room A",
    rack: str = "RK-01",
    face: str = "rear",
) -> str:
    """One 20_pdus.csv row; by default a valid 0U PDU on the rear of RK-01."""
    return f"{name},PDU,,{device_type},APC,{site},{location},{rack},active,,{face}"


def test_pdu_device_type_not_defined(dataset: Path) -> None:
    write_pdus(dataset, pdu(device_type="AP9572"))
    error = only_error(dataset)
    assert (error.file, error.column, error.message) == (
        "20_pdus.csv",
        "device_type",
        "device type is not defined in device_types/APC/",
    )


def test_pdu_name_must_not_repeat_a_device_name(dataset: Path) -> None:
    write_pdus(dataset, pdu(name="LEAF-01"))
    assert only_error(dataset).message == (
        "duplicate device name, first used on 16_devices_with_rack.csv:2"
    )


def test_pdu_face_needs_a_rack(dataset: Path) -> None:
    write_pdus(dataset, pdu(rack=""))
    error = only_error(dataset)
    assert (error.column, error.message) == ("face", "a rack face needs a rack")


def test_pdu_rack_must_be_at_its_site(dataset: Path) -> None:
    write_pdus(dataset, pdu(site="FR-PAR-BO1", location="", rack="RK-02"))
    assert only_error(dataset).message == (
        "rack exists, but not at site 'FR-PAR-BO1'; it must be the same site"
    )


def test_pdu_file_needs_no_position_column(dataset: Path) -> None:
    # The fixture's 20_pdus.csv has no position column at all; it must still be clean.
    assert "position" not in PDUS_HEADER.split(",")
    assert validate_dataset(dataset).issues == []


# --- port channels --------------------------------------------------------------------------


def write_port_channels(dataset: Path, *extra: str) -> None:
    rows = [*GOOD_PORT_CHANNELS, *extra]
    write(dataset, "21_portchannel.csv", PORT_CHANNELS_HEADER, rows)


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        ("NOPE-01,Port-channel1,lag,,", "device", "device is not defined in 16_"),
        (
            "LEAF-01,Port-channel2,lag,Port-channel1,",
            "lag_name",
            "a LAG cannot be a member of another LAG",
        ),
        (
            "LEAF-01,Ethernet1/3,lag,,",
            "name",
            "a LAG cannot reuse the name of a physical interface of device type 'Nexus 93180YC-FX'",
        ),
        (
            "LEAF-01,Ethernet1/99,25gbase-x-sfp28,Port-channel1,",
            "name",
            "not an interface of device type 'Nexus 93180YC-FX'",
        ),
        (
            "LEAF-01,Ethernet1/3,10gbase-t,Port-channel1,",
            "type",
            "device type 'Nexus 93180YC-FX' defines Ethernet1/3 as '25gbase-x-sfp28'",
        ),
        (
            "LEAF-01,Ethernet1/3,25gbase-x-sfp28,Port-channel9,",
            "lag_name",
            "LAG is not defined for this device in 21_portchannel.csv",
        ),
        (
            "LEAF-01,Ethernet1/1,25gbase-x-sfp28,Port-channel1,",
            "name",
            "duplicate interface on this device, first used on line 3",
        ),
        (
            "LEAF-01,Ethernet1/3,25G SFP28,Port-channel1,",
            "type",
            "must be a NetBox interface type, such as 1000base-t or lag",
        ),
    ],
)
def test_port_channel_rules(dataset: Path, row: str, column: str, message: str) -> None:
    write_port_channels(dataset, row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("21_portchannel.csv", 6, column)
    assert message in error.message


def test_lag_on_another_device_does_not_count(dataset: Path) -> None:
    # Port-channel1 exists on LEAF-01, but this member is on LEAF-02, whose own LAG is fine.
    write_port_channels(dataset, "LEAF-02,Ethernet1/3,25gbase-x-sfp28,Port-channel2,")
    error = only_error(dataset)
    assert (error.column, error.value) == ("lag_name", "Port-channel2")


def test_lag_must_be_defined_above_its_members(dataset: Path) -> None:
    rows = ["LEAF-01,Ethernet1/1,25gbase-x-sfp28,Port-channel1,", "LEAF-01,Port-channel1,lag,,"]
    write(dataset, "21_portchannel.csv", PORT_CHANNELS_HEADER, rows)
    error = only_error(dataset)
    assert (error.line, error.message) == (
        2,
        "LAG is defined further down; move it above this row",
    )


def test_missing_device_file_does_not_cascade_to_interfaces(dataset: Path) -> None:
    (dataset / "17_devices_with_rack_position.csv").unlink()  # ESX-01 is cabled in 22_
    error = only_error(dataset)
    assert (error.file, error.message) == ("17_devices_with_rack_position.csv", "file not found")


# --- cables ---------------------------------------------------------------------------------


def write_cables(dataset: Path, *extra: str) -> None:
    write(dataset, "22_cables.csv", CABLES_HEADER, [*GOOD_CABLES, *extra])


def cable(
    a_device: str = "LEAF-02",
    a_name: str = "Ethernet1/2",
    b_device: str = "ESX-01",
    b_name: str = "Gig-E 2",
    kind: str = "cat6",
    status: str = "connected",
    color: str = "",
    length: str = "3",
    unit: str = "m",
    a_type: str = "dcim.interface",
) -> str:
    """One 22_cables.csv row; by default a valid copper cable from LEAF-02 to ESX-01."""
    return (
        f"{a_device},{a_type},{a_name},{b_device},dcim.interface,{b_name},{kind},{status},"
        f"{color},{length},{unit},"
    )


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        (cable(a_type="dcim.frontport"), "side_a_type", "'dcim.interface'"),
        (cable(status="active"), "status", "'decommissioning'"),
        (cable(kind="fiber"), "type", "'smf-os2'"),
        (cable(length="-1"), "length", "greater than 0"),
        (cable(length="ten"), "length", "must be a number"),
        (cable(unit="metres"), "length_unit", "'ft'"),
        (cable(color="#4caf50"), "color", "6 lowercase hex digits"),
        (cable(length="3", unit=""), "length_unit", "a cable length needs a unit"),
        (cable(b_device="ESX-99"), "side_b_device", "device is not defined in 16_"),
        (
            cable(b_name="Gig-E 9"),
            "side_b_name",
            "not an interface of device type 'ProLiant DL380 Gen10'",
        ),
        (
            cable(a_device="LEAF-01", a_name="Port-channel1"),
            "side_a_name",
            "a LAG is virtual and cannot be cabled; cable its member interfaces",
        ),
        (
            cable(a_name="Ethernet1/1"),
            "side_a_name",
            "interface already has a cable, on line 4",
        ),
        (
            cable(b_device="LEAF-02", b_name="Ethernet1/2"),
            "side_b_name",
            "a cable cannot connect an interface to itself",
        ),
        (
            cable(kind="smf-os2"),
            "side_b_name",
            "a fibre cable (smf-os2) cannot end on a copper RJ-45 port (1000base-t)",
        ),
    ],
)
def test_cable_rules(dataset: Path, row: str, column: str, message: str) -> None:
    write_cables(dataset, row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("22_cables.csv", 5, column)
    assert message in error.message


# --- clusters -------------------------------------------------------------------------------


def write_clusters(dataset: Path, *extra: str) -> None:
    write(dataset, "23_clusters.csv", CLUSTERS_HEADER, [*GOOD_CLUSTERS, *extra])


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        ("NEW-CLUSTER,Hyper-V Cluster,,active,", "type", "cluster type is not defined in 22a_"),
        ("NEW-CLUSTER,vSphere Cluster,XX-NOPE-DC1,active,", "site", "site is not defined"),
        ("NEW-CLUSTER,vSphere Cluster,,retired,", "status", "'offline'"),
        ("DC1-CLUSTER,vSphere Cluster,,active,", "name", "duplicate cluster name"),
    ],
)
def test_cluster_rules(dataset: Path, row: str, column: str, message: str) -> None:
    write_clusters(dataset, row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("23_clusters.csv", 4, column)
    assert message in error.message


def test_missing_clusters_file_does_not_cascade(dataset: Path) -> None:
    (dataset / "23_clusters.csv").unlink()
    error = only_error(dataset)
    assert (error.file, error.message) == ("23_clusters.csv", "file not found")


# --- cluster hosts --------------------------------------------------------------------------


def write_cluster_hosts(dataset: Path, *extra: str) -> None:
    rows = [*GOOD_CLUSTER_HOSTS, *extra]
    write(dataset, "24_device_mapping.csv", CLUSTER_HOSTS_HEADER, rows)


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        ("ESX-99,DC1-CLUSTER", "device_name", "device is not defined in 16_"),
        ("LEAF-01,NO-CLUSTER", "cluster_name", "cluster is not defined in 23_clusters.csv"),
        (
            "AP-01,DC1-CLUSTER",
            "device_name",
            "is at site 'FR-PAR-BO1', but cluster 'DC1-CLUSTER' is at site 'FR-PAR-DC1'",
        ),
        (
            "ESX-01,LAB-CLUSTER",
            "device_name",
            "a device joins one cluster only; it is already mapped on line 2",
        ),
    ],
)
def test_cluster_host_rules(dataset: Path, row: str, column: str, message: str) -> None:
    write_cluster_hosts(dataset, row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("24_device_mapping.csv", 3, column)
    assert message in error.message


def test_cluster_without_site_takes_hosts_from_any_site(dataset: Path) -> None:
    write_cluster_hosts(dataset, "AP-01,LAB-CLUSTER")
    assert validate_dataset(dataset).issues == []


# --- virtual machines -----------------------------------------------------------------------


def write_vms(dataset: Path, *extra: str) -> None:
    write(dataset, "25_virtual_machines.csv", VMS_HEADER, [*GOOD_VMS, *extra])


def vm(
    name: str = "VM-09",
    site: str = "FR-PAR-DC1",
    cluster: str = "DC1-CLUSTER",
    platform: str = "Linux",
    vcpus: str = "4",
    memory: str = "8192",
    disk: str = "100000",
) -> str:
    """One 25_virtual_machines.csv row; by default a valid VM in DC1-CLUSTER."""
    return f"{name},{site},{cluster},{platform},{vcpus},{memory},{disk},,"


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        (vm(vcpus="0"), "vcpus", "greater than or equal to 0.01"),
        (vm(vcpus="eight"), "vcpus", "must be a number"),
        (vm(memory="16 GB"), "memory", "must be a whole number"),
        (vm(site=""), "site", "must not be empty"),
        (vm(cluster=""), "cluster", "must not be empty"),
        (vm(platform="windows-server-2025"), "platform", "platform is not defined in 04_"),
        (vm(cluster="NO-CLUSTER"), "cluster", "cluster is not defined in 23_clusters.csv"),
        (
            vm(site="FR-PAR-BO1"),
            "site",
            "is at site 'FR-PAR-BO1', but cluster 'DC1-CLUSTER' is at site 'FR-PAR-DC1'",
        ),
        (vm(name="VM-01"), "name", "duplicate virtual machine name, first used on line 2"),
    ],
)
def test_virtual_machine_rules(dataset: Path, row: str, column: str, message: str) -> None:
    write_vms(dataset, row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("25_virtual_machines.csv", 4, column)
    assert message in error.message


def test_vm_site_not_defined_is_one_error(dataset: Path) -> None:
    write_vms(dataset, vm(site="XX-NOPE-DC1"))
    error = only_error(dataset)  # the cluster's site is not compared as well
    assert (error.column, error.value) == ("site", "XX-NOPE-DC1")


# --- VM addresses ---------------------------------------------------------------------------


def write_vm_addresses(dataset: Path, *extra: str) -> None:
    rows = [*GOOD_VM_ADDRESSES, *extra]
    write(dataset, "26_vm_ip_assignment.csv", VM_ADDRESSES_HEADER, rows)


def vm_address(
    vm_name: str = "VM-01",
    interface: str = "eth2",
    address: str = "10.0.1.12/24",
    vrf: str = "CORP",
    status: str = "active",
) -> str:
    """One 26_vm_ip_assignment.csv row; by default a valid address in VM-01's site prefix."""
    return f"{vm_name},{interface},{address},{vrf},{status},,"


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        (vm_address(address="10.0.1.12"), "address", "needs a prefix length"),
        (vm_address(address="10.0.1.300/24"), "address", "is not an IP address"),
        (vm_address(status="up"), "status", "'slaac'"),
        (vm_address(vm_name="VM-99"), "vm_name", "virtual machine is not defined in 25_"),
        (vm_address(vrf="NOPE"), "vrf", "VRF is not defined in 12a_vrfs.csv"),
        (vm_address(address="10.0.1.0/24"), "address", "is the network address of 10.0.1.0/24"),
        (
            vm_address(address="10.0.1.255/24"),
            "address",
            "is the broadcast address of 10.0.1.0/24",
        ),
        (
            vm_address(address="10.0.1.11/24"),
            "address",
            "duplicate IP address in this VRF, first used on line 2",
        ),
        (
            vm_address(address="10.0.3.12/24"),
            "address",
            "not inside any prefix of site 'FR-PAR-DC1' in VRF 'CORP' in 15_prefixes_with_vlan",
        ),
        (vm_address(address="10.0.1.12/16"), "address", "sits in 10.0.1.0/24, so it needs /24"),
    ],
)
def test_vm_address_rules(dataset: Path, row: str, column: str, message: str) -> None:
    write_vm_addresses(dataset, row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("26_vm_ip_assignment.csv", 5, column)
    assert message in error.message


def test_duplicate_address_check_is_per_vrf(dataset: Path) -> None:
    # 10.0.1.11 is taken in CORP, not in GUEST: the only error is that GUEST has no such
    # site prefix, never a duplicate.
    write_vm_addresses(dataset, vm_address(address="10.0.1.11/24", vrf="GUEST"))
    error = only_error(dataset)
    assert error.message.startswith("not inside any prefix")


# --- wireless -------------------------------------------------------------------------------


def write_wireless_lans(dataset: Path, *extra: str) -> None:
    rows = [*GOOD_WIRELESS_LANS, *extra]
    write(dataset, "28_wireless_lans.csv", WIRELESS_LANS_HEADER, rows)


def wlan(
    ssid: str = "NEW-WIFI",
    status: str = "active",
    group: str = "EMEA-Corporate-WLAN",
    vlan: str = "VOICE-DC1",
    auth_type: str = "wpa-enterprise",
    cipher: str = "aes",
) -> str:
    """One 28_wireless_lans.csv row; by default a valid WPA-Enterprise network."""
    return f"{ssid},{status},{group},{vlan},,{auth_type},{cipher}"


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        (wlan(ssid="S" * 33), "ssid", "at most 32 characters"),
        (wlan(status="up"), "status", "'deprecated'"),
        (wlan(auth_type="wpa3"), "auth_type", "'wpa-enterprise'"),
        (wlan(cipher="ccmp"), "auth_cipher", "'tkip'"),
        (wlan(group="AMER-IoT-WLAN"), "group", "WLAN group is not defined in 27_wlan_groups.csv"),
        (wlan(vlan="IOT-DC1"), "vlan", "VLAN is not defined in 13_vlans.csv"),
        (
            wlan(auth_type="open", cipher="aes"),
            "auth_cipher",
            "an open network has no encryption; use auto or leave it blank",
        ),
        (wlan(ssid="DC1-CORP-WIFI"), "ssid", "duplicate SSID, first used on line 2"),
    ],
)
def test_wireless_lan_rules(dataset: Path, row: str, column: str, message: str) -> None:
    write_wireless_lans(dataset, row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("28_wireless_lans.csv", 5, column)
    assert message in error.message


def test_wireless_vlan_name_must_be_unique_across_vlan_groups(dataset: Path) -> None:
    # USERS-DC1 also in BO1-VLANS: allowed for VLANs, but a WLAN can no longer find it by name.
    write_vlans(dataset, "USERS-DC1,120,BO1-VLANS,Users,,active")
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("28_wireless_lans.csv", 2, "vlan")
    assert error.message == (
        "VLAN name is used in 2 VLAN groups ('DC1-VLANS', 'BO1-VLANS'); "
        "rename one so it can be found by name"
    )


def test_duplicate_wlan_group_slug(dataset: Path) -> None:
    rows = [*GOOD_WLAN_GROUPS, "EMEA-IoT-WLAN,emea-corp-wlan,"]
    write(dataset, "27_wlan_groups.csv", WLAN_GROUPS_HEADER, rows)
    error = only_error(dataset)
    assert (error.line, error.message) == (4, "duplicate WLAN group slug, first used on line 2")


def test_missing_wlan_groups_file_does_not_cascade(dataset: Path) -> None:
    (dataset / "27_wlan_groups.csv").unlink()
    error = only_error(dataset)
    assert (error.file, error.message) == ("27_wlan_groups.csv", "file not found")


# --- config contexts ------------------------------------------------------------------------

NEW_CONTEXT = "29_config_context_NEW.json"


def context(**changes: object) -> dict[str, object]:
    """A valid config context, with some keys changed (a value of None drops the key)."""
    base: dict[str, object] = {"name": "NEW", "weight": 1000, "data": {"ntp": ["pool.ntp.org"]}}
    base.update(changes)
    return {key: value for key, value in base.items() if value is not None}


def test_config_context_not_valid_json(dataset: Path) -> None:
    write_config_context(dataset, NEW_CONTEXT, '{\n    "name": "NEW"\n    "weight": 1\n}\n')
    error = only_error(dataset)  # the missing comma is noticed where "weight" starts
    assert (error.file, error.line) == (NEW_CONTEXT, 3)
    assert error.message.startswith("not valid JSON: ")


def test_config_context_must_be_an_object(dataset: Path) -> None:
    write_config_context(dataset, NEW_CONTEXT, [])
    assert only_error(dataset).message == "must be a JSON object"


@pytest.mark.parametrize(
    ("changed", "column", "message"),
    [
        (context(weight=None), "weight", "is required"),
        (context(weight=-1), "weight", "greater than or equal to 0"),
        (context(region=["Europe"]), "region", "is not a known key; settings belong under data"),
        (context(regions=["Antarctica"]), "regions.0", "region is not defined in 01_regions.csv"),
        (context(name="EU"), "name", "duplicate config context name, first used in "),
        (context(data={"dns": ["dns.google"]}), "data.dns.0", "is not an IP address"),
        (context(data={"syslog": "10.0.1.250"}), "data.syslog", "must be a list of IP addresses"),
    ],
)
def test_config_context_rules(
    dataset: Path, changed: dict[str, object], column: str, message: str
) -> None:
    write_config_context(dataset, NEW_CONTEXT, changed)
    error = only_error(dataset)
    assert (error.file, error.column) == (NEW_CONTEXT, column)
    assert message in error.message


@pytest.mark.parametrize(
    ("data", "column"),
    [
        ({"snmp_community": "EMEA-CORP"}, "data.snmp_community"),
        ({"snmp": {"v2c": {"community": "public"}}}, "data.snmp.v2c.community"),
        ({"users": [{"name": "ops", "password": "x"}]}, "data.users.0.password"),
        ({"tacacs": {"secret": "x"}}, "data.tacacs.secret"),
        ({"netbox_api_key": "x"}, "data.netbox_api_key"),
    ],
)
def test_config_context_must_not_hold_secrets(
    dataset: Path, data: dict[str, object], column: str
) -> None:
    write_config_context(dataset, NEW_CONTEXT, context(data=data))
    error = only_error(dataset)
    assert (error.column, error.message) == (
        column,
        "looks like a credential; keep secrets out of the source of truth",
    )


# --- contacts -------------------------------------------------------------------------------


def test_duplicate_contact_name(dataset: Path) -> None:
    rows = [*GOOD_CONTACTS, "Ariadne Moore,ariadne.m@corp.example"]
    write(dataset, "29b_contacts.csv", CONTACTS_HEADER, rows)
    error = only_error(dataset)
    assert (error.line, error.message) == (4, "duplicate contact name, first used on line 2")


def test_contact_email_format(dataset: Path) -> None:
    write(dataset, "29b_contacts.csv", CONTACTS_HEADER, [*GOOD_CONTACTS, "Nora Whitlock,nora@"])
    error = only_error(dataset)
    assert (error.column, error.message) == (
        "email",
        "is not an email address such as name@corp.example",
    )


def test_duplicate_contact_role_slug(dataset: Path) -> None:
    rows = [*GOOD_CONTACT_ROLES, "Tech Lead,tech-lead,"]
    write(dataset, "29a_contact_roles.csv", CONTACT_ROLES_HEADER, rows)
    assert only_error(dataset).message == "duplicate contact role slug, first used on line 2"


def write_assignments(dataset: Path, *extra: str) -> None:
    rows = [*GOOD_ASSIGNMENTS, *extra]
    write(dataset, "30_contact_assignments.csv", ASSIGNMENTS_HEADER, rows)


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        ("device,LEAF-01,Ariadne Moore,Technical Lead,", "object_type", "'site'"),
        ("site,XX-NOPE-DC1,Ariadne Moore,Technical Lead,", "object_name", "site is not defined"),
        ("site,FR-PAR-DC1,Nora Whitlock,Technical Lead,", "contact", "not defined in 29b_"),
        ("site,FR-PAR-DC1,Ariadne Moore,Site Manager,", "role", "not defined in 29a_"),
        ("site,FR-PAR-DC1,Ariadne Moore,Operations Center (NOC),main", "priority", "'tertiary'"),
        (
            "site,FR-PAR-DC1,Ariadne Moore,Technical Lead,",
            "contact",
            "this contact already has this role here, on line 2",
        ),
        (
            "site,FR-PAR-DC1,Finnian O'Shea,Technical Lead,primary",
            "priority",
            "site 'FR-PAR-DC1' already has a primary 'Technical Lead', on line 2",
        ),
    ],
)
def test_contact_assignment_rules(dataset: Path, row: str, column: str, message: str) -> None:
    write_assignments(dataset, row)
    error = only_error(dataset)
    assert (error.file, error.line, error.column) == ("30_contact_assignments.csv", 6, column)
    assert message in error.message


def test_missing_contacts_file_does_not_cascade(dataset: Path) -> None:
    (dataset / "29b_contacts.csv").unlink()
    error = only_error(dataset)
    assert (error.file, error.message) == ("29b_contacts.csv", "file not found")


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
        "03_device_roles.csv",
        "04_device_platforms.csv",
        "device_types/",
        "16_devices_with_rack.csv",
        "17_devices_with_rack_position.csv",
        "18_power_panels.csv",
        "19_power_feeds.csv",
        "20_pdus.csv",
        "21_portchannel.csv",
        "22_cables.csv",
        "22a_cluster_types.csv",
        "23_clusters.csv",
        "24_device_mapping.csv",
        "25_virtual_machines.csv",
        "26_vm_ip_assignment.csv",
        "27_wlan_groups.csv",
        "28_wireless_lans.csv",
        "29_config_context_*.json",
        "29a_contact_roles.csv",
        "29b_contacts.csv",
        "30_contact_assignments.csv",
    }

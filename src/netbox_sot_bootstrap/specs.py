"""Which data file loads into which NetBox endpoint, and how its columns map to API fields.

``SPECS`` is in load order and covers every data file, ``00_`` → ``30_``: organisation, sites,
locations, racks, circuits, IPAM, device types with their component templates, devices, power,
port channels, cables, virtualization, wireless, config contexts and contacts.

Natural keys follow the validator's uniqueness rules: most objects by name; locations, racks and
power panels by site and name; provider accounts and networks by provider and name; circuits by
provider and circuit ID; VLANs by group and VID; prefixes by VRF and network; rack types by
model; device types by manufacturer and model; templates by device type and name; power feeds
by site, panel and name; interfaces by device and name; cables by their two ends; VM interfaces
by VM and name; IP addresses by VRF and address (without the mask); wireless LANs by SSID;
contact assignments by object, contact and role.
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from netbox_sot_bootstrap.engine import Key, KeyOf, LoadError, Ref, Spec, Value, read_rows
from netbox_sot_bootstrap.models import (
    CableRow,
    CircuitRow,
    CircuitTypeRow,
    ClusterHostRow,
    ClusterRow,
    ClusterTypeRow,
    ComponentTemplate,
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
from netbox_sot_bootstrap.netbox import Record
from netbox_sot_bootstrap.validate import (
    CABLES,
    CIRCUIT_TYPES,
    CIRCUITS,
    CLUSTER_HOSTS,
    CLUSTER_TYPES,
    CLUSTERS,
    CONFIG_CONTEXTS,
    CONTACT_ASSIGNMENTS,
    CONTACT_ROLES,
    CONTACTS,
    CONTAINER_PREFIXES,
    DEVICE_ROLES,
    DEVICE_TYPES,
    HOSTS,
    IPAM_ROLES,
    LOCATIONS,
    MANUFACTURERS,
    PDUS,
    PLATFORMS,
    PORT_CHANNELS,
    POWER_FEEDS,
    POWER_PANELS,
    PROVIDER_ACCOUNTS,
    PROVIDER_NETWORKS,
    PROVIDERS,
    RACK_ROLES,
    RACK_TYPES,
    RACKED_DEVICES,
    RACKS,
    REGIONS,
    SITE_PREFIXES,
    SITES,
    VIRTUAL_MACHINES,
    VLAN_GROUPS,
    VLANS,
    VM_ADDRESSES,
    VRFS,
    WIRELESS_LANS,
    WLAN_GROUPS,
)


def _text(value: str | None) -> str:
    """NetBox stores a blank text field as ``""``, never null."""
    return value or ""


def _ref(kind: str, *key: str | None) -> Ref | None:
    """A reference, or ``None`` (an empty cell) if any part of the key is missing."""
    parts = [part for part in key if part is not None]
    return Ref(kind, tuple(parts)) if len(parts) == len(key) else None


def _by_name(record: Record, _: KeyOf) -> Key:
    return (str(record["name"]),)


def _by_site_and_name(record: Record, _: KeyOf) -> Key:
    return (str(record["site"]["name"]), str(record["name"]))


def _name_only(row: Any) -> Key:
    return (str(row.name),)


def _parent(row: Any) -> Key | None:
    return None if row.parent is None else (str(row.parent),)


def _named(row: Any) -> dict[str, Value]:
    """The fields almost every object has: name, slug and description."""
    return {"name": row.name, "slug": row.slug, "description": _text(row.description)}


def _coloured(row: DeviceRoleRow | RackRoleRow) -> dict[str, Value]:
    return {**_named(row), "color": row.color}


def _nested(kind: str) -> Callable[[Any], dict[str, Value]]:
    """``desired`` for a tree (regions, site groups): the parent is the same kind."""

    def desired(row: RegionRow | SiteGroupRow) -> dict[str, Value]:
        return {**_named(row), "parent": _ref(kind, row.parent)}

    return desired


def _platform(row: PlatformRow) -> dict[str, Value]:
    return {**_named(row), "manufacturer": _ref("manufacturer", row.manufacturer)}


def _site(row: SiteRow) -> dict[str, Value]:
    return {
        **_named(row),
        "status": row.status,
        "region": _ref("region", row.region),
        "group": _ref("site-group", row.group),
        "tenant": _ref("tenant", row.tenant),
    }


def _vlan_group(row: VlanGroupRow) -> dict[str, Value]:
    # NetBox scopes a VLAN group with a (type, id) pair instead of a site field.
    return {
        **_named(row),
        "scope_type": "dcim.site" if row.site else None,
        "scope_id": _ref("site", row.site),
    }


def _location(row: LocationRow) -> dict[str, Value]:
    return {
        **_named(row),
        "site": Ref("site", (row.site,)),
        "parent": _ref("location", row.site, row.parent),
        "status": row.status,
        "tenant": _ref("tenant", row.tenant),
    }


def _rack_type(row: RackTypeRow) -> dict[str, Value]:
    return {
        "manufacturer": Ref("manufacturer", (row.manufacturer,)),
        "model": row.model,
        "slug": row.slug,
        "form_factor": row.form_factor,
        "width": row.width,
        "u_height": row.u_height,
        "description": _text(row.description),
    }


def _rack(row: RackRow) -> dict[str, Value]:
    # The rack type supplies form factor, width and height, so the rack does not repeat them.
    return {
        "name": row.name,
        "site": Ref("site", (row.site,)),
        "location": _ref("location", row.site, row.location),
        "status": row.status,
        "tenant": _ref("tenant", row.tenant),
        "role": _ref("rack-role", row.role),
        "rack_type": _ref("rack-type", row.rack_type),
    }


# --- circuits --------------------------------------------------------------------------------


def _by_provider(record: Record, _: KeyOf) -> Key:
    return (str(record["provider"]["name"]), str(record["name"] or ""))


def _circuit_key(record: Record, _: KeyOf) -> Key:
    return (str(record["provider"]["name"]), str(record["cid"]))


def _provider_account(row: ProviderAccountRow) -> dict[str, Value]:
    return {
        "provider": Ref("provider", (row.provider,)),
        "name": row.name,
        "account": row.account,
        "description": _text(row.description),
    }


def _provider_network(row: ProviderNetworkRow) -> dict[str, Value]:
    return {
        "provider": Ref("provider", (row.provider,)),
        "name": row.name,
        "description": _text(row.description),
    }


def _circuit(row: CircuitRow) -> dict[str, Value]:
    # An account is named per provider, so the circuit's own provider completes its key.
    return {
        "cid": row.cid,
        "provider": Ref("provider", (row.provider,)),
        "type": Ref("circuit-type", (row.type,)),
        "provider_account": _ref("provider-account", row.provider, row.provider_account),
        "status": row.status,
        "commit_rate": row.commit_rate,
    }


# --- IPAM ------------------------------------------------------------------------------------
# A VLAN is known by its group and VID (NetBox's own uniqueness rule); a prefix by its VRF and
# network. "" stands for "no group" / "the global table" in a key.


def _vlan_key(record: Record, _: KeyOf) -> Key:
    group = record.get("group")
    return (str(group["name"]) if group else "", str(record["vid"]))


def _prefix_key(record: Record, _: KeyOf) -> Key:
    vrf = record.get("vrf")
    return (str(vrf["name"]) if vrf else "", str(record["prefix"]))


def _vrf(row: VrfRow) -> dict[str, Value]:
    return {"name": row.name, "rd": row.rd, "description": _text(row.description)}


def _ipam_role(row: IpamRoleRow) -> dict[str, Value]:
    return {**_named(row), "weight": row.weight}


def _vlan(row: VlanRow) -> dict[str, Value]:
    return {
        "name": row.name,
        "vid": row.vid,
        "group": _ref("vlan-group", row.group),
        "role": _ref("ipam-role", row.role),
        "status": row.status,
        "description": _text(row.description),
    }


def _prefix(row: PrefixRow) -> dict[str, Value]:
    return {
        "prefix": row.prefix,
        "vrf": _ref("vrf", row.vrf),
        "status": row.status,
        "description": _text(row.description),
    }


def _site_prefix(data_dir: Path) -> Callable[[SitePrefixRow], dict[str, Value]]:
    """A site prefix names its VLAN by VID; the VLAN is that VID in the site's VLAN group,
    which ``06_vlan_groups.csv`` names (the validator allows one group per site)."""
    group_of: dict[str, str] = {}
    for _, group in read_rows(data_dir / VLAN_GROUPS, VlanGroupRow):
        if group.site is not None:
            group_of.setdefault(group.site, group.name)

    def desired(row: SitePrefixRow) -> dict[str, Value]:
        vlan = None
        if row.vlan is not None and row.site is not None:
            if row.site not in group_of:  # the validator reports this first
                raise LoadError(f"site {row.site!r} has no VLAN group in {VLAN_GROUPS}")
            vlan = Ref("vlan", (group_of[row.site], str(row.vlan)))
        return {
            **_prefix(row),
            # NetBox 4.2+ scopes a prefix with a (type, id) pair instead of a site field.
            "scope_type": "dcim.site" if row.site else None,
            "scope_id": _ref("site", row.site),
            "vlan": vlan,
        }

    return desired


# --- device types and their component templates ------------------------------------------------
# NetBox copies a device type's templates onto a device only when the device is created, so
# every template is loaded before the first device.


def _yaml_files(folder: Path) -> list[dict[str, Any]]:
    """Every device type file, in path order. The validator has already parsed them."""
    paths = sorted(p for p in folder.rglob("*") if p.suffix in {".yaml", ".yml"})
    return [yaml.safe_load(path.read_text(encoding="utf-8-sig")) for path in paths]


def _read_device_types(folder: Path) -> list[tuple[int, DeviceTypeFile]]:
    return [(0, DeviceTypeFile.model_validate(data)) for data in _yaml_files(folder)]


def _read_components(section: str) -> Callable[[Path], list[tuple[int, ComponentTemplate]]]:
    """A reader for one component list, such as ``interfaces`` or ``power-ports``."""

    def read(folder: Path) -> list[tuple[int, ComponentTemplate]]:
        rows = []
        for data in _yaml_files(folder):
            owner = {"manufacturer": data["manufacturer"], "model": data["model"]}
            for item in data.get(section) or []:
                rows.append((0, ComponentTemplate.model_validate({**item, **owner})))
        return rows

    return read


def _set(values: dict[str, Value], row: BaseModel, *fields: str) -> dict[str, Value]:
    """Add each field the row sets; a field the file leaves out is not managed."""
    for name in fields:
        value = getattr(row, name)
        if value is not None:
            values[name] = value
    return values


def _device_type(row: DeviceTypeFile) -> dict[str, Value]:
    values: dict[str, Value] = {
        "manufacturer": Ref("manufacturer", (row.manufacturer,)),
        "model": row.model,
        "slug": row.slug,
        "u_height": row.u_height,
        "is_full_depth": row.is_full_depth,
    }
    fields = ("part_number", "airflow", "weight", "weight_unit", "description", "comments")
    return _set(values, row, *fields)


def _device_type_key(record: Record, _: KeyOf) -> Key:
    return (str(record["manufacturer"]["name"]), str(record["model"]))


def _template_key(record: Record, key_of: KeyOf) -> Key:
    """(manufacturer, model, name). NetBox returns the device type by ID and model only."""
    if record.get("device_type"):
        return (*key_of("device-type", record["device_type"]["id"]), str(record["name"]))
    # A module type's template (not in the dataset): keyed apart so it never matches a row.
    return ("module-type", str((record.get("module_type") or {}).get("id")), str(record["name"]))


def _component(row: ComponentTemplate) -> dict[str, Value]:
    values: dict[str, Value] = {
        "device_type": Ref("device-type", (row.manufacturer, row.model)),
        "name": row.name,
    }
    if row.power_port is not None:
        values["power_port"] = Ref(
            "power-port-template", (row.manufacturer, row.model, row.power_port)
        )
    fields = ("type", "label", "description", "mgmt_only", "poe_mode", "poe_type")
    return _set(values, row, *fields, "maximum_draw", "allocated_draw", "feed_leg", "position")


def _template_spec(section: str, endpoint: str, title: str) -> Spec[ComponentTemplate]:
    return Spec(
        file=DEVICE_TYPES,
        model=ComponentTemplate,
        kind=endpoint.removeprefix("dcim.").removesuffix("s"),  # e.g. "interface-template"
        endpoint=endpoint,
        row_key=lambda row: (row.manufacturer, row.model, row.name),
        record_key=_template_key,
        desired=_component,
        read=_read_components(section),
        title=title,
    )


# --- devices and power ---------------------------------------------------------------------------


def _device(row: PduRow) -> dict[str, Value]:
    """A device from any of the three device files; PDUs have no position or platform."""
    values: dict[str, Value] = {
        "name": row.name,
        "role": Ref("device-role", (row.role,)),
        "device_type": Ref("device-type", (row.manufacturer, row.device_type)),
        "site": Ref("site", (row.site,)),
        "location": _ref("location", row.site, row.location),
        "rack": _ref("rack", row.site, row.rack),
        "face": _text(row.face),  # NetBox takes "" for "no face", not null
        "status": row.status,
        "tenant": _ref("tenant", row.tenant),
        "description": _text(row.description),
    }
    if isinstance(row, DeviceRow):
        values["position"] = row.position
    if isinstance(row, DeviceWithPlatformRow):
        values["platform"] = _ref("platform", row.platform)
    return values


def _device_key(record: Record, _: KeyOf) -> Key:
    return (str(record["name"] or ""),)  # NetBox allows unnamed devices; the dataset does not


def _template_interfaces(data_dir: Path) -> Callable[[PduRow], list[tuple[str, Key, Record]]]:
    """The interfaces NetBox gives a new device: one per interface template of its type."""
    templates: dict[Key, list[tuple[str, str]]] = {}
    for data in _yaml_files(data_dir / DEVICE_TYPES):
        interfaces = [(str(i["name"]), str(i["type"])) for i in data.get("interfaces") or []]
        templates[(str(data["manufacturer"]), str(data["model"]))] = interfaces

    def implied(row: PduRow) -> list[tuple[str, Key, Record]]:
        found = templates.get((row.manufacturer, row.device_type), [])
        return [
            (
                "interface",
                (row.name, name),
                {"device": Ref("device", (row.name,)), "name": name, "type": {"value": kind}},
            )
            for name, kind in found
        ]

    return implied


def _device_spec(file: str, model: type[PduRow]) -> Spec[Any]:
    return Spec(
        file=file,
        model=model,
        kind="device",  # one kind for all three files: cables and clusters name devices
        endpoint="dcim.devices",
        row_key=_name_only,
        record_key=_device_key,
        desired=_device,
        implies=_template_interfaces,
    )


def _power_panel(row: PowerPanelRow) -> dict[str, Value]:
    return {
        "name": row.name,
        "site": Ref("site", (row.site,)),
        "location": _ref("location", row.site, row.location),
        "description": _text(row.description),
    }


def _power_feed(row: PowerFeedRow) -> dict[str, Value]:
    # The site and location columns only find the panel and rack; a feed has neither field.
    return {
        "name": row.name,
        "power_panel": Ref("power-panel", (row.site, row.power_panel)),
        "rack": _ref("rack", row.site, row.rack),
        "status": row.status,
        "type": row.type,
        "supply": row.supply,
        "phase": row.phase,
        "voltage": row.voltage,
        "amperage": row.amperage,
        "max_utilization": row.max_utilization,
        "description": _text(row.description),
    }


def _power_feed_key(record: Record, key_of: KeyOf) -> Key:
    """(site, panel, feed): feed names are unique per panel, panel names per site."""
    return (*key_of("power-panel", record["power_panel"]["id"]), str(record["name"]))


# --- port channels and cables ---------------------------------------------------------------


def _interface(row: PortChannelRow) -> dict[str, Value]:
    """A LAG is created; a member already exists (from its device type) and joins its LAG."""
    return {
        "device": Ref("device", (row.device,)),
        "name": row.name,
        "type": row.type,
        "lag": _ref("interface", row.device, row.lag_name),
        "description": _text(row.description),
    }


def _interface_key(record: Record, _: KeyOf) -> Key:
    return (str(record["device"]["name"]), str(record["name"]))


def _ordered(a: Key, b: Key) -> Key:
    """A cable's two ends in a fixed order, so A-B and B-A are the same cable."""
    return a + b if a <= b else b + a


def _cable_row_key(row: CableRow) -> Key:
    return _ordered((row.side_a_device, row.side_a_name), (row.side_b_device, row.side_b_name))


def _cable_end(terminations: list[Record] | None, key_of: KeyOf) -> Key:
    parts: list[str] = []
    for end in terminations or []:
        if end.get("object_type") == "dcim.interface":
            parts.extend(key_of("interface", end["object_id"]))
        else:  # a front port, circuit termination ...: never one of the dataset's ends
            parts.extend((str(end.get("object_type")), str(end.get("object_id"))))
    return tuple(parts)


def _cable_key(record: Record, key_of: KeyOf) -> Key:
    a = _cable_end(record.get("a_terminations"), key_of)
    return _ordered(a, _cable_end(record.get("b_terminations"), key_of))


def _cable(row: CableRow) -> dict[str, Value]:
    return {
        "status": row.status,
        "type": _text(row.type),
        "color": _text(row.color),
        "length": None if row.length is None else float(row.length),
        "length_unit": row.length_unit,
        "description": _text(row.description),
    }


def _cable_ends(row: CableRow) -> dict[str, Any]:
    # The ends are the cable's natural key: a cable with other ends is another cable.
    def end(device: str, name: str) -> list[dict[str, Any]]:
        interface = Ref("interface", (device, name))
        return [{"object_type": "dcim.interface", "object_id": interface}]

    return {
        "a_terminations": end(row.side_a_device, row.side_a_name),
        "b_terminations": end(row.side_b_device, row.side_b_name),
    }


# --- virtualization ------------------------------------------------------------------------------
# 24_ and the primary IPs only set a field on objects that other files create (Spec.update_only).


def _cluster(row: ClusterRow) -> dict[str, Value]:
    return {
        "name": row.name,
        "type": Ref("cluster-type", (row.type,)),
        "status": row.status,
        # NetBox 4.2+ scopes a cluster with a (type, id) pair instead of a site field.
        "scope_type": "dcim.site" if row.site else None,
        "scope_id": _ref("site", row.site),
        "description": _text(row.description),
    }


def _cluster_host(row: ClusterHostRow) -> dict[str, Value]:
    return {"cluster": Ref("cluster", (row.cluster_name,))}


def _virtual_machine(row: VirtualMachineRow) -> dict[str, Value]:
    return {
        "name": row.name,
        "site": Ref("site", (row.site,)),
        "cluster": Ref("cluster", (row.cluster,)),
        "platform": _ref("platform", row.platform),
        "vcpus": None if row.vcpus is None else float(row.vcpus),
        "memory": row.memory,  # MB, as is disk (NetBox 4.0+)
        "disk": row.disk,
        "tenant": _ref("tenant", row.tenant),
        "description": _text(row.description),
    }


def _vm_interface_key(record: Record, _: KeyOf) -> Key:
    return (str(record["virtual_machine"]["name"]), str(record["name"]))


def _read_vm_interfaces(path: Path) -> list[tuple[int, VmAddressRow]]:
    """One row per VM interface: the first address line that names it."""
    seen: set[Key] = set()
    rows = []
    for line, row in read_rows(path, VmAddressRow):
        if (row.vm_name, row.interface) not in seen:
            seen.add((row.vm_name, row.interface))
            rows.append((line, row))
    return rows


def _vm_interface(row: VmAddressRow) -> dict[str, Value]:
    return {"virtual_machine": Ref("virtual-machine", (row.vm_name,)), "name": row.interface}


def _ip_key(vrf: str | None, address: str) -> Key:
    """(VRF, IP without its mask): an address entered with another mask is the same address."""
    return (vrf or "", str(ipaddress.ip_interface(address).ip))


def _ip_address_key(record: Record, _: KeyOf) -> Key:
    vrf = record.get("vrf")
    return _ip_key(str(vrf["name"]) if vrf else None, str(record["address"]))


def _ip_address(row: VmAddressRow) -> dict[str, Value]:
    return {
        "address": row.address,
        "vrf": _ref("vrf", row.vrf),
        "status": row.status,
        "tenant": _ref("tenant", row.tenant),
        "description": _text(row.description),
        "assigned_object_type": "virtualization.vminterface",
        "assigned_object_id": Ref("vm-interface", (row.vm_name, row.interface)),
    }


def _read_primary_ips(path: Path) -> list[tuple[int, VmAddressRow]]:
    """The IPv4 address of each VM that has exactly one; a VM with several is left to people."""
    found: dict[str, list[tuple[int, VmAddressRow]]] = {}
    for line, row in read_rows(path, VmAddressRow):
        if ipaddress.ip_interface(row.address).version == 4:
            found.setdefault(row.vm_name, []).append((line, row))
    return [rows[0] for rows in found.values() if len(rows) == 1]


def _primary_ip4(row: VmAddressRow) -> dict[str, Value]:
    # NetBox takes only an address already assigned to one of the VM's own interfaces.
    return {"primary_ip4": Ref("ip-address", _ip_key(row.vrf, row.address))}


# --- wireless, config contexts and contacts ----------------------------------------------------


def _wireless_lan(data_dir: Path) -> Callable[[WirelessLanRow], dict[str, Value]]:
    """A wireless LAN names its VLAN; ``13_vlans.csv`` says which group and VID that is (the
    validator keeps VLAN names unique)."""
    vlan_of = {
        vlan.name: (vlan.group or "", str(vlan.vid))
        for _, vlan in read_rows(data_dir / VLANS, VlanRow)
    }

    def desired(row: WirelessLanRow) -> dict[str, Value]:
        vlan = None
        if row.vlan is not None:
            if row.vlan not in vlan_of:  # the validator reports this first
                raise LoadError(f"VLAN {row.vlan!r} is not in {VLANS}")
            vlan = Ref("vlan", vlan_of[row.vlan])
        return {
            "ssid": row.ssid,
            "status": row.status,
            "group": _ref("wlan-group", row.group),
            "vlan": vlan,
            "tenant": _ref("tenant", row.tenant),
            "auth_type": _text(row.auth_type),  # NetBox takes "" for "none", not null
            "auth_cipher": _text(row.auth_cipher),
        }

    return desired


def _read_config_contexts(path: Path) -> list[tuple[int, ConfigContextFile]]:
    """Every ``29_config_context_*.json`` file, in name order; ``path`` is the first."""
    paths = sorted(path.parent.glob(CONFIG_CONTEXTS))
    data = [json.loads(p.read_text(encoding="utf-8-sig")) for p in paths]
    return [(0, ConfigContextFile.model_validate(item)) for item in data]


def _config_context(row: ConfigContextFile) -> dict[str, Value]:
    # The data is managed whole: a key removed from the file is removed in NetBox.
    return {
        "name": row.name,
        "weight": row.weight,
        "description": _text(row.description),
        "is_active": row.is_active,
        "regions": [Ref("region", (region,)) for region in row.regions],
        "data": row.data,
    }


def _contact(row: ContactRow) -> dict[str, Value]:
    return {"name": row.name, "email": _text(row.email)}


# The dataset's object types, as NetBox names them, and the kind of Ref each one is.
CONTACT_OBJECTS = {"site": ("dcim.site", "site")}


def _contact_assignment_key(record: Record, key_of: KeyOf) -> Key:
    """(object type, object's key, contact, role)."""
    object_type = str(record["object_type"])
    kinds = {netbox_type: kind for netbox_type, kind in CONTACT_OBJECTS.values()}
    if object_type in kinds:
        target = key_of(kinds[object_type], record["object_id"])
    else:  # a contact on a device, circuit ...: never one of the dataset's rows
        target = (str(record["object_id"]),)
    role = record.get("role") or {}
    return (object_type, *target, str(record["contact"]["name"]), str(role.get("name", "")))


def _contact_assignment_row_key(row: ContactAssignmentRow) -> Key:
    object_type, _ = CONTACT_OBJECTS[row.object_type]
    return (object_type, row.object_name, row.contact, row.role)


def _contact_assignment(row: ContactAssignmentRow) -> dict[str, Value]:
    object_type, kind = CONTACT_OBJECTS[row.object_type]
    return {
        "object_type": object_type,
        "object_id": Ref(kind, (row.object_name,)),
        "contact": Ref("contact", (row.contact,)),
        "role": Ref("contact-role", (row.role,)),
        "priority": _text(row.priority),  # NetBox takes "" for "no priority", not null
    }


SPECS: tuple[Spec[Any], ...] = (
    Spec(
        file="*_site_groups.csv",
        model=SiteGroupRow,
        kind="site-group",
        endpoint="dcim.site-groups",
        row_key=_name_only,
        record_key=_by_name,
        desired=_nested("site-group"),
        parent=_parent,
    ),
    Spec(
        file="*_tenants.csv",
        model=TenantRow,
        kind="tenant",
        endpoint="tenancy.tenants",
        row_key=_name_only,
        record_key=_by_name,
        desired=_named,
    ),
    Spec(
        file=REGIONS,
        model=RegionRow,
        kind="region",
        endpoint="dcim.regions",
        row_key=_name_only,
        record_key=_by_name,
        desired=_nested("region"),
        parent=_parent,
    ),
    Spec(
        file=MANUFACTURERS,
        model=ManufacturerRow,
        kind="manufacturer",
        endpoint="dcim.manufacturers",
        row_key=_name_only,
        record_key=_by_name,
        desired=_named,
    ),
    Spec(
        file=DEVICE_ROLES,
        model=DeviceRoleRow,
        kind="device-role",
        endpoint="dcim.device-roles",
        row_key=_name_only,
        record_key=_by_name,
        desired=_coloured,
    ),
    Spec(
        file=PLATFORMS,
        model=PlatformRow,
        kind="platform",
        endpoint="dcim.platforms",
        row_key=_name_only,
        record_key=_by_name,
        desired=_platform,
    ),
    Spec(
        file=SITES,
        model=SiteRow,
        kind="site",
        endpoint="dcim.sites",
        row_key=_name_only,
        record_key=_by_name,
        desired=_site,
    ),
    Spec(
        file=VLAN_GROUPS,
        model=VlanGroupRow,
        kind="vlan-group",
        endpoint="ipam.vlan-groups",
        row_key=_name_only,
        record_key=_by_name,
        desired=_vlan_group,
    ),
    Spec(
        file=LOCATIONS,
        model=LocationRow,
        kind="location",
        endpoint="dcim.locations",
        row_key=lambda row: (row.site, row.name),
        record_key=_by_site_and_name,
        desired=_location,
        parent=lambda row: None if row.parent is None else (row.site, row.parent),
    ),
    Spec(
        file=RACK_ROLES,
        model=RackRoleRow,
        kind="rack-role",
        endpoint="dcim.rack-roles",
        row_key=_name_only,
        record_key=_by_name,
        desired=_coloured,
    ),
    Spec(
        file=RACK_TYPES,
        model=RackTypeRow,
        kind="rack-type",
        endpoint="dcim.rack-types",
        row_key=lambda row: (row.model,),
        record_key=lambda record, _: (str(record["model"]),),
        desired=_rack_type,
    ),
    Spec(
        file=RACKS,
        model=RackRow,
        kind="rack",
        endpoint="dcim.racks",
        row_key=lambda row: (row.site, row.name),
        record_key=_by_site_and_name,
        desired=_rack,
    ),
    Spec(
        file=PROVIDERS,
        model=ProviderRow,
        kind="provider",
        endpoint="circuits.providers",
        row_key=_name_only,
        record_key=_by_name,
        desired=_named,
    ),
    Spec(
        file=CIRCUIT_TYPES,
        model=CircuitTypeRow,
        kind="circuit-type",
        endpoint="circuits.circuit-types",
        row_key=_name_only,
        record_key=_by_name,
        desired=_named,
    ),
    Spec(
        file=PROVIDER_ACCOUNTS,
        model=ProviderAccountRow,
        kind="provider-account",
        endpoint="circuits.provider-accounts",
        row_key=lambda row: (row.provider, row.name),
        record_key=_by_provider,
        desired=_provider_account,
    ),
    Spec(
        file=PROVIDER_NETWORKS,
        model=ProviderNetworkRow,
        kind="provider-network",
        endpoint="circuits.provider-networks",
        row_key=lambda row: (row.provider, row.name),
        record_key=_by_provider,
        desired=_provider_network,
    ),
    Spec(
        file=CIRCUITS,
        model=CircuitRow,
        kind="circuit",
        endpoint="circuits.circuits",
        row_key=lambda row: (row.provider, row.cid),
        record_key=_circuit_key,
        desired=_circuit,
    ),
    Spec(
        file=VRFS,
        model=VrfRow,
        kind="vrf",
        endpoint="ipam.vrfs",
        row_key=_name_only,
        record_key=_by_name,
        desired=_vrf,
    ),
    Spec(
        file=IPAM_ROLES,
        model=IpamRoleRow,
        kind="ipam-role",
        endpoint="ipam.roles",
        row_key=_name_only,
        record_key=_by_name,
        desired=_ipam_role,
    ),
    Spec(
        file=VLANS,
        model=VlanRow,
        kind="vlan",
        endpoint="ipam.vlans",
        row_key=lambda row: (row.group or "", str(row.vid)),
        record_key=_vlan_key,
        desired=_vlan,
    ),
    # Container and site prefixes share NetBox's prefix endpoint but are separate files, so
    # each gets its own kind; nothing refers to a prefix by reference.
    Spec(
        file=CONTAINER_PREFIXES,
        model=PrefixRow,
        kind="container-prefix",
        endpoint="ipam.prefixes",
        row_key=lambda row: (row.vrf or "", row.prefix),
        record_key=_prefix_key,
        desired=_prefix,
    ),
    Spec(
        file=SITE_PREFIXES,
        model=SitePrefixRow,
        kind="site-prefix",
        endpoint="ipam.prefixes",
        row_key=lambda row: (row.vrf or "", row.prefix),
        record_key=_prefix_key,
        desired=_prefix,  # replaced by bind(), which knows each site's VLAN group
        bind=_site_prefix,
    ),
    Spec(
        file=DEVICE_TYPES,
        model=DeviceTypeFile,
        kind="device-type",
        endpoint="dcim.device-types",
        row_key=lambda row: (row.manufacturer, row.model),
        record_key=_device_type_key,
        desired=_device_type,
        read=_read_device_types,
        title="device types",
    ),
    _template_spec("console-ports", "dcim.console-port-templates", "console ports"),
    _template_spec("power-ports", "dcim.power-port-templates", "power ports"),
    _template_spec("power-outlets", "dcim.power-outlet-templates", "power outlets"),
    _template_spec("interfaces", "dcim.interface-templates", "interfaces"),
    _template_spec("module-bays", "dcim.module-bay-templates", "module bays"),
    _device_spec(RACKED_DEVICES, DeviceWithPlatformRow),
    _device_spec(HOSTS, DeviceRow),
    Spec(
        file=POWER_PANELS,
        model=PowerPanelRow,
        kind="power-panel",
        endpoint="dcim.power-panels",
        row_key=lambda row: (row.site, row.name),
        record_key=_by_site_and_name,
        desired=_power_panel,
    ),
    Spec(
        file=POWER_FEEDS,
        model=PowerFeedRow,
        kind="power-feed",
        endpoint="dcim.power-feeds",
        row_key=lambda row: (row.site, row.power_panel, row.name),
        record_key=_power_feed_key,
        desired=_power_feed,
    ),
    _device_spec(PDUS, PduRow),
    Spec(
        file=PORT_CHANNELS,
        model=PortChannelRow,
        kind="interface",
        endpoint="dcim.interfaces",
        row_key=lambda row: (row.device, row.name),
        record_key=_interface_key,
        desired=_interface,
    ),
    Spec(
        file=CABLES,
        model=CableRow,
        kind="cable",
        endpoint="dcim.cables",
        row_key=_cable_row_key,
        record_key=_cable_key,
        desired=_cable,
        create_only=_cable_ends,
    ),
    Spec(
        file=CLUSTER_TYPES,
        model=ClusterTypeRow,
        kind="cluster-type",
        endpoint="virtualization.cluster-types",
        row_key=_name_only,
        record_key=_by_name,
        desired=_named,
    ),
    Spec(
        file=CLUSTERS,
        model=ClusterRow,
        kind="cluster",
        endpoint="virtualization.clusters",
        row_key=_name_only,
        record_key=_by_name,
        desired=_cluster,
    ),
    Spec(
        file=CLUSTER_HOSTS,
        model=ClusterHostRow,
        kind="device",
        endpoint="dcim.devices",
        row_key=lambda row: (row.device_name,),
        record_key=_device_key,
        desired=_cluster_host,
        update_only=True,
    ),
    Spec(
        file=VIRTUAL_MACHINES,
        model=VirtualMachineRow,
        kind="virtual-machine",
        endpoint="virtualization.virtual-machines",
        row_key=_name_only,
        record_key=_by_name,
        desired=_virtual_machine,
    ),
    Spec(
        file=VM_ADDRESSES,
        model=VmAddressRow,
        kind="vm-interface",
        endpoint="virtualization.interfaces",
        row_key=lambda row: (row.vm_name, row.interface),
        record_key=_vm_interface_key,
        desired=_vm_interface,
        read=_read_vm_interfaces,
        title="VM interfaces",
    ),
    Spec(
        file=VM_ADDRESSES,
        model=VmAddressRow,
        kind="ip-address",
        endpoint="ipam.ip-addresses",
        row_key=lambda row: _ip_key(row.vrf, row.address),
        record_key=_ip_address_key,
        desired=_ip_address,
        title="IP addresses",
    ),
    Spec(
        file=VM_ADDRESSES,
        model=VmAddressRow,
        kind="virtual-machine",
        endpoint="virtualization.virtual-machines",
        row_key=lambda row: (row.vm_name,),
        record_key=_by_name,
        desired=_primary_ip4,
        read=_read_primary_ips,
        title="primary IPv4",
        update_only=True,
    ),
    Spec(
        file=WLAN_GROUPS,
        model=WirelessLanGroupRow,
        kind="wlan-group",
        endpoint="wireless.wireless-lan-groups",
        row_key=_name_only,
        record_key=_by_name,
        desired=_named,
    ),
    Spec(
        file=WIRELESS_LANS,
        model=WirelessLanRow,
        kind="wireless-lan",
        endpoint="wireless.wireless-lans",
        row_key=lambda row: (row.ssid,),
        record_key=lambda record, _: (str(record["ssid"]),),
        desired=lambda row: {},  # replaced by bind(), which knows each VLAN's group and VID
        bind=_wireless_lan,
    ),
    Spec(
        file=CONFIG_CONTEXTS,
        model=ConfigContextFile,
        kind="config-context",
        endpoint="extras.config-contexts",
        row_key=_name_only,
        record_key=_by_name,
        desired=_config_context,
        read=_read_config_contexts,
    ),
    Spec(
        file=CONTACT_ROLES,
        model=ContactRoleRow,
        kind="contact-role",
        endpoint="tenancy.contact-roles",
        row_key=_name_only,
        record_key=_by_name,
        desired=_named,
    ),
    Spec(
        file=CONTACTS,
        model=ContactRow,
        kind="contact",
        endpoint="tenancy.contacts",
        row_key=_name_only,
        record_key=_by_name,
        desired=_contact,
    ),
    Spec(
        file=CONTACT_ASSIGNMENTS,
        model=ContactAssignmentRow,
        kind="contact-assignment",
        endpoint="tenancy.contact-assignments",
        row_key=_contact_assignment_row_key,
        record_key=_contact_assignment_key,
        desired=_contact_assignment,
    ),
)

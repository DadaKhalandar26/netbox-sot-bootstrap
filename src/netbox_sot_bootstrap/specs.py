"""Which data file loads into which NetBox endpoint, and how its columns map to API fields.

``SPECS`` is in load order. It covers ``00_`` → ``15_`` so far (organisation, sites, locations,
racks, circuits and IPAM); later files are added the same way.

Natural keys follow the validator's uniqueness rules: most objects by name; locations and racks
by site and name; provider accounts and networks by provider and name; circuits by provider and
circuit ID; VLANs by group and VID; prefixes by VRF and network; rack types by model.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from netbox_sot_bootstrap.engine import Key, LoadError, Ref, Spec, Value, read_rows
from netbox_sot_bootstrap.models import (
    CircuitRow,
    CircuitTypeRow,
    DeviceRoleRow,
    IpamRoleRow,
    LocationRow,
    ManufacturerRow,
    PlatformRow,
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
    VlanGroupRow,
    VlanRow,
    VrfRow,
)
from netbox_sot_bootstrap.netbox import Record
from netbox_sot_bootstrap.validate import (
    CIRCUIT_TYPES,
    CIRCUITS,
    CONTAINER_PREFIXES,
    DEVICE_ROLES,
    IPAM_ROLES,
    LOCATIONS,
    MANUFACTURERS,
    PLATFORMS,
    PROVIDER_ACCOUNTS,
    PROVIDER_NETWORKS,
    PROVIDERS,
    RACK_ROLES,
    RACK_TYPES,
    RACKS,
    REGIONS,
    SITE_PREFIXES,
    SITES,
    VLAN_GROUPS,
    VLANS,
    VRFS,
)


def _text(value: str | None) -> str:
    """NetBox stores a blank text field as ``""``, never null."""
    return value or ""


def _ref(kind: str, *key: str | None) -> Ref | None:
    """A reference, or ``None`` (an empty cell) if any part of the key is missing."""
    parts = [part for part in key if part is not None]
    return Ref(kind, tuple(parts)) if len(parts) == len(key) else None


def _by_name(record: Record) -> Key:
    return (str(record["name"]),)


def _by_site_and_name(record: Record) -> Key:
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


def _by_provider(record: Record, field: str = "name") -> Key:
    return (str(record["provider"]["name"]), str(record[field] or ""))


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


def _vlan_key(record: Record) -> Key:
    group = record.get("group")
    return (str(group["name"]) if group else "", str(record["vid"]))


def _prefix_key(record: Record) -> Key:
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
        record_key=lambda record: (str(record["model"]),),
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
        record_key=lambda record: _by_provider(record, "cid"),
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
)

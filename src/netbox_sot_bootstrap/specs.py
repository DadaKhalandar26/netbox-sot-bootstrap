"""Which data file loads into which NetBox endpoint, and how its columns map to API fields.

``SPECS`` is in load order. It covers ``00_`` → ``08_`` so far (organisation, sites, locations
and racks); later files are added the same way.

Natural keys follow the validator's uniqueness rules: most objects by name, locations and racks
by site and name (their names only need to be unique per site), rack types by model.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from netbox_sot_bootstrap.engine import Key, Ref, Spec, Value
from netbox_sot_bootstrap.models import (
    DeviceRoleRow,
    LocationRow,
    ManufacturerRow,
    PlatformRow,
    RackRoleRow,
    RackRow,
    RackTypeRow,
    RegionRow,
    SiteGroupRow,
    SiteRow,
    TenantRow,
    VlanGroupRow,
)
from netbox_sot_bootstrap.netbox import Record
from netbox_sot_bootstrap.validate import (
    DEVICE_ROLES,
    LOCATIONS,
    MANUFACTURERS,
    PLATFORMS,
    RACK_ROLES,
    RACK_TYPES,
    RACKS,
    REGIONS,
    SITES,
    VLAN_GROUPS,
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
)

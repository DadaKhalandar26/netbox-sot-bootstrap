"""Row schemas: what one CSV row must look like on its own.

These models only check a single row (required cells, slug format, allowed status values,
NetBox field lengths). Checks that need other rows or other files, such as "does this parent
exist?", live in :mod:`netbox_sot_bootstrap.validate`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

SLUG_PATTERN = r"^[-a-z0-9_]+$"
COLOR_PATTERN = r"^[0-9a-f]{6}$"  # NetBox stores colours as 6 lowercase hex digits, no '#'

# Lengths match NetBox's model fields, so a row that passes here will not be truncated or
# rejected by the API later.
Name = Annotated[str, StringConstraints(min_length=1, max_length=100)]
Slug = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=SLUG_PATTERN)]
Description = Annotated[str, StringConstraints(max_length=200)]
Color = Annotated[str, StringConstraints(pattern=COLOR_PATTERN)]

# NetBox's choices for site and location status. The data must say it explicitly: no defaults.
Status = Literal["planned", "staging", "active", "decommissioning", "retired"]

# Racks have their own status list in NetBox: "staging" and "retired" are not rack statuses.
RackStatus = Literal["reserved", "available", "planned", "active", "deprecated"]
RackFormFactor = Literal[
    "2-post-frame",
    "4-post-frame",
    "4-post-cabinet",
    "wall-frame",
    "wall-frame-vertical",
    "wall-cabinet",
    "wall-cabinet-vertical",
]
RackWidth = Literal[10, 19, 21, 23]  # inches
RackHeight = Annotated[int, Field(ge=1, le=100)]  # rack units; NetBox's maximum is 100

# Circuits have their own status list in NetBox too.
CircuitStatus = Literal[
    "planned", "provisioning", "active", "offline", "deprovisioning", "decommissioned"
]
CommitRate = Annotated[int, Field(ge=1, le=2_147_483_647)]  # kbps; NetBox stores a 32-bit int


class Row(BaseModel):
    """Base for every row model: blank cells mean "not set"."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    @field_validator("*", mode="before")
    @classmethod
    def blank_is_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class TenantRow(Row):
    # Tenant groups are not modelled yet; the dataset does not use them.
    name: Name
    slug: Slug
    description: Description | None = None


class SiteGroupRow(Row):
    name: Name
    slug: Slug
    parent: Name | None = None
    description: Description | None = None


class RegionRow(Row):
    name: Name
    slug: Slug
    parent: Name | None = None
    description: Description | None = None


class SiteRow(Row):
    name: Name
    slug: Slug
    status: Status
    region: Name | None = None
    group: Name | None = None
    tenant: Name | None = None
    description: Description | None = None


class LocationRow(Row):
    name: Name
    site: Name
    slug: Slug
    status: Status
    parent: Name | None = None
    tenant: Name | None = None
    description: Description | None = None


class ManufacturerRow(Row):
    name: Name
    slug: Slug
    description: Description | None = None


class RackRoleRow(Row):
    name: Name
    slug: Slug
    color: Color
    description: Description | None = None


class RackTypeRow(Row):
    manufacturer: Name
    model: Name
    slug: Slug
    form_factor: RackFormFactor
    width: RackWidth
    u_height: RackHeight
    description: Description | None = None

    @field_validator("width", mode="before")
    @classmethod
    def width_as_number(cls, value: Any) -> Any:
        # CSV cells are text, and Literal[19] does not match the string "19".
        if isinstance(value, str) and value.strip().isdigit():
            return int(value)
        return value


class RackRow(Row):
    # A rack has no slug in NetBox. Location, tenant, role and type are optional there too.
    name: Name
    site: Name
    status: RackStatus
    location: Name | None = None
    tenant: Name | None = None
    role: Name | None = None
    rack_type: Name | None = None


class ProviderRow(Row):
    name: Name
    slug: Slug
    description: Description | None = None


class CircuitTypeRow(Row):
    name: Name
    slug: Slug
    description: Description | None = None


class ProviderAccountRow(Row):
    # NetBox lets an account have no name, but circuits point at accounts by name, so the
    # dataset requires one.
    name: Name
    account: Name
    provider: Name
    description: Description | None = None


class ProviderNetworkRow(Row):
    name: Name
    provider: Name
    description: Description | None = None


class CircuitRow(Row):
    cid: Name  # the circuit ID, as the provider knows it
    provider: Name
    type: Name
    status: CircuitStatus
    provider_account: Name | None = None
    commit_rate: CommitRate | None = None

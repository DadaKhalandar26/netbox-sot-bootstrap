"""Row schemas: what one CSV row must look like on its own.

These models only check a single row (required cells, slug format, allowed status values,
NetBox field lengths). Checks that need other rows or other files, such as "does this parent
exist?", live in :mod:`netbox_sot_bootstrap.validate`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

SLUG_PATTERN = r"^[-a-z0-9_]+$"

# Lengths match NetBox's model fields, so a row that passes here will not be truncated or
# rejected by the API later.
Name = Annotated[str, StringConstraints(min_length=1, max_length=100)]
Slug = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=SLUG_PATTERN)]
Description = Annotated[str, StringConstraints(max_length=200)]

# NetBox's choices for site and location status. The data must say it explicitly: no defaults.
Status = Literal["planned", "staging", "active", "decommissioning", "retired"]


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

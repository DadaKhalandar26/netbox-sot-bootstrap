"""Row schemas: what one CSV row must look like on its own.

These models only check a single row (required cells, slug format, allowed status values,
NetBox field lengths). Checks that need other rows or other files, such as "does this parent
exist?", live in :mod:`netbox_sot_bootstrap.validate`.
"""

from __future__ import annotations

import ipaddress
import re
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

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

# IPAM. VLAN names are shorter than other names in NetBox.
VlanName = Annotated[str, StringConstraints(min_length=1, max_length=64)]
VlanId = Annotated[int, Field(ge=1, le=4094)]
VlanStatus = Literal["active", "reserved", "deprecated"]
PrefixStatus = Literal["container", "active", "reserved", "deprecated"]
RouteDistinguisher = Annotated[str, StringConstraints(min_length=1, max_length=21)]
Weight = Annotated[int, Field(ge=0, le=32767)]


def _check_network(value: str) -> str:
    """A network in CIDR form with no host bits set, such as ``10.1.1.0/24``."""
    if "/" not in value:
        # ipaddress would quietly read "10.1.1.0" as a /32.
        raise ValueError("needs a prefix length, such as 10.1.1.0/24")
    try:
        ipaddress.ip_network(value)
    except ValueError:
        try:
            network = ipaddress.ip_network(value, strict=False)
        except ValueError:
            raise ValueError("is not an IP network such as 10.1.1.0/24") from None
        raise ValueError(f"has host bits set; the network is {network}") from None
    return value


Network = Annotated[str, AfterValidator(_check_network)]


def _check_address(value: str) -> str:
    """An IP address with its prefix length, such as ``10.1.1.11/24``."""
    if "/" not in value:
        raise ValueError("needs a prefix length, such as 10.1.1.11/24")
    try:
        ipaddress.ip_interface(value)
    except ValueError:
        raise ValueError("is not an IP address such as 10.1.1.11/24") from None
    return value


Address = Annotated[str, AfterValidator(_check_address)]
IpStatus = Literal["active", "reserved", "deprecated", "dhcp", "slaac"]

# Wireless.
Ssid = Annotated[str, StringConstraints(min_length=1, max_length=32)]  # 802.11 caps SSIDs at 32
WirelessLanStatus = Literal["active", "reserved", "disabled", "deprecated"]
WirelessAuthType = Literal["open", "wep", "wpa-personal", "wpa-enterprise"]
WirelessCipher = Literal["auto", "tkip", "aes"]


# Contacts.
def _check_email(value: str) -> str:
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value) is None:
        raise ValueError("is not an email address such as name@corp.example")
    return value


Email = Annotated[str, StringConstraints(max_length=254), AfterValidator(_check_email)]
ContactPriority = Literal["primary", "secondary", "tertiary", "inactive"]
# Only sites have contacts so far; NetBox allows many more object types.
ContactObjectType = Literal["site"]

# Virtualization. NetBox stores memory and disk in MB; vCPUs may be fractional.
ClusterStatus = Literal["planned", "staging", "active", "decommissioning", "offline"]
VCpus = Annotated[Decimal, Field(ge=Decimal("0.01"), max_digits=6, decimal_places=2)]
Megabytes = Annotated[int, Field(ge=0, le=2_147_483_647)]

# Devices. Device and interface names are capped at 64 characters in NetBox.
DeviceName = Annotated[str, StringConstraints(min_length=1, max_length=64)]
DeviceStatus = Literal[
    "offline", "active", "planned", "staged", "failed", "inventory", "decommissioning"
]
RackFace = Literal["front", "rear"]
RackUnit = Annotated[int, Field(ge=1, le=100)]  # the lowest unit a device occupies
DeviceHeight = Annotated[float, Field(ge=0, le=100, multiple_of=0.5)]  # 0 = not rack-mounted

# Power feeds. NetBox stores these as small integers; a voltage of 0 is refused, and only a
# DC feed may have a negative one (checked in validate.py, which knows the supply column).
PowerFeedStatus = Literal["offline", "active", "planned", "failed"]
PowerFeedType = Literal["primary", "redundant"]
PowerSupply = Literal["ac", "dc"]
PowerPhase = Literal["single-phase", "three-phase"]


def _not_zero(value: int) -> int:
    if value == 0:
        raise ValueError("must not be 0")
    return value


Voltage = Annotated[int, Field(ge=-32768, le=32767), AfterValidator(_not_zero)]
Amperage = Annotated[int, Field(ge=1, le=32767)]
Utilization = Annotated[int, Field(ge=1, le=100)]  # percent of the feed's capacity

# Interfaces and cables. NetBox's interface types (1000base-t, 25gbase-x-sfp28, lag, ...) are a
# long, version-dependent list, so only their shape is checked here.
INTERFACE_TYPE_PATTERN = r"^[-a-z0-9_.]+$"  # dots for wireless types such as ieee802.11ax
InterfaceType = Annotated[
    str, StringConstraints(min_length=1, max_length=50, pattern=INTERFACE_TYPE_PATTERN)
]
LAG = "lag"  # the interface type of a port channel
# Only interfaces are cabled so far; power, console and front/rear ports come when the
# dataset uses them.
TerminationType = Literal["dcim.interface"]
CableStatus = Literal["connected", "planned", "decommissioning"]
CableType = Literal[
    "cat3", "cat5", "cat5e", "cat6", "cat6a", "cat7", "cat7a", "cat8",
    "dac-active", "dac-passive", "mrj21-trunk", "coaxial",
    "mmf", "mmf-om1", "mmf-om2", "mmf-om3", "mmf-om4", "mmf-om5",
    "smf", "smf-os1", "smf-os2", "aoc", "power", "usb",
]  # fmt: skip
FIBRE_CABLES = frozenset({"mmf", "smf", "aoc"})  # prefixes: mmf-om4, smf-os2, ...
LengthUnit = Literal["km", "m", "cm", "mi", "ft", "in"]
CableLength = Annotated[Decimal, Field(gt=0, max_digits=8, decimal_places=2)]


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


class VrfRow(Row):
    name: Name
    rd: RouteDistinguisher | None = None  # route distinguisher, such as 65000:1
    description: Description | None = None


class IpamRoleRow(Row):
    # One NetBox object ("Prefix & VLAN role") serves both VLANs and prefixes.
    name: Name
    slug: Slug
    weight: Weight
    description: Description | None = None


class VlanGroupRow(Row):
    name: Name
    slug: Slug
    site: Name | None = None  # the group's scope; a site's VLANs are found through it
    description: Description | None = None


class VlanRow(Row):
    name: VlanName
    vid: VlanId
    status: VlanStatus
    group: Name | None = None
    role: Name | None = None
    description: Description | None = None


class PrefixRow(Row):
    prefix: Network
    status: PrefixStatus
    vrf: Name | None = None  # blank means the global table
    description: Description | None = None


class SitePrefixRow(PrefixRow):
    site: Name | None = None
    vlan: VlanId | None = None  # a VID in the site's VLAN group, not a VLAN name


class DeviceRoleRow(Row):
    name: Name
    slug: Slug
    color: Color
    description: Description | None = None


class PlatformRow(Row):
    name: Name
    slug: Slug
    manufacturer: Name | None = None
    description: Description | None = None


class PduRow(Row):
    """A 0U PDU on a rack's side rails: it has a rack face but no unit position.

    The other device files extend this with ``position`` (and ``platform``).
    """

    # Cables and port channels point at devices by name, so the dataset requires one.
    name: DeviceName
    role: Name
    device_type: Name  # the device type's model, made by `manufacturer`
    manufacturer: Name
    site: Name
    status: DeviceStatus
    location: Name | None = None
    rack: Name | None = None
    face: RackFace | None = None
    tenant: Name | None = None
    description: Description | None = None


class DeviceRow(PduRow):
    position: RackUnit | None = None


class DeviceWithPlatformRow(DeviceRow):
    platform: Name | None = None


class PowerPanelRow(Row):
    name: Name
    site: Name
    location: Name | None = None
    description: Description | None = None


class PowerFeedRow(Row):
    # NetBox finds a feed's site through its panel; the dataset names the site (and location)
    # so the panel and rack can be looked up by name, which is unique per site.
    name: Name
    site: Name
    power_panel: Name
    status: PowerFeedStatus
    type: PowerFeedType
    supply: PowerSupply
    phase: PowerPhase
    voltage: Voltage
    amperage: Amperage
    max_utilization: Utilization
    location: Name | None = None
    rack: Name | None = None
    description: Description | None = None


class PortChannelRow(Row):
    """A LAG (``type`` lag), or a physical interface of the device's type joining one."""

    device: DeviceName
    name: DeviceName
    type: InterfaceType
    lag_name: DeviceName | None = None  # the LAG this interface is a member of
    description: Description | None = None


class CableRow(Row):
    side_a_device: DeviceName
    side_a_type: TerminationType
    side_a_name: DeviceName
    side_b_device: DeviceName
    side_b_type: TerminationType
    side_b_name: DeviceName
    status: CableStatus
    type: CableType | None = None
    color: Color | None = None
    length: CableLength | None = None
    length_unit: LengthUnit | None = None
    description: Description | None = None


class ClusterTypeRow(Row):
    name: Name
    slug: Slug
    description: Description | None = None


class ClusterRow(Row):
    name: Name
    type: Name
    status: ClusterStatus
    site: Name | None = None  # the cluster's scope; its hosts and VMs must be at this site
    description: Description | None = None


class ClusterHostRow(Row):
    """A device (hypervisor host) that belongs to a cluster."""

    device_name: DeviceName
    cluster_name: Name


class VirtualMachineRow(Row):
    # NetBox needs a site or a cluster; the dataset gives both, so both are required here.
    name: DeviceName
    site: Name
    cluster: Name
    platform: Name | None = None
    vcpus: VCpus | None = None
    memory: Megabytes | None = None
    disk: Megabytes | None = None
    tenant: Name | None = None
    description: Description | None = None


class WirelessLanGroupRow(Row):
    # NetBox lets WLAN groups nest; the dataset does not use that, so there is no parent column.
    name: Name
    slug: Slug
    description: Description | None = None


class WirelessLanRow(Row):
    ssid: Ssid
    status: WirelessLanStatus
    group: Name | None = None
    vlan: VlanName | None = None  # found by name, which must be unique across VLAN groups
    tenant: Name | None = None
    auth_type: WirelessAuthType | None = None
    auth_cipher: WirelessCipher | None = None


class ContactRoleRow(Row):
    name: Name
    slug: Slug
    description: Description | None = None


class ContactRow(Row):
    # Assignments point at contacts by name, so names must be unique (checked in validate.py).
    name: Name
    email: Email | None = None


class ContactAssignmentRow(Row):
    object_type: ContactObjectType
    object_name: Name
    contact: Name
    role: Name
    priority: ContactPriority | None = None


class VmAddressRow(Row):
    """An IP address on a VM interface. The interface is created by name if it is missing."""

    vm_name: DeviceName
    interface: DeviceName
    address: Address
    status: IpStatus
    vrf: Name | None = None  # blank means the global table
    tenant: Name | None = None
    description: Description | None = None


# --- device types: YAML files in the NetBox devicetype-library format -------------------------


class InterfaceTemplate(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    name: DeviceName
    type: InterfaceType


class DeviceTypeFile(BaseModel):
    """One ``data/device_types/<manufacturer>/<model>.yaml`` file.

    Only the fields the dataset relies on are modelled; the library's other keys (console
    ports, power ports, images, ...) are allowed and ignored here.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    manufacturer: Name
    model: Name
    slug: Slug
    u_height: DeviceHeight
    part_number: Annotated[str, StringConstraints(max_length=50)] | None = None
    is_full_depth: bool = True  # NetBox's default: the device blocks both rack faces
    interfaces: list[InterfaceTemplate] = Field(default_factory=list)
    # Passed to NetBox as they are; NetBox checks the choices when the loader sends them.
    airflow: str | None = None
    weight: float | None = None
    weight_unit: str | None = None
    description: str | None = None
    comments: str | None = None


class ComponentTemplate(BaseModel):
    """One component of a device type (an interface, console port, power port, power outlet
    or module bay), flattened with its device type's manufacturer and model for the loader.

    Only the fields the library files use are modelled; each component kind uses some of them.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    manufacturer: Name
    model: Name
    name: DeviceName
    type: str | None = None
    label: str | None = None
    description: str | None = None
    mgmt_only: bool | None = None  # interfaces
    poe_mode: str | None = None
    poe_type: str | None = None
    maximum_draw: int | None = None  # power ports, in watts
    allocated_draw: int | None = None
    power_port: str | None = None  # power outlets: the power port feeding this outlet
    feed_leg: str | None = None
    position: str | None = None  # module bays

    @field_validator("position", mode="before")
    @classmethod
    def position_as_text(cls, value: Any) -> Any:
        # YAML reads an unquoted 0 as a number; NetBox stores a module bay position as text.
        return str(value) if isinstance(value, int | float) else value


# --- config contexts: one JSON file per context, in NetBox's own shape ------------------------


class ConfigContextFile(BaseModel):
    """One ``data/29_config_context_<name>.json`` file.

    Unknown keys are refused, so a typo such as ``region`` is caught instead of silently
    applying the context to every device. Only region assignment is used so far.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Name
    weight: Weight
    data: dict[str, Any]
    description: Description | None = None
    is_active: bool = True
    regions: list[Name] = Field(default_factory=list)

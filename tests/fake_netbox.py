"""An in-memory stand-in for NetBox's REST API, shaped like the real responses.

It stores what the loader sends and answers the way NetBox does: a foreign key comes back as a
nested object (``{"id", "name", "display", ...}``), a choice as ``{"value", "label"}``, and every
object carries extra keys the loader does not manage. It refuses a reference to an ID that does
not exist, which is how a wrong load order would fail against a real NetBox.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from netbox_sot_bootstrap.netbox import NetBoxError, Record

# field -> the endpoint it points at, for every endpoint; "parent" is the object's own endpoint
FOREIGN_KEYS: dict[str, str] = {
    "region": "dcim.regions",
    "tenant": "tenancy.tenants",
    "manufacturer": "dcim.manufacturers",
    "site": "dcim.sites",
    "location": "dcim.locations",
    "rack_type": "dcim.rack-types",
    "provider": "circuits.providers",
    "provider_account": "circuits.provider-accounts",
    "vrf": "ipam.vrfs",
    "vlan": "ipam.vlans",
    "rack": "dcim.racks",
    "platform": "dcim.platforms",
    "device_type": "dcim.device-types",
    "power_panel": "dcim.power-panels",
    "power_port": "dcim.power-port-templates",
    "device": "dcim.devices",
    "lag": "dcim.interfaces",
    "cluster": "virtualization.clusters",
    "virtual_machine": "virtualization.virtual-machines",
    "primary_ip4": "ipam.ip-addresses",
    "contact": "tenancy.contacts",
    "regions": "dcim.regions",  # a list of IDs (config contexts)
}
# fields whose target depends on the endpoint, as in NetBox ("group" of a site vs of a VLAN)
FOREIGN_KEYS_BY_ENDPOINT: dict[str, dict[str, str]] = {
    "dcim.sites": {"group": "dcim.site-groups"},
    "dcim.racks": {"role": "dcim.rack-roles"},
    "ipam.vlans": {"group": "ipam.vlan-groups", "role": "ipam.roles"},
    "circuits.circuits": {"type": "circuits.circuit-types"},
    "dcim.devices": {"role": "dcim.device-roles"},
    "virtualization.clusters": {"type": "virtualization.cluster-types"},
    "wireless.wireless-lans": {"group": "wireless.wireless-lan-groups"},
    "tenancy.contact-assignments": {"role": "tenancy.contact-roles"},
}
CHOICES = frozenset(
    {"status", "form_factor", "width", "face", "type", "supply", "phase", "feed_leg"}
    | {"poe_mode", "poe_type", "airflow", "weight_unit", "length_unit"}
    | {"auth_type", "auth_cipher", "priority"}
)
# A generic reference (``*_type`` + ``*_id``): the endpoint each object type lives at.
OBJECT_TYPES = {
    "dcim.site": "dcim.sites",
    "virtualization.vminterface": "virtualization.interfaces",
}


def target_of(endpoint: str, field: str) -> str | None:
    """The endpoint a field of ``endpoint`` points at, or None if it is not a reference."""
    if field == "parent":
        return endpoint
    return FOREIGN_KEYS_BY_ENDPOINT.get(endpoint, {}).get(field) or FOREIGN_KEYS.get(field)


class FakeNetBox:
    def __init__(self) -> None:
        self.tables: dict[str, dict[int, Record]] = defaultdict(dict)
        self.calls: list[tuple[str, str, int]] = []  # (method, endpoint, objects sent)
        self.sent: list[tuple[str, str, list[Record]]] = []  # (method, endpoint, payloads)
        self.fail_on: str | None = None  # an endpoint whose writes are refused
        self._next_id = 1

    # --- the Api protocol --------------------------------------------------------------------

    def fetch_all(self, endpoint: str) -> list[Record]:
        self.calls.append(("fetch_all", endpoint, 0))
        return [self._render(endpoint, stored) for stored in self.tables[endpoint].values()]

    def create(self, endpoint: str, payloads: list[Record]) -> list[Record]:
        self._write("create", endpoint, payloads)
        made = []
        for payload in payloads:
            stored = self._clean(endpoint, payload)
            stored["id"] = self._next_id
            self._next_id += 1
            self.tables[endpoint][stored["id"]] = stored
            if endpoint == "dcim.devices":
                self._instantiate_interfaces(stored)
            made.append(self._render(endpoint, stored))
        return made

    def update(self, endpoint: str, payloads: list[Record]) -> list[Record]:
        self._write("update", endpoint, payloads)
        done = []
        for payload in payloads:
            stored = self.tables[endpoint][payload["id"]]
            stored.update(self._clean(endpoint, payload))
            done.append(self._render(endpoint, stored))
        return done

    # --- helpers for tests -------------------------------------------------------------------

    @property
    def writes(self) -> int:
        return sum(1 for method, _, _ in self.calls if method != "fetch_all")

    def add(self, endpoint: str, **fields: Any) -> Record:
        """Put an object straight into NetBox, as if someone had created it by hand."""
        stored = {"description": "", **fields, "id": self._next_id}
        self._next_id += 1
        self.tables[endpoint][stored["id"]] = stored
        return stored

    def find(self, endpoint: str, **match: Any) -> Record:
        hits = [s for s in self.tables[endpoint].values() if match.items() <= s.items()]
        assert len(hits) == 1, f"expected one {endpoint} matching {match}, found {len(hits)}"
        return hits[0]

    # --- internals ---------------------------------------------------------------------------

    def _write(self, method: str, endpoint: str, payloads: list[Record]) -> None:
        self.calls.append((method, endpoint, len(payloads)))
        self.sent.append((method, endpoint, [dict(p) for p in payloads]))
        if endpoint == self.fail_on:
            raise NetBoxError(f"could not {method} in {endpoint}: HTTP 400: refused by the fake")

    def _instantiate_interfaces(self, device: Record) -> None:
        """What NetBox does for a new device: one interface per template of its type."""
        templates = self.tables["dcim.interface-templates"].values()
        for template in [t for t in templates if t.get("device_type") == device["device_type"]]:
            interface = {"device": device["id"], "name": template["name"], "description": ""}
            interface.update(type=template["type"], id=self._next_id)
            self._next_id += 1
            self.tables["dcim.interfaces"][interface["id"]] = interface

    def _check_cable_ends(self, payload: Record) -> None:
        cabled = {
            end["object_id"]
            for cable in self.tables["dcim.cables"].values()
            for end in cable["a_terminations"] + cable["b_terminations"]
        }
        for end in payload.get("a_terminations", []) + payload.get("b_terminations", []):
            if end["object_id"] not in self.tables["dcim.interfaces"]:
                raise NetBoxError(f"interface {end['object_id']} does not exist")
            if end["object_id"] in cabled:
                raise NetBoxError(f"interface {end['object_id']} already has a cable")

    def _check_generic(self, payload: Record) -> None:
        """An IP's assigned object, a contact assignment's object: the pair must exist."""
        for prefix in ("assigned_object", "object"):
            endpoint = OBJECT_TYPES.get(payload.get(f"{prefix}_type"))
            target = payload.get(f"{prefix}_id")
            if endpoint is not None and target not in self.tables[endpoint]:
                raise NetBoxError(f"{prefix}_id: {endpoint} {target} does not exist")

    def _check_primary_ip(self, payload: Record) -> None:
        """NetBox: a VM's primary IP must be assigned to one of that VM's interfaces."""
        address = self.tables["ipam.ip-addresses"].get(payload["primary_ip4"]) or {}
        interface = self.tables["virtualization.interfaces"].get(address.get("assigned_object_id"))
        if interface is None or interface["virtual_machine"] != payload.get("id"):
            raise NetBoxError(
                f"primary_ip4: IP {payload['primary_ip4']} is not assigned to this virtual machine"
            )

    def _clean(self, endpoint: str, payload: Record) -> Record:
        if endpoint == "dcim.cables" and "id" not in payload:
            self._check_cable_ends(payload)
        self._check_generic(payload)
        if endpoint == "virtualization.virtual-machines" and payload.get("primary_ip4"):
            self._check_primary_ip(payload)
        stored = {k: v for k, v in payload.items() if k not in {"changelog_message", "id"}}
        for name, value in stored.items():
            target = target_of(endpoint, name)
            for item in value if isinstance(value, list) else [value]:
                if target is not None and item is not None and item not in self.tables[target]:
                    raise NetBoxError(f"{name}: related object {item} does not exist")
        return stored

    def _nested(self, endpoint: str, object_id: int) -> Record:
        target = self.tables[endpoint][object_id]
        label = target.get("name") or target.get("model") or target.get("address")
        return {"id": object_id, "name": label, "display": label}

    def _render(self, endpoint: str, stored: Record) -> Record:
        out: Record = {
            "url": f"http://netbox.fake/api/{endpoint.replace('.', '/')}/{stored['id']}/",
            "custom_fields": {},
            "tags": [],
        }
        for name, value in stored.items():
            target_endpoint = target_of(endpoint, name)
            if target_endpoint is not None and isinstance(value, list):
                out[name] = [self._nested(target_endpoint, item) for item in value]
            elif target_endpoint is not None and value is not None:
                out[name] = self._nested(target_endpoint, value)
            elif name in CHOICES:
                # NetBox returns a blank choice (a device with no face) as null.
                out[name] = {"value": value, "label": str(value).title()} if value else None
            else:
                out[name] = value
        return out

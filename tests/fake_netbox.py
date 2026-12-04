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

# field -> the endpoint it points at; None means the object's own endpoint (a tree parent)
FOREIGN_KEYS: dict[str, str | None] = {
    "parent": None,
    "region": "dcim.regions",
    "group": "dcim.site-groups",
    "tenant": "tenancy.tenants",
    "manufacturer": "dcim.manufacturers",
    "site": "dcim.sites",
    "location": "dcim.locations",
    "role": "dcim.rack-roles",
    "rack_type": "dcim.rack-types",
}
CHOICES = frozenset({"status", "form_factor", "width"})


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

    def _clean(self, endpoint: str, payload: Record) -> Record:
        stored = {k: v for k, v in payload.items() if k not in {"changelog_message", "id"}}
        for name, value in stored.items():
            if name in FOREIGN_KEYS and value is not None:
                target = FOREIGN_KEYS[name] or endpoint
                if value not in self.tables[target]:
                    raise NetBoxError(f"{name}: related object {value} does not exist")
        return stored

    def _render(self, endpoint: str, stored: Record) -> Record:
        out: Record = {
            "url": f"http://netbox.fake/api/{endpoint.replace('.', '/')}/{stored['id']}/",
            "custom_fields": {},
            "tags": [],
        }
        for name, value in stored.items():
            if name in FOREIGN_KEYS and value is not None:
                target = self.tables[FOREIGN_KEYS[name] or endpoint][value]
                label = target.get("name") or target.get("model")
                out[name] = {"id": value, "name": label, "display": label}
            elif name in CHOICES and value is not None:
                out[name] = {"value": value, "label": str(value).title()}
            else:
                out[name] = value
        return out

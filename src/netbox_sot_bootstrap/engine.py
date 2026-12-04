"""Plan and apply: make NetBox match ``data/``, one file at a time, in load order.

Every row is *ensured*: created if NetBox has no object with its natural key (a name, or a
site and a name), updated if any field the row sets differs, and left alone otherwise. The
loader never deletes, and it only compares the fields a row sets, so anything else in NetBox
(other objects, extra fields, tags) is kept.

References are written by name in the data and resolved to NetBox IDs only when a request is
sent, through a :class:`Registry` of what NetBox already holds plus what this run creates. In
``plan`` mode nothing is created, so a reference to an object that is still to be created shows
as ``(new)`` instead of an ID.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from netbox_sot_bootstrap.netbox import Api, NetBoxError, Record
from netbox_sot_bootstrap.validate import Report, read_table

Key = tuple[str, ...]
BATCH_SIZE = 100  # objects per create/update request
CHANGELOG_MESSAGE = "netbox-sot apply"  # shown in NetBox's changelog (NetBox 4.4+)


class LoadError(Exception):
    """The data cannot be loaded as it stands; the message says where and why."""


@dataclass(frozen=True)
class Ref:
    """Another object, by its natural key: ``Ref("site", ("US-CHI-DC1",))``."""

    kind: str
    key: Key

    def __str__(self) -> str:
        return " / ".join(self.key)


# A list holds Refs for a many-to-many field (a config context's regions); a dict is JSON
# stored whole (a config context's data).
Value = str | int | float | None | Ref | list[Any] | dict[str, Any]
R = TypeVar("R", bound=BaseModel)
# How a record's natural key can name another object it points at: ``(kind, NetBox ID) -> key``.
# A power feed is unique per panel, and NetBox returns its panel by ID and name only, so the
# feed's key borrows the panel's own key (site, panel name).
KeyOf = Callable[[str, int], Key]


@dataclass(frozen=True)
class Spec(Generic[R]):
    """How one data file maps onto one NetBox endpoint."""

    file: str  # a file or folder in data/, or a pattern such as *_tenants.csv
    model: type[R]
    # The name other specs use in a Ref, such as "region". Several files may load one kind
    # (devices come from three files) if they share its endpoint and keys.
    kind: str
    endpoint: str  # app.endpoint, such as dcim.regions
    row_key: Callable[[R], Key]  # the natural key of a row ...
    record_key: Callable[[Record, KeyOf], Key]  # ... and of an object NetBox returns
    desired: Callable[[R], dict[str, Value]]  # the fields this row sets, as the API names them
    parent: Callable[[R], Key | None] | None = None  # same-kind parent, created first
    # Rows from something other than a CSV file (device-type YAML): ``(line, row)`` pairs.
    read: Callable[[Path], list[tuple[int, R]]] | None = None
    title: str = ""  # tells apart several specs that read one file, such as "interfaces"
    # For a row that needs another file to say what it means (a site prefix finds its VLAN in
    # the site's VLAN group): builds ``desired`` from the data folder at the start of a run.
    bind: Callable[[Path], Callable[[R], dict[str, Value]]] | None = None
    # Fields sent only when the object is created, never compared or updated: a cable's ends,
    # which are part of its natural key. Values may nest Refs inside lists and dicts.
    create_only: Callable[[R], dict[str, Any]] | None = None
    # Objects NetBox creates by itself along with a new one (a device's interfaces, from its
    # type's templates), so ``plan`` can treat them as existing: ``(kind, key, record)``.
    # Built from the data folder at the start of a run, like ``bind``.
    implies: Callable[[Path], Callable[[R], list[tuple[str, Key, Record]]]] | None = None
    implied_by: Callable[[R], list[tuple[str, Key, Record]]] | None = None  # set by bound()
    # Rows that only set fields on objects an earlier file creates (a host's cluster, a VM's
    # primary IP): never created here. An object still to be created shows as an update.
    update_only: bool = False

    def bound(self, data_dir: Path) -> Spec[R]:
        spec = self if self.bind is None else replace(self, desired=self.bind(data_dir))
        if self.implies is not None:
            spec = replace(spec, implied_by=self.implies(data_dir))
        return spec


class Registry:
    """What NetBox holds, by kind and natural key, plus what this run will create.

    Each kind is listed from NetBox once, the first time it is needed.
    """

    def __init__(self, api: Api, specs: Iterable[Spec[Any]]) -> None:
        self._api = api
        self._sources = {spec.kind: (spec.endpoint, spec.record_key) for spec in specs}
        self._records: dict[str, dict[Key, Record]] = {}
        self._ambiguous: dict[str, set[Key]] = {}
        self._pending: dict[str, set[Key]] = defaultdict(set)
        self._keys: dict[str, dict[int, Key]] = {}  # kind -> NetBox ID -> natural key
        self._implied: dict[str, dict[Key, Record]] = defaultdict(dict)

    def _load(self, kind: str) -> dict[Key, Record]:
        if kind not in self._records:
            endpoint, record_key = self._sources[kind]
            found: dict[Key, Record] = {}
            keys: dict[int, Key] = {}
            ambiguous: set[Key] = set()
            for record in self._api.fetch_all(endpoint):
                key = record_key(record, self.key_of)
                if key in found:
                    ambiguous.add(key)
                found[key] = record
                keys[int(record["id"])] = key
            self._records[kind] = found
            self._keys[kind] = keys
            self._ambiguous[kind] = ambiguous
        return self._records[kind]

    def key_of(self, kind: str, object_id: int) -> Key:
        """The natural key of the ``kind`` object NetBox knows by ``object_id``."""
        self._load(kind)
        try:
            return self._keys[kind][int(object_id)]
        except KeyError:
            raise LoadError(
                f"NetBox returned a {kind} with ID {object_id} it does not list"
            ) from None

    def get(self, kind: str, key: Key) -> Record | None:
        records = self._load(kind)
        if key in self._ambiguous[kind]:
            raise LoadError(
                f"NetBox has more than one {kind} {' / '.join(key)!r}; "
                "rename or delete the extra one so names stay unique"
            )
        return records.get(key)

    def resolve(self, ref: Ref) -> int | None:
        """The NetBox ID ``ref`` points at, or ``None`` if this run is still to create it."""
        record = self.get(ref.kind, ref.key)
        if record is not None:
            return int(record["id"])
        if ref.key in self._pending[ref.kind] or ref.key in self._implied[ref.kind]:
            return None
        raise LoadError(f"{ref.kind} {str(ref)!r} is not in NetBox and not in data/")

    def will_create(self, kind: str, key: Key) -> None:
        self._pending[kind].add(key)

    def will_exist(self, kind: str, key: Key, record: Record) -> None:
        """NetBox will create this object by itself when the run creates its owner."""
        self._implied[kind].setdefault(key, record)

    def implied(self, kind: str, key: Key) -> Record | None:
        return self._implied[kind].get(key)

    def is_pending(self, kind: str, key: Key) -> bool:
        return key in self._pending[kind]

    def store(self, kind: str, record: Record) -> None:
        """Remember an object NetBox just created or updated."""
        self._load(kind)
        _, record_key = self._sources[kind]
        key = record_key(record, self.key_of)
        self._records[kind][key] = record
        self._keys[kind][int(record["id"])] = key
        self._pending[kind].discard(key)


class Action(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class FieldChange:
    name: str
    old: str
    new: str


@dataclass(frozen=True)
class Change:
    action: Action
    line: int
    key: Key
    row: BaseModel = field(repr=False, compare=False)
    fields: tuple[FieldChange, ...] = ()

    @property
    def label(self) -> str:
        return " / ".join(self.key)


@dataclass
class FilePlan:
    file: str  # the real file name, such as 00_tenants.csv, or a pattern for several files
    spec: Spec[Any]
    changes: list[Change]

    @property
    def label(self) -> str:
        """The file, and what part of it, such as ``device_types (interfaces)``."""
        return f"{self.file} ({self.spec.title})" if self.spec.title else self.file

    def count(self, action: Action) -> int:
        return sum(1 for change in self.changes if change.action is action)


@dataclass
class Plan:
    files: list[FilePlan] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # spec patterns with no file in data/

    def total(self, action: Action) -> int:
        return sum(file.count(action) for file in self.files)

    @property
    def has_changes(self) -> bool:
        return any(c.action is not Action.UNCHANGED for f in self.files for c in f.changes)


# --- comparing what NetBox holds with what a row wants -----------------------------------------


def _current(value: Any) -> Any:
    """An API value in the form the loader writes it: a nested object as its ID, a choice
    (``{"value": "active", "label": "Active"}``) as its value, and a blank as ``""``."""
    if isinstance(value, dict):
        if "id" in value:
            return value["id"]
        if "value" in value:
            return value["value"]
    return "" if value is None else value


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _shown(value: Any) -> str:
    """An API value as a person reads it: names, not IDs."""
    if isinstance(value, Ref):
        return str(value)
    if isinstance(value, list):
        return ", ".join(_shown(item) for item in value)
    if isinstance(value, dict):
        for key in ("display", "name", "value", "id"):
            if value.get(key) not in (None, ""):
                return str(value[key])
    return "" if value is None else str(value)


def _refs(value: Any) -> Iterator[Ref]:
    """Every Ref inside a value, however deeply nested in lists and dicts."""
    if isinstance(value, Ref):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _refs(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _refs(item)


def _wanted(value: Any, registry: Registry) -> str:
    if isinstance(value, Ref):
        return f"{value} (new)" if registry.resolve(value) is None else str(value)
    if isinstance(value, list | dict):
        refs = list(_refs(value))
        if refs:  # such as a cable's ends: show what they point at
            return ", ".join(_wanted(ref, registry) for ref in refs)
        if isinstance(value, dict):
            return _json(value)
        return ", ".join(str(item) for item in value)
    return "" if value is None else str(value)


def _same(have: Any, want: Any, registry: Registry) -> bool:
    if isinstance(have, Ref):  # an implied record names its owner, which has no ID yet
        return bool(have == want)
    if isinstance(want, Ref):
        target = registry.resolve(want)
        return target is not None and _current(have) == target
    if isinstance(want, dict):  # JSON, compared whole
        return bool((have or {}) == want)
    if isinstance(want, list) and any(isinstance(item, Ref) for item in want):
        # A many-to-many field: the same objects in any order.
        targets = [registry.resolve(ref) for ref in want]
        if any(target is None for target in targets):
            return False
        return sorted(_current(item) for item in have or []) == sorted(t for t in targets if t)
    return bool(_current(have) == ("" if want is None else want))


def _set_fields(values: dict[str, Any], registry: Registry) -> tuple[FieldChange, ...]:
    """The fields a create (or a first update) sets; blanks are left out."""
    return tuple(
        FieldChange(name, "", _wanted(value, registry))
        for name, value in values.items()
        if value not in (None, "", [])
    )


def _plan_row(spec: Spec[R], line: int, row: R, registry: Registry) -> Change:
    key = spec.row_key(row)
    desired = spec.desired(row)
    # An object NetBox will create along with its owner counts as existing: the row updates it.
    record = registry.get(spec.kind, key) or registry.implied(spec.kind, key)

    if record is None and spec.update_only:
        if not registry.is_pending(spec.kind, key):
            raise LoadError(f"{spec.kind} {' / '.join(key)!r} is not in NetBox and not in data/")
        # An earlier file creates it without these fields; apply then sets them.
        return Change(Action.UPDATE, line, key, row, _set_fields(desired, registry))

    if record is None:
        registry.will_create(spec.kind, key)
        if spec.implied_by is not None:
            for kind, implied_key, implied in spec.implied_by(row):
                registry.will_exist(kind, implied_key, implied)
        everything = {**desired, **(spec.create_only(row) if spec.create_only else {})}
        return Change(Action.CREATE, line, key, row, _set_fields(everything, registry))

    changed: list[FieldChange] = []
    for name, want in desired.items():
        have = record.get(name)
        if not _same(have, want, registry):
            old = _json(have) if isinstance(want, dict) and have else _shown(have)
            changed.append(FieldChange(name, old, _wanted(want, registry)))
    action = Action.UPDATE if changed else Action.UNCHANGED
    return Change(action, line, key, row, tuple(changed))


def plan_file(
    spec: Spec[R], file: str, rows: Sequence[tuple[int, R]], registry: Registry
) -> FilePlan:
    changes: list[Change] = []
    for line, row in rows:
        try:
            changes.append(_plan_row(spec, line, row, registry))
        except LoadError as exc:
            where = f"{file}:{line}" if line else file
            raise LoadError(f"{where}: {exc}") from None
    return FilePlan(file, spec, changes)


# --- applying a file's plan ----------------------------------------------------------------------


def _batches(items: Sequence[Record], size: int = BATCH_SIZE) -> Iterator[list[Record]]:
    for start in range(0, len(items), size):
        yield list(items[start : start + size])


def _waves(spec: Spec[Any], creates: list[Change]) -> list[list[Change]]:
    """Group new objects so that each parent is created in an earlier request than its children.

    Parents come before children in the file (the validator checks that), so one pass works.
    """
    if spec.parent is None:
        return [creates] if creates else []
    depth: dict[Key, int] = {}
    waves: list[list[Change]] = []
    for change in creates:
        parent = spec.parent(change.row)
        level = depth[parent] + 1 if parent is not None and parent in depth else 0
        depth[change.key] = level
        if level == len(waves):
            waves.append([])
        waves[level].append(change)
    return waves


def _resolved(value: Any, registry: Registry) -> Any:
    """``value`` with every Ref in it, at any depth, replaced by its NetBox ID."""
    if isinstance(value, Ref):
        target = registry.resolve(value)
        if target is None:  # cannot happen when files load in order; guard anyway
            raise LoadError(f"{value.kind} {str(value)!r} has not been created yet")
        return target
    if isinstance(value, list):
        return [_resolved(item, registry) for item in value]
    if isinstance(value, dict):
        return {name: _resolved(item, registry) for name, item in value.items()}
    return value


def _payload(values: dict[str, Any], registry: Registry) -> Record:
    payload: Record = _resolved(values, registry)
    payload["changelog_message"] = CHANGELOG_MESSAGE
    return payload


def apply_file(api: Api, plan: FilePlan, registry: Registry) -> None:
    spec = plan.spec
    creates = [c for c in plan.changes if c.action is Action.CREATE]
    for wave in _waves(spec, creates):
        payloads = [
            _payload(
                {
                    **spec.desired(change.row),
                    **(spec.create_only(change.row) if spec.create_only else {}),
                },
                registry,
            )
            for change in wave
        ]
        for batch in _batches(payloads):
            for record in api.create(spec.endpoint, batch):
                registry.store(spec.kind, record)

    updates: list[Record] = []
    for change in plan.changes:
        if change.action is not Action.UPDATE:
            continue
        existing = registry.get(spec.kind, change.key)
        if existing is None:  # planned against an object NetBox was to create by itself
            raise LoadError(
                f"{spec.kind} {' / '.join(change.key)!r} is not in NetBox; it should have been "
                "created with its owner (check the device type's templates)"
            )
        desired = spec.desired(change.row)
        # Only the fields that differ are sent, so NetBox's changelog shows just those.
        payload = _payload({f.name: desired[f.name] for f in change.fields}, registry)
        updates.append({"id": existing["id"], **payload})
    for batch in _batches(updates):
        for record in api.update(spec.endpoint, batch):
            registry.store(spec.kind, record)


# --- whole runs ----------------------------------------------------------------------------------


def find_file(data_dir: Path, pattern: str) -> Path | None:
    matches = sorted(data_dir.glob(pattern))
    return matches[0] if matches else None


def source_name(data_dir: Path, pattern: str) -> str:
    """How a run names a spec's source: its file, or the pattern when several files match
    (one JSON file per config context)."""
    matches = sorted(data_dir.glob(pattern))
    return matches[0].name if len(matches) == 1 else pattern


def read_rows(path: Path, model: type[R]) -> list[tuple[int, R]]:
    """Rows as models. Call after the validator passed, so every row is known to be valid."""
    report = Report()
    table = read_table(path, model.model_fields, report)
    if table is None:
        raise LoadError("; ".join(str(issue) for issue in report.issues))
    return [(line, model.model_validate(row)) for line, row in table.rows]


def _run(
    api: Api,
    data_dir: Path,
    specs: Sequence[Spec[Any]],
    apply: bool,
    on_file: Callable[[FilePlan], None] | None,
) -> Plan:
    registry = Registry(api, specs)
    result = Plan()
    for unbound in specs:
        path = find_file(data_dir, unbound.file)
        if path is None:
            result.missing.append(unbound.file)
            continue
        spec = unbound.bound(data_dir)
        rows = spec.read(path) if spec.read else read_rows(path, spec.model)
        name = source_name(data_dir, spec.file)
        file_plan = plan_file(spec, name, rows, registry)
        if apply:
            try:
                apply_file(api, file_plan, registry)
            except (LoadError, NetBoxError) as exc:
                # Files before this one are loaded; a re-run finds them unchanged.
                raise LoadError(f"{name}: {exc}") from None
        result.files.append(file_plan)
        if on_file is not None:
            on_file(file_plan)
    return result


def make_plan(api: Api, data_dir: Path, specs: Sequence[Spec[Any]]) -> Plan:
    """What :func:`apply_changes` would do. Only reads from NetBox."""
    return _run(api, data_dir, specs, apply=False, on_file=None)


def apply_changes(
    api: Api,
    data_dir: Path,
    specs: Sequence[Spec[Any]],
    on_file: Callable[[FilePlan], None] | None = None,
) -> Plan:
    """Create and update objects file by file; returns what was done.

    Each file is planned against NetBox as it is after the files before it were applied. If a
    request fails the run stops there; running it again picks up where it stopped.
    """
    return _run(api, data_dir, specs, apply=True, on_file=on_file)

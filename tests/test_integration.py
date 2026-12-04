"""The loader against a real NetBox: load everything, count it, and run again.

CI starts an empty NetBox with netbox-docker for this (see ``.github/workflows/ci.yml``). The
tests run only with ``NETBOX_SOT_INTEGRATION=1`` and refuse a NetBox that already has sites, so
the synthetic dataset can never be loaded into a NetBox that holds real data.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from counts import LAG_MEMBERS, creates_on_empty_netbox, rows_in, updates_on_empty_netbox
from netbox_sot_bootstrap.engine import Action, Plan, apply_changes, make_plan, source_name
from netbox_sot_bootstrap.netbox import Api, Settings, connect
from netbox_sot_bootstrap.specs import SPECS

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def netbox() -> Api:
    api = connect(Settings.from_env())
    if api.fetch_all("dcim.sites"):
        pytest.fail("refusing to load: this NetBox already has sites; point it at an empty one")
    return api


@pytest.fixture(scope="module")
def first_run(netbox: Api, data_dir: Path) -> tuple[Plan, Plan]:
    """What ``plan`` said on the empty NetBox, and what ``apply`` then did."""
    planned = make_plan(netbox, data_dir, SPECS)
    done = apply_changes(netbox, data_dir, SPECS)
    return planned, done


def _counts(plan: Plan) -> dict[str, tuple[int, int]]:
    return {f.label: (f.count(Action.CREATE), f.count(Action.UPDATE)) for f in plan.files}


def test_plan_on_an_empty_netbox_is_what_apply_does(first_run: tuple[Plan, Plan]) -> None:
    planned, done = first_run
    assert _counts(planned) == _counts(done)


def test_the_first_run_creates_every_row(first_run: tuple[Plan, Plan], data_dir: Path) -> None:
    _, done = first_run
    assert done.total(Action.CREATE) == sum(creates_on_empty_netbox(data_dir).values())
    assert done.total(Action.UPDATE) == sum(updates_on_empty_netbox(data_dir).values())


def test_netbox_holds_one_object_per_row(
    first_run: tuple[Plan, Plan], netbox: Api, data_dir: Path
) -> None:
    rows = rows_in(data_dir)
    expected: Counter[str] = Counter()
    for spec in SPECS:
        name = source_name(data_dir, spec.file)
        label = f"{name} ({spec.title})" if spec.title else name
        # Update-only rows create nothing; interfaces also come from device-type templates.
        if not spec.update_only and spec.endpoint != "dcim.interfaces":
            expected[spec.endpoint] += rows[label]

    found = {endpoint: len(netbox.fetch_all(endpoint)) for endpoint in expected}
    assert found == dict(expected)

    lags = [i for i in netbox.fetch_all("dcim.interfaces") if i["type"]["value"] == "lag"]
    assert len(lags) == rows["21_portchannel.csv"] - LAG_MEMBERS  # members are updated ports


def test_references_landed_in_the_real_api(first_run: tuple[Plan, Plan], netbox: Api) -> None:
    hosts = [d for d in netbox.fetch_all("dcim.devices") if d.get("cluster")]
    assert len(hosts) == 18

    vms = netbox.fetch_all("virtualization.virtual-machines")
    assert vms and all(vm["primary_ip4"] for vm in vms)

    amer = next(c for c in netbox.fetch_all("extras.config-contexts") if c["name"] == "AMER")
    assert sorted(r["name"] for r in amer["regions"]) == ["North America", "South America"]


def test_a_second_run_changes_nothing(
    first_run: tuple[Plan, Plan], netbox: Api, data_dir: Path
) -> None:
    again = make_plan(netbox, data_dir, SPECS)
    changed = [
        (f.label, c.label, c.fields)
        for f in again.files
        for c in f.changes
        if c.action is not Action.UNCHANGED
    ]
    assert changed == []
    assert again.total(Action.UNCHANGED) == sum(rows_in(data_dir).values())

    rerun = apply_changes(netbox, data_dir, SPECS)
    assert rerun.total(Action.CREATE) == rerun.total(Action.UPDATE) == 0

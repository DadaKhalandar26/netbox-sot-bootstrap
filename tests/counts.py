"""Row counts the loader tests and the integration tests both expect, by plan label."""

from __future__ import annotations

from pathlib import Path

from netbox_sot_bootstrap.engine import find_file, read_rows, source_name
from netbox_sot_bootstrap.specs import SPECS


def rows_in(data_dir: Path) -> dict[str, int]:
    """Rows per spec, by the label the plan shows (``device_types (interfaces)``)."""
    counts = {}
    for spec in SPECS:
        path = find_file(data_dir, spec.file)
        assert path is not None
        rows = spec.read(path) if spec.read else read_rows(path, spec.model)
        name = source_name(data_dir, spec.file)
        counts[f"{name} ({spec.title})" if spec.title else name] = len(rows)
    return counts


# Rows of 21_portchannel.csv that add a physical port (which NetBox creates from the device
# type's templates along with the device) to a LAG: updates, not creates.
LAG_MEMBERS = 48
CLUSTER_HOSTS = "24_device_mapping.csv"
PRIMARY_IPS = "26_vm_ip_assignment.csv (primary IPv4)"


def updates_on_empty_netbox(data_dir: Path) -> dict[str, int]:
    """Rows that set fields on objects an earlier file (or NetBox itself) creates."""
    counts = rows_in(data_dir)
    return {
        "21_portchannel.csv": LAG_MEMBERS,
        CLUSTER_HOSTS: counts[CLUSTER_HOSTS],
        PRIMARY_IPS: counts[PRIMARY_IPS],
    }


def creates_on_empty_netbox(data_dir: Path) -> dict[str, int]:
    counts = rows_in(data_dir)
    for label, updates in updates_on_empty_netbox(data_dir).items():
        counts[label] -= updates
    return counts

import os
from pathlib import Path

import pytest

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
INTEGRATION_SWITCH = "NETBOX_SOT_INTEGRATION"


@pytest.fixture(scope="session")
def data_dir() -> Path:
    """Path to the ordered dataset, for validator and loader tests."""
    return DATA_DIR


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Integration tests write to a live NetBox, so they run only when asked to by name."""
    if os.environ.get(INTEGRATION_SWITCH) == "1":
        return
    skip = pytest.mark.skip(reason=f"set {INTEGRATION_SWITCH}=1 to load into a live NetBox")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)

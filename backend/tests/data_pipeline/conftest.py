"""The data checks compare the cleaned files with the original downloads, which may live outside the project (RAW_DATA_DIR in .env)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "data"))
from phase1_common import RAW  # noqa: E402


def pytest_collection_modifyitems(config, items):
    if (RAW / "symptoms").is_dir():
        return
    skip = pytest.mark.skip(reason=f"the raw downloads are not at {RAW}: set RAW_DATA_DIR in .env to run the data checks")
    for item in items:
        if Path(item.fspath).parent == Path(__file__).parent:
            item.add_marker(skip)

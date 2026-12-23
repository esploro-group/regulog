"""Bridge tests need carveout (Python 3.10+, installed from GitHub).

Without it only the availability and fake-provider tests run, so the
rest of the workspace's CI passes with carveout absent. The ``carveout`` CI
job installs it and runs them all.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Test modules import shared constants from bridge_support.py (pytest runs with
# --import-mode=importlib, so the tests directory is not on sys.path by itself).
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import carveout  # noqa: F401

    HAVE_CARVEOUT = True
except ImportError:
    HAVE_CARVEOUT = False

from bridge_support import FIXTURE_PACK  # noqa: E402

if not HAVE_CARVEOUT:
    collect_ignore_glob = [
        p.name for p in Path(__file__).resolve().parent.glob("test_*.py")
        if p.name not in ("test_unavailable.py", "test_llm_failures.py")
    ]


@pytest.fixture
def fixture_pack():
    from regulog_carveout import load_pack

    return load_pack(FIXTURE_PACK)



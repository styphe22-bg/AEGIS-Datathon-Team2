import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture
def root():
    return ROOT


@pytest.fixture
def samples():
    return json.loads((ROOT / "examples" / "sample_alerts.json").read_text(encoding="utf-8"))


@pytest.fixture
def by_code(samples):
    return lambda code: copy.deepcopy(next(a for a in samples if a["reason_code"] in (code,) or a["alert_id"].startswith(code)))


@pytest.fixture
def catalogue():
    from validators import load_catalogue
    return load_catalogue(ROOT / "controls.yaml")[0]

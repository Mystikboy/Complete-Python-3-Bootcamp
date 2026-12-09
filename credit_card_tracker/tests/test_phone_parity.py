"""The phone page (phone/engine.js) must give exactly the same answers as the
Python engine: same rewards, windows, warnings, alerts and recommendations."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from tests.phone_parity import dump, export, seed

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


def _diff(a, b, path="$", out=None):
    out = [] if out is None else out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}.{k}: only in {'python' if k in a else 'js'}")
            else:
                _diff(a[k], b[k], f"{path}.{k}", out)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}: length {len(a)} (python) != {len(b)} (js)")
        for i, (x, y) in enumerate(zip(a, b)):
            _diff(x, y, f"{path}[{i}]", out)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        if abs(a - b) > 1e-6:
            out.append(f"{path}: {a!r} (python) != {b!r} (js)")
    elif a != b:
        out.append(f"{path}: {a!r} (python) != {b!r} (js)")
    return out


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("today", [date(2026, 12, 7), date(2026, 1, 5), date(2026, 3, 31), date(2025, 2, 28)])
def test_phone_engine_matches_python(tmp_path, today):
    repo = seed(tmp_path / "data", today)
    expected = dump(repo, today)
    payload = json.dumps({"today": today.isoformat(), "data": export(repo)})
    proc = subprocess.run([NODE, str(ROOT / "tests" / "phone_parity.js")], input=payload, capture_output=True,
                          text=True, check=True)
    actual = json.loads(proc.stdout)
    problems = _diff(expected, actual)
    assert not problems, "\n".join(problems[:40])

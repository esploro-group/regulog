"""The committed OpenAPI spec matches the server, whatever the environment says."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "export_openapi.py"
pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="needs a repository checkout")


@pytest.fixture
def export():
    spec = importlib.util.spec_from_file_location("export_openapi", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_spec_is_up_to_date(export):
    assert export.main(["--check"]) == 0


def test_the_environment_does_not_change_the_spec(export, monkeypatch, tmp_path):
    expected = export.render()
    monkeypatch.setenv("REGULOG_SERVER_UI_ENABLED", "true")
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("REGULOG_SERVER_UI_ENABLED=true\n", encoding="utf-8")
    assert export.render() == expected
    assert not [p for p in json.loads(expected)["paths"] if p.startswith("/v1/samples")]


def test_check_fails_on_a_stale_spec(export, monkeypatch, tmp_path, capsys):
    stale = tmp_path / "openapi.json"
    stale.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(export, "SPEC", stale)
    assert export.main(["--check"]) == 1
    assert "make openapi" in capsys.readouterr().err
    assert export.main([]) == 0
    assert export.main(["--check"]) == 0

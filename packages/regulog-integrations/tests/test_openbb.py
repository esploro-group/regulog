"""Offline tests for the OpenBB OBBject extension (#119)."""

from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace

from regulog_core.provenance import read_proof
from regulog_integrations import openbb


def _stub_obbject(
    *,
    route: str = "/equity/price/historical",
    arguments: dict | None = None,
    provider: str = "yfinance",
    timestamp: str = "2026-12-25T10:00:00+00:00",
    results: object = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        provider=provider,
        results=results,
        extra={
            "metadata": {
                "route": route,
                "arguments": {"symbol": "AAPL", "interval": "1d"} if arguments is None else arguments,
                "timestamp": timestamp,
            }
        },
    )


def test_record_command_output_writes_proof_without_raw_rows(tmp_path: Path):
    sentinel = "SECRET-RAW-ROW-987654"
    obj = _stub_obbject(
        results=[
            {"date": "2026-12-24", "close": 195.25, "note": sentinel},
            {"date": "2026-12-25", "close": 196.50, "note": "row-2"},
        ]
    )

    proof_path = openbb.record_command_output(obj, proof_dir=tmp_path)

    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    assert files[0] == proof_path

    raw_text = proof_path.read_text(encoding="utf-8")
    assert sentinel not in raw_text
    assert "195.25" not in raw_text
    assert "row-2" not in raw_text

    record = read_proof(proof_path)
    assert record["inputs"]["route"] == "/equity/price/historical"
    assert record["inputs"]["parameters"] == {"symbol": "AAPL", "interval": "1d"}
    assert record["inputs"]["provider"] == "yfinance"
    assert record["inputs"]["timestamp"] == "2026-12-25T10:00:00+00:00"
    assert record["inputs"]["hash_algorithm"] == "sha256"
    assert record["inputs"]["canonical_form"] == openbb.CANONICAL_FORM
    assert record["inputs"]["results_sha256"] == openbb.hash_results(obj.results)
    assert record["verdict"]["kind"] == "openbb_command_output"
    assert record["verdict"]["results_sha256"] == record["inputs"]["results_sha256"]


def test_changing_results_changes_hash(tmp_path: Path):
    first = _stub_obbject(results=[{"close": 100.0, "volume": 10}])
    second = _stub_obbject(results=[{"close": 100.5, "volume": 10}])

    p1 = openbb.record_command_output(first, proof_dir=tmp_path)
    p2 = openbb.record_command_output(second, proof_dir=tmp_path)

    r1 = read_proof(p1)
    r2 = read_proof(p2)
    assert r1["inputs"]["results_sha256"] != r2["inputs"]["results_sha256"]
    assert p1 != p2
    assert len(list(tmp_path.glob("*.json"))) == 2


def test_hash_results_is_canonical_across_key_order():
    a = [{"b": 2, "a": 1}]
    b = [{"a": 1, "b": 2}]
    assert openbb.canonical_results_json(a) == openbb.canonical_results_json(b)
    assert openbb.hash_results(a) == openbb.hash_results(b)


def test_env_var_configures_proof_dir(tmp_path: Path, monkeypatch):
    target = tmp_path / "env-proofs"
    monkeypatch.setenv(openbb.PROOF_DIR_ENV, str(target))

    proof_path = openbb.record_command_output(_stub_obbject(results=[{"close": 42.0}]))
    assert proof_path.parent == target
    assert proof_path.exists()


def test_supports_model_dump_metadata_and_results(tmp_path: Path):
    class FakeModel:
        def __init__(self, data: dict):
            self._data = data

        def model_dump(self, mode: str = "python") -> dict:
            return dict(self._data)

    obj = SimpleNamespace(
        provider="fred",
        results=[FakeModel({"series_id": "DGS10", "value": 4.25})],
        extra={
            "metadata": FakeModel(
                {
                    "route": "/economy/fred_series",
                    "arguments": {"symbol": "DGS10"},
                    "timestamp": "2026-12-25T11:30:00+00:00",
                }
            )
        },
    )

    proof_path = openbb.record_command_output(obj, proof_dir=tmp_path)
    raw = proof_path.read_text(encoding="utf-8")
    assert "4.25" not in raw

    record = read_proof(proof_path)
    assert record["inputs"]["route"] == "/economy/fred_series"
    assert record["inputs"]["parameters"] == {"symbol": "DGS10"}
    assert record["inputs"]["provider"] == "fred"
    assert record["inputs"]["timestamp"] == "2026-12-25T11:30:00+00:00"
    assert record["inputs"]["results_sha256"] == openbb.hash_results([{"series_id": "DGS10", "value": 4.25}])


def test_extension_registration_and_hook_with_stub(tmp_path: Path, monkeypatch):
    recorded_hooks: list = []

    class FakeExtension:
        def __init__(self, *, name: str, on_command_output: bool = False, immutable: bool = True):
            self.name = name
            self.on_command_output = on_command_output
            self.immutable = immutable

        def obbject_accessor(self, fn):
            recorded_hooks.append(fn)
            return fn

    fake_openbb_core = types.ModuleType("openbb_core")
    fake_app = types.ModuleType("openbb_core.app")
    fake_model = types.ModuleType("openbb_core.app.model")
    fake_extension = types.ModuleType("openbb_core.app.model.extension")
    fake_extension.Extension = FakeExtension  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "openbb_core", fake_openbb_core)
    monkeypatch.setitem(sys.modules, "openbb_core.app", fake_app)
    monkeypatch.setitem(sys.modules, "openbb_core.app.model", fake_model)
    monkeypatch.setitem(sys.modules, "openbb_core.app.model.extension", fake_extension)
    monkeypatch.setenv(openbb.PROOF_DIR_ENV, str(tmp_path))

    try:
        mod = importlib.reload(openbb)
        assert mod.OPENBB_AVAILABLE is True
        assert mod.ext is not None
        assert mod.ext.name == "regulog"
        assert mod.ext.on_command_output is True
        assert mod.ext.immutable is True
        assert len(recorded_hooks) == 1

        obj = _stub_obbject(results=[{"symbol": "MSFT", "price": 410.0}])
        recorded_hooks[0](obj)

        files = list(tmp_path.glob("*.json"))
        assert len(files) == 1
        assert "410.0" not in files[0].read_text(encoding="utf-8")
        record = json.loads(files[0].read_text(encoding="utf-8"))
        assert record["inputs"]["results_sha256"] == mod.hash_results(obj.results)
    finally:
        for name in (
            "openbb_core.app.model.extension",
            "openbb_core.app.model",
            "openbb_core.app",
            "openbb_core",
        ):
            sys.modules.pop(name, None)
        importlib.reload(openbb)


def test_pyproject_registers_openbb_entry_point():
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib  # type: ignore[no-redef]

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    entry_points = data["project"]["entry-points"]["openbb_obbject_extension"]
    assert entry_points["regulog"] == "regulog_integrations.openbb:ext"
    assert "openbb" in data["project"]["optional-dependencies"]

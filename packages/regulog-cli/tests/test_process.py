"""Input errors from the optional PDF pipeline."""

import pytest

from regulog_cli.app import app


def test_process_reports_unreadable_pdf(runner, tmp_path) -> None:
    pytest.importorskip("regulog_pipeline")
    path = tmp_path / "invalid.pdf"
    path.write_bytes(b"not a PDF")
    output = tmp_path / "rules.json"

    result = runner.invoke(app, ["process", str(path), "--output", str(output)])

    assert result.exit_code == 2
    assert path.name in result.stderr
    assert not output.exists()

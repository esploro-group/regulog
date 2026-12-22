#!/usr/bin/env python3
"""Write the OpenAPI spec of regulog-server to packages/regulog-server/openapi.json.

    uv run python scripts/export_openapi.py           # rewrite the file
    uv run python scripts/export_openapi.py --check   # exit 1 if it is out of date

The spec is built with the default settings, whatever REGULOG_SERVER_* variables or
.env file are present, so it never contains the local UI's /v1/samples routes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import List, Optional
from unittest import mock

from regulog_server.app import create_app
from regulog_server.settings import ServerSettings

SPEC = Path(__file__).resolve().parents[1] / "packages" / "regulog-server" / "openapi.json"


def render() -> str:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("REGULOG_SERVER_")}
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env, clear=True):
        app = create_app(ServerSettings(_env_file=None, proof_store=f"fs://{tmp}/proofs"))
        return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if the file is out of date")
    args = parser.parse_args(argv)

    spec = render()
    if not args.check:
        SPEC.write_text(spec, encoding="utf-8")
        print(f"wrote {SPEC}")
        return 0
    if SPEC.exists() and SPEC.read_text(encoding="utf-8") == spec:
        print("packages/regulog-server/openapi.json is up to date")
        return 0
    print(
        "packages/regulog-server/openapi.json is out of date. "
        "Run 'make openapi' and commit the result.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

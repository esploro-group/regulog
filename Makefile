# regulog development tasks. Requires uv (https://docs.astral.sh/uv/) and,
# for the Rust targets, a stable Rust toolchain.

PACKAGES := $(notdir $(wildcard packages/*))
# The Rust crate's PyO3 bindings do not currently build, so Rust targets
# run without the default `python-bindings` feature.
CARGO_FLAGS := -p regulog-core --no-default-features

.PHONY: help sync test test-python test-rust lint lint-python lint-rust format docs docs-serve openapi openapi-breaking clean

help:
	@echo "regulog development commands:"
	@echo "  sync         uv sync --all-packages --all-extras"
	@echo "  test         Python tests for every package + Rust tests"
	@echo "  test-python  pytest for every package under packages/"
	@echo "  test-rust    cargo test for regulog-core"
	@echo "  lint         ruff + cargo clippy"
	@echo "  format       ruff format check is not enforced; runs cargo fmt only"
	@echo "  docs         mkdocs build --strict"
	@echo "  docs-serve   serve the docs locally"
	@echo "  openapi      rewrite packages/regulog-server/openapi.json"
	@echo "  openapi-breaking  compare it with origin/main (needs oasdiff)"
	@echo "  clean        remove build artefacts and caches"

sync:
	uv sync --all-packages --all-extras

test: test-python test-rust

test-python:
	@set -e; for p in $(PACKAGES); do \
		echo "== $$p"; \
		uv run pytest packages/$$p/tests; \
	done

test-rust:
	cargo test $(CARGO_FLAGS)

lint: lint-python lint-rust

lint-python:
	uvx ruff check packages scripts

lint-rust:
	cargo clippy $(CARGO_FLAGS) --all-targets -- -D warnings

format:
	cargo fmt -p regulog-core

docs:
	uvx --with 'mkdocs-material>=9.5' --with 'pymdown-extensions>=10.0' --from 'mkdocs>=1.5' \
		mkdocs build --strict -f documentation/mkdocs.yml

docs-serve:
	uvx --with 'mkdocs-material>=9.5' --with 'pymdown-extensions>=10.0' --from 'mkdocs>=1.5' \
		mkdocs serve -f documentation/mkdocs.yml -a localhost:8000

openapi:
	uv run python scripts/export_openapi.py

openapi-breaking:
	scripts/ci/check_openapi_breaking.sh origin/main

clean:
	rm -rf build/ dist/ site/ documentation/site/ target/ .pytest_cache/ .mypy_cache/ .ruff_cache/
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete

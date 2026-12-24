"""Offline dependency checks for the adapter installation routes (#116)."""

import unittest
from pathlib import Path

try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None


ROOT = Path(__file__).resolve().parents[3]
HEAVY = {"regulog-search", "torch", "transformers", "spacy", "sentence-transformers"}


@unittest.skipIf(tomllib is None, "TOML reader unavailable")
class TestInstallMetadata(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = tomllib.loads(
            (ROOT / "packages/regulog-integrations/pyproject.toml").read_text()
        )["project"]
        cls.packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
        cls.adapter = next(p for p in cls.packages if p["name"] == "regulog-integrations")

    def test_search_is_explicitly_opt_in(self):
        self.assertNotIn("regulog-search", self.project["dependencies"])
        extras = self.project["optional-dependencies"]
        self.assertEqual(extras["search"], ["regulog-search"])
        for extra, dependencies in extras.items():
            if extra != "search":
                with self.subTest(extra=extra):
                    self.assertNotIn("regulog-search", dependencies)

    def test_lock_matches_search_extra(self):
        self.assertNotIn("regulog-search", {d["name"] for d in self.adapter["dependencies"]})
        self.assertEqual(
            self.adapter["optional-dependencies"]["search"], [{"name": "regulog-search"}]
        )
        requirements = self.adapter["metadata"]["requires-dist"]
        search = [d for d in requirements if d["name"] == "regulog-search"]
        self.assertEqual(len(search), 1)
        self.assertEqual(search[0]["marker"], "extra == 'search'")
        self.assertEqual(
            set(self.adapter["metadata"]["provides-extras"]),
            set(self.project["optional-dependencies"]),
        )

    def test_base_and_pydantic_ai_dependency_trees_have_no_ml_packages(self):
        # Check every locked version and marker branch, including transitive extras.
        # This needs neither network access nor the optional framework installed.
        for extras in ((), ("pydantic-ai",)):
            with self.subTest(extras=extras):
                pending = [("regulog-integrations", extras)]
                seen = set()
                while pending:
                    name, requested = pending.pop()
                    key = (name, requested)
                    if key in seen:
                        continue
                    seen.add(key)
                    matches = [p for p in self.packages if p["name"] == name]
                    self.assertTrue(matches, f"Missing lock entry: {name}")
                    for package in matches:
                        dependencies = list(package.get("dependencies", []))
                        for extra in requested:
                            dependencies.extend(
                                package.get("optional-dependencies", {}).get(extra, [])
                            )
                        pending.extend(
                            (d["name"], tuple(d.get("extra", []))) for d in dependencies
                        )
                names = {name for name, _ in seen}
                self.assertIn("regulog-core", names)
                if extras:
                    self.assertIn("pydantic-ai-slim", names)
                self.assertFalse(names & HEAVY, names & HEAVY)

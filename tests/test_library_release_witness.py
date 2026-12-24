"""Offline witnesses for library pins, projections, and maintained catalogs."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import campaign_forms
import campaign_library
import figma_api_inventory
import figma_rest_inventory
import figma_sdk_project
import figma_widget_project
import route_design
import sync_workflow
import workflow
import workspace_recipes

sys.path.insert(0, str(ROOT / "library/figma-recipes"))
import recipe_design_graph


def pinned_compiler(env_names, expected_name):
    value = next((os.environ.get(name) for name in env_names if os.environ.get(name)), None)
    if not value:
        raise unittest.SkipTest(f"Set one of {', '.join(env_names)} to the pinned TypeScript 7.1.2 compiler")
    compiler = Path(value).resolve()
    package = json.loads((compiler.parent.parent / "package.json").read_text(encoding="utf-8"))
    if package.get("name") != "typescript" or package.get("version") != "7.1.2" or compiler.name != expected_name:
        raise AssertionError("The supplied compiler must be the pinned TypeScript 7.1.2 package")
    return compiler


class LibraryReleaseWitnessTests(unittest.TestCase):
    def _copy_recipe_build_tree(self, root):
        shutil.copytree(ROOT / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copytree(ROOT / "library", root / "library",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "node_modules"))
        shutil.copytree(ROOT / "figma-bridge/locales", root / "figma-bridge/locales")
        (root / "figma-bridge").mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "figma-bridge/code.js", root / "figma-bridge/code.js")
        shutil.copyfile(ROOT / "figma-bridge/presentation.json", root / "figma-bridge/presentation.json")
        shutil.copytree(ROOT / "panel-ui/src", root / "panel-ui/src")
        shutil.copytree(ROOT / "skills/draftmaru/scripts", root / "skills/draftmaru/scripts")
        shutil.copytree(ROOT / "specs", root / "specs",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        (root / "tests/fixtures").mkdir(parents=True)
        shutil.copyfile(ROOT / "tests/fixtures/declared-component-properties.json",
                        root / "tests/fixtures/declared-component-properties.json")

    def _build_recipe_tree(self, root, compiler):
        build = root / "library/figma-recipes/build.py"
        result = subprocess.run([sys.executable, str(build), "--typescript", str(compiler)],
                                cwd=root, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_recipe_manifest_and_bundle_inventory_have_closed_pinned_entries(self):
        recipes = ROOT / "library/figma-recipes"
        manifest = json.loads((recipes / "manifest.json").read_text(encoding="utf-8"))
        bundle = json.loads((recipes / "bundle.json").read_text(encoding="utf-8"))
        entries = {row["id"]: row for row in manifest["recipes"]}
        compiled = {row["id"]: row for row in bundle["recipes"]}
        self.assertEqual(set(entries), set(compiled) | {row["id"] for row in bundle["sdkGraphRecipes"]})
        for identifier, row in entries.items():
            source = (recipes / row["entry"]).read_text(encoding="utf-8")
            self.assertIn(f"RECIPE_VISUALS['{identifier}']", source)
        for identifier, row in compiled.items():
            with self.subTest(recipe=identifier):
                source = recipes / row["source"]
                target = recipes / row["entry"]
                self.assertEqual(row["sourceSha256"], hashlib.sha256(source.read_bytes()).hexdigest())
                self.assertEqual(row["jsSha256"], hashlib.sha256(target.read_bytes()).hexdigest())
                self.assertEqual(entries[identifier]["entry"], row["source"])
        helper = next(row for row in compiled.values() if row["id"] == "design-component-properties")
        helper_path = recipes / helper["helpers"]
        self.assertEqual(helper["helpersSha256"], hashlib.sha256(helper_path.read_bytes()).hexdigest())
        self.assertEqual(bundle["typescriptVersion"], "7.1.2")
        graph_bundle = bundle["sdkGraphRecipes"]
        self.assertEqual([row["id"] for row in graph_bundle], ["design-type-review"])
        graph_row = graph_bundle[0]
        self.assertEqual(graph_row["graphTemplateSha256"],
                         hashlib.sha256((recipes / graph_row["graphTemplate"]).read_bytes()).hexdigest())
        self.assertEqual(graph_row["sourceSha256"],
                         hashlib.sha256((recipes / graph_row["source"]).read_bytes()).hexdigest())
        visual_graph_path = recipes / "design-examples.graph.json"
        visual_graph_raw = visual_graph_path.read_bytes()
        graph_source = recipe_design_graph.parse_graph(visual_graph_raw)
        self.assertTrue(all(row["designGraph"] == visual_graph_path.name for row in manifest["recipes"]))
        self.assertEqual(bundle["designGraph"]["sourceSha256"], hashlib.sha256(visual_graph_raw).hexdigest())
        visual_projection = recipe_design_graph.typescript_projection(graph_source)
        self.assertEqual(bundle["designGraph"]["projectionSha256"], hashlib.sha256(visual_projection.encode()).hexdigest())
        payload = recipe_design_graph.payload_projection(graph_source)
        self.assertEqual(bundle["designGraph"]["componentPayloadSha256"], hashlib.sha256(payload.encode()).hexdigest())
        self.assertEqual(payload, (ROOT / "tests/fixtures/declared-component-properties.json").read_text(encoding="utf-8"))
        rollback = subprocess.run(["node", str(recipes / "test-rollback.cjs")],
                                  cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(rollback.returncode, 0, rollback.stderr)

if __name__ == "__main__":
    unittest.main()

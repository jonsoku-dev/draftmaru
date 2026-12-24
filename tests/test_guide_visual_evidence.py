"""Keep the published guides free of foreign pictures, and tied to the files they name."""
import json
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs/guide.md"
INSTALLATION = ROOT / "docs/installation.md"


def image_links(path):
    text = path.read_text(encoding="utf-8")
    return {target: alt for alt, target in re.findall(r"!\[([^\]]*)\]\(([^)]+)\)", text)}


class GuideVisualEvidenceTests(unittest.TestCase):
    def test_guides_show_no_picture_of_another_companys_interface(self):
        # Screenshots of Figma and macOS cannot be passed on under the MIT license, so the steps are in words.
        self.assertEqual(set(image_links(GUIDE)) | set(image_links(INSTALLATION)), set())
        self.assertFalse((ROOT / "docs/images").exists())

    def test_recipe_guide_names_every_manifest_entry_and_visual_graph_projection(self):
        guide = (ROOT / "docs/figma-recipes.md").read_text(encoding="utf-8")
        manifest = json.loads((ROOT / "library/figma-recipes/manifest.json").read_text(encoding="utf-8"))
        bundle = json.loads((ROOT / "library/figma-recipes/bundle.json").read_text(encoding="utf-8"))
        graph = json.loads((ROOT / "library/figma-recipes/design-examples.graph.json").read_text(encoding="utf-8"))
        rows = re.findall(r"^\| `([^`]+)` \|", guide, flags=re.MULTILINE)
        recipe_ids = {recipe["id"] for recipe in manifest["recipes"]}
        self.assertEqual(set(rows), recipe_ids)
        self.assertTrue(all(recipe.get("designGraph") == bundle["designGraph"]["source"]
                            for recipe in manifest["recipes"]))
        graph_bundle = bundle["designGraph"]
        self.assertTrue({"sourceSha256", "projectionSha256", "componentPayloadSource", "componentPayloadSha256"}
                        <= set(graph_bundle))
        self.assertTrue(all({"sourceSha256", "jsSha256", "visualProjectionSha256"} <= set(recipe)
                            for recipe in bundle["recipes"]))
        self.assertTrue(all({"graphTemplateSha256", "graphProjectionSha256", "visualProjectionSha256",
                             "selectionSha256", "compiledSha256"} <= set(recipe)
                            for recipe in bundle["sdkGraphRecipes"]))
        self.assertEqual({node.get("recipe") for node in graph["nodes"] if node["type"] == "recipe"}, recipe_ids)
        edges = {(edge["from"], edge["to"], edge["type"]) for edge in graph["edges"]}
        for recipe_id in recipe_ids:
            self.assertIn(("recipe:" + recipe_id, "visual:" + recipe_id, "owns-visual-values"), edges)
        self.assertIn(("recipe:design-component-properties", "payload:declared-component-properties",
                       "owns-design-payload"), edges)
        self.assertIn("design-examples.graph.json", guide)
        self.assertIn("owns-visual-values", guide)
        self.assertIn("owns-design-payload", guide)
        self.assertIn("src/recipe-visuals.ts", guide)
        self.assertIn("sdk-project.json", guide)
        self.assertIn("SHA-256 of the full projection", guide)

    def test_distributed_guide_markdown_local_targets_resolve(self):
        markdown = [ROOT / "README.md", ROOT / "CONTRIBUTING.md"]
        markdown.extend(path for path in (ROOT / "docs").rglob("*.md") if "node_modules" not in path.parts)
        broken = []
        for source in markdown:
            text = source.read_text(encoding="utf-8", errors="replace")
            for raw in re.findall(r"!??\[[^\]]*\]\(([^)]+)\)", text):
                target = raw.split()[0].strip("<>")
                if not target or target.startswith(("#", "http:", "https:", "mailto:", "data:")):
                    continue
                local = target.split("#", 1)[0]
                if local and not (source.parent / local).resolve().exists():
                    broken.append((source.relative_to(ROOT).as_posix(), target))
        self.assertEqual(broken, [])


if __name__ == "__main__":
    unittest.main()

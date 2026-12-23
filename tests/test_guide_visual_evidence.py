"""Keep published guide screenshots tied to their selected frame and caption."""
import json
import re
from pathlib import Path
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs/guide.md"
INSTALLATION = ROOT / "docs/installation.md"


def image_links(path):
    text = path.read_text(encoding="utf-8")
    return {target: alt for alt, target in re.findall(r"!\[([^\]]*)\]\(([^)]+)\)", text)}


class GuideVisualEvidenceTests(unittest.TestCase):
    def test_setup_images_show_the_selected_template_and_manifest_row(self):
        links = image_links(INSTALLATION)
        expected = {
            "images/development-menu-ko.png": ("Development menu", (324, 85)),
            "images/development-menu-ja.png": ("Development menu", (545, 128)),
            "images/development-menu-en.png": ("Development menu", (445, 128)),
            "images/manifest-picker-ko.png": ("manifest", (716, 448)),
        }
        for language, size in (("ko", (695, 429)), ("ja", (1366, 857)), ("en", (1366, 857))):
            expected[f"images/new-plugin-dialog-{language}.png"] = ("Figma Design", size)
            expected[f"images/custom-ui-template-{language}.png"] = ("Custom UI", size)
        for target, (phrase, size) in expected.items():
            with self.subTest(target=target):
                self.assertIn(target, links)
                self.assertIn(phrase, links[target])
                with Image.open(ROOT / "docs" / target) as image:
                    self.assertEqual(image.size, size)

        # The selected Custom UI template has a green selection mark in its third card.
        for language in ("ko", "ja", "en"):
            with Image.open(ROOT / f"docs/images/custom-ui-template-{language}.png") as image:
                mark = [round(value * image.width / 695) for value in (470, 105, 515, 140)]
                selected = image.crop(mark).convert("RGB")
                green = sum(1 for r, g, b in selected.get_flattened_data()
                            if g > 140 and g > r * 1.35 and g > b * 1.15)
                self.assertGreater(green, 40, language)

        # The manifest picker frames the selected file row across the dialog.
        with Image.open(ROOT / "docs/images/manifest-picker-ko.png") as image:
            row = image.crop((8, 94, 706, 119)).convert("RGB")
            blue = sum(1 for r, g, b in row.get_flattened_data()
                       if b > 160 and b > g * 1.1 and b > r * 1.2)
            self.assertGreater(blue, 5000)

        # The new-plugin dialog presents Figma Design as a choice; it does not show it selected.
        for language in ("ko", "ja", "en"):
            with Image.open(ROOT / f"docs/images/new-plugin-dialog-{language}.png") as image:
                green = sum(1 for r, g, b in image.convert("RGB").get_flattened_data()
                            if g > 140 and g > r * 1.35 and g > b * 1.15)
                self.assertEqual(green, 0, language)

    def test_guides_reference_every_retained_documentation_image(self):
        referenced = set(image_links(GUIDE)) | set(image_links(INSTALLATION))
        assets = {
            p.relative_to(ROOT / "docs").as_posix()
            for p in (ROOT / "docs/images").iterdir()
            if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}
        }
        self.assertEqual(assets, referenced)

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

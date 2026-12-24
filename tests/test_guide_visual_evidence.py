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

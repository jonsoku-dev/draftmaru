"""Keep public guide entrypoints and historical-document boundaries source-bound."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GuideSourceContractTests(unittest.TestCase):
    def test_current_docs_are_version_neutral_and_follow_manifest_pair(self):
        self._assert_version_neutral_install_contract(ROOT)

        # The same instructions remain correct for the real major candidate.
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp)
            for relative in ("plugin.json", ".codex-plugin/plugin.json", "README.md", "docs/installation.md"):
                target = fixture / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / relative).read_bytes())
            for relative in ("plugin.json", ".codex-plugin/plugin.json"):
                path = fixture / relative
                manifest = json.loads(path.read_text(encoding="utf-8"))
                manifest["version"] = "1.0.0"
                path.write_text(json.dumps(manifest), encoding="utf-8")
            self._assert_version_neutral_install_contract(fixture)

    def _assert_version_neutral_install_contract(self, root):
        primary = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
        codex = json.loads((root / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(codex["version"], primary["version"])
        readme = (root / "README.md").read_text(encoding="utf-8")
        self.assertIn("docs/guide.md", readme)
        self.assertIn("docs/installation.md", readme)
        installation = (root / "docs/installation.md").read_text(encoding="utf-8")
        self.assertIn("RELEASE_TAG=vX.Y.Z", installation)
        self.assertNotRegex(installation, r"(?:--branch|--ref|checkout) v\d+\.\d+\.\d+")

    def test_readme_current_product_summary_and_historical_release_label_match_authorities(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        constitution = (ROOT / "CONSTITUTION.md").read_text(encoding="utf-8")
        api = json.loads((ROOT / "library/figma-api/audit/members.json").read_text(encoding="utf-8"))
        catalogue = json.loads((ROOT / "library/figma-api/index.json").read_text(encoding="utf-8"))
        self.assertIn("register **one Draftmaru plugin**", readme)
        self.assertIn("**detects your profile automatically**", readme)
        self.assertIn("**passive viewer**", readme)
        self.assertIn("must match the latest stable release", readme)
        self.assertNotRegex(readme, r"git clone --branch v\d+\.\d+\.\d+")
        audited, catalogued = ({(row["owner"], row["name"], row["signature"]) for row in source["members"]} for source in (api, catalogue))
        self.assertLessEqual(audited, catalogued)
        self.assertIn(f"See what the audit found for {len(audited):,} of the {len(catalogued):,} public Plugin API members. "
                      f"The other {len(catalogued - audited)} came after this report.", readme)
        self.assertIn("The product scope of Draftmaru is Figma Design.", constitution)

    def test_versions_that_this_repository_never_released_are_named_only_for_figma_flow(self):
        moving = re.compile(r'<a id="from-figma-flow"></a>.*?(?=<a id="retire-tasks"></a>)', re.S)
        for name in ("docs/installation.md", "docs/site/docs/dev/llm-access.md", "library/docs-site/dev/llm-access.md", "install.sh", "CONTRIBUTING.md"):
            text = moving.sub("", (ROOT / name).read_text(encoding="utf-8"))
            for line in text.splitlines():
                line = re.sub(r"such as `2\.5\.0`|\"(?:since|tested with) 2\.5\.0\"|(?:Claude Code|Antigravity CLI) [\d.]+", "", line)  # Examples and other programs.
                if re.search(r"(?<![\d.])v?[12]\.\d+\.\d+(?!\.?\d)", line):  # The first release here is 3.0.0.
                    self.assertIn("Figma Flow", line, name)

    def test_the_way_back_to_2x_works_with_and_without_a_copy_of_the_workspace(self):
        installation = (ROOT / "docs/installation.md").read_text(encoding="utf-8")
        steps = installation.split('<a id="back-to-2x"></a>')[1].split("<a id=")[0]
        # 2.7.1 is the last release under the earlier name. It refuses a workspace that Draftmaru has refreshed.
        self.assertIn("curl -fsSL https://raw.githubusercontent.com/jonsoku-dev/figma-flow/v2.7.1/install.sh | sh\n", steps)
        self.assertIn("| sh -s -- --workspace NEW_FOLDER", steps)
        self.assertIn("figma_workspace.py remember --workspace NEW_FOLDER --default", steps)

    def test_api_priority_snapshot_numbers_match_the_pinned_inventory_report(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import api_priority

        guide = (ROOT / "docs/api-priority.md").read_text(encoding="utf-8")
        baseline = api_priority.build(overlays=[])
        current = json.loads(subprocess.check_output(
            [sys.executable, "-B", str(ROOT / "tools/review_api_coverage.py")],
            cwd=ROOT, text=True))
        total = len(json.loads(api_priority.AUDIT.read_text(encoding="utf-8"))["members"])
        remaining = current["remaining_without_live_member_evidence"]

        self.assertIn(f"cover {total - remaining:,} of the {total:,} members, so the queue has {remaining:,} unobserved rows", guide)
        self.assertIn(f"audit alone, with {baseline['source']['unobserved_members']:,} unobserved rows", guide)

    def test_design_type_review_claims_match_its_pinned_graph_and_historical_receipt_node(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import design_type_review_graph

        template = json.loads((ROOT / "library/figma-recipes/design-type-review.graph.json").read_text(encoding="utf-8"))
        observation = json.loads((ROOT / "specs/editable-web/api-observations.json").read_text(encoding="utf-8"))
        doc = (ROOT / "docs/design-type-review.md").read_text(encoding="utf-8")
        generated = design_type_review_graph.build_graph("FILE_KEY", "1:1")
        self.assertEqual((len(generated["nodes"]), len(generated["edges"])), (24, 23))
        self.assertIn("default graph selected 24 nodes and 23 edges", doc)
        self.assertEqual(len(template["priority_members"]), 19)

        nodes = {node["id"]: node for node in observation["nodes"]}
        receipt = nodes["OBS-030-type-creation"]
        self.assertEqual(receipt["source"], "../../docs/design-type-review.md")
        self.assertEqual(receipt["getter_counts"]["success"], 19)
        self.assertRegex(receipt["receipt_sha256"], r"^[0-9a-f]{64}$")
        member_edges = [edge for edge in observation["edges"]
                        if edge["from"] == receipt["id"] and edge["type"] == "observed member"]
        self.assertEqual(len(member_edges), 19)
        self.assertTrue(all(edge["to"].startswith("member:") and edge["to"] in nodes
                            for edge in member_edges))
        self.assertIn("The metadata contains the 19 exact API member IDs", doc)

    def test_component_property_authoring_example_matches_the_canonical_recipe_payload(self):
        doc = (ROOT / "docs/component-property-authoring.md").read_text(encoding="utf-8")
        graph = json.loads((ROOT / "library/figma-recipes/design-examples.graph.json").read_text(encoding="utf-8"))
        payload = next(node["values"] for node in graph["nodes"]
                       if node["id"] == "payload:declared-component-properties")
        button = payload["components"]["button"]
        self.assertEqual(button["properties"]["ShowLabel"]["type"], "BOOLEAN")
        self.assertEqual(button["properties"]["Symbol"]["type"], "INSTANCE_SWAP")
        self.assertEqual(button["properties"]["Symbol"]["preferred_values"], [
            {"component": "symbol", "variant": "circle"},
            {"component": "symbol", "variant": "square"},
        ])
        for token in ("BOOLEAN", "INSTANCE_SWAP", "property_values", "preferred_values", "512 component nodes"):
            self.assertIn(token, doc)
        self.assertTrue((ROOT / "tests/fixtures/declared-component-properties.json").is_file())

    def test_historical_design_observation_graph_counts(self):
        service = json.loads((ROOT / "specs/design-inspection/service-observations.json").read_text(encoding="utf-8"))
        values = json.loads((ROOT / "specs/design-inspection/value-observations.json").read_text(encoding="utf-8"))
        editable = json.loads((ROOT / "specs/editable-web/api-observations.json").read_text(encoding="utf-8"))
        responsive = json.loads((ROOT / "specs/responsive-web/api-observations.json").read_text(encoding="utf-8"))
        editable_graph = json.loads((ROOT / "specs/editable-web/graph.json").read_text(encoding="utf-8"))
        responsive_graph = json.loads((ROOT / "specs/responsive-web/graph.json").read_text(encoding="utf-8"))

        service_row = next(node for node in service["nodes"] if node["id"] == "OBS-SERVICES-032")
        service_counts = service_row["getter_counts"]
        self.assertEqual(service_counts, {"success": 241, "unavailable": 15, "runtime-error": 13})
        value_row = next(node for node in values["nodes"] if node["id"] == "OBS-native-value-61015a9cc0ad5b7a")
        self.assertEqual(value_row["getter_counts"]["success"], 62)

        editable_obs = [node for node in editable["nodes"] if node["id"].startswith("OBS-030-")]
        bulk_calls = sum(node.get("getter_counts", {}).get("success", 0) for node in editable_obs
                         if node["id"] != "OBS-030-type-creation")
        type_calls = next(node["getter_counts"]["success"] for node in editable_obs
                          if node["id"] == "OBS-030-type-creation")
        self.assertEqual((bulk_calls, type_calls), (253, 19))
        self.assertEqual(sum(node["type"] == "screen" for node in editable_graph["nodes"]), 4)

        responsive_obs = [node for node in responsive["nodes"] if node["id"].startswith("OBS-responsive-api-batch-")]
        totals = {key: sum(node["getter_counts"].get(key, 0) for node in responsive_obs)
                  for key in ("success", "unavailable", "unsupported", "blocked")}
        self.assertEqual(totals, {"success": 473, "unavailable": 10, "unsupported": 5, "blocked": 0})
        self.assertEqual(sum(node["type"] == "figma" for node in responsive_graph["nodes"]), 54)

    def test_web_observation_and_capture_commands_match_public_cli_help(self):
        native = ROOT / "tools/native_edit.py"
        for kind, doc_name in (("web-carousel", "web-carousel-input.md"),
                               ("web-tabs", "web-tabs-input.md"),
                               ("web-disclosure", "web-disclosure-input.md")):
            with self.subTest(kind=kind):
                doc = (ROOT / "docs" / doc_name).read_text(encoding="utf-8")
                self.assertIn(f"tools/native_edit.py {kind}", doc)
                result = subprocess.run([sys.executable, "-B", str(native), kind, "--help"],
                                        cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for option in ("--graph", "--observations", "--out"):
                    self.assertIn(option, result.stdout)

        capture_doc = (ROOT / "docs/web-design-capture.md").read_text(encoding="utf-8")
        source_help = subprocess.run([sys.executable, "-B", str(ROOT / "tools/web_design_source.py"), "--help"],
                                     cwd=ROOT, capture_output=True, text=True)
        edit_help = subprocess.run([sys.executable, "-B", str(native), "web-design", "--help"],
                                   cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(source_help.returncode, 0, source_help.stdout + source_help.stderr)
        self.assertEqual(edit_help.returncode, 0, edit_help.stdout + edit_help.stderr)
        for option in ("--capture", "--assets", "--id", "--title", "--out"):
            self.assertIn(option, source_help.stdout)
            self.assertIn(option, capture_doc)
        for option in ("--graph", "--file-key", "--page-id", "--preview-width", "--out"):
            self.assertIn(option, edit_help.stdout)
            self.assertIn(option, capture_doc)

    def test_html_asset_map_guide_matches_the_consumed_contract_and_schema_versions(self):
        doc = (ROOT / "docs/html-asset-map.md").read_text(encoding="utf-8")
        contract = json.loads((ROOT / "tools/input-effect-contract.json").read_text(encoding="utf-8"))
        for field in contract["assetMap"]["manifestFields"] + contract["assetMap"]["pageCaptureFields"] + contract["assetMap"]["entryFields"]:
            self.assertIn(f'"{field}"', doc)
        self.assertIn(contract["assetMap"]["schema"], doc)
        self.assertIn(contract["records"]["output"], doc)
        for version in contract["records"]["previousReadable"]:
            self.assertIn(version, doc)
        self.assertIn("It never performs HTTP requests", doc)

    def test_historical_visual_observations_stay_sanitized(self):
        record = json.loads((ROOT / "specs/editable-web/historical-visual-observations.json").read_text(encoding="utf-8"))
        by_id = {item["id"]: item for item in record["observations"]}
        self.assertEqual(record["schema"], "figma-flow-historical-visual-observations-v1")
        self.assertFalse(record["rawScreenshotsIncluded"])
        self.assertFalse(record["sourceArtifactsIncluded"])
        self.assertIn("original browser and Figma screenshots are unavailable", record["sourceScreenshotsNote"])

        old = by_id["web-fidelity-0321"]
        self.assertFalse(old["sourceScreenshotsIncluded"])
        for screen in old["screens"]:
            self.assertTrue(screen["applyReusedFrame"])
            self.assertTrue(screen["applyReuseGraphSha256Matches"])

        new = by_id["web-svg-fidelity-0322"]
        self.assertFalse(new["sourceScreenshotsIncluded"])
        totals = new["totals"]
        self.assertEqual(totals["originalSvgBytes"], 32140)
        self.assertEqual(totals["normalizedSvgBytes"], 31922)
        self.assertEqual(new["nativeReadback"]["preview"]["bytes"], 73070)
        self.assertTrue(new["nativeReadback"]["applyReusedFrame"])
        self.assertTrue(new["nativeReadback"]["applyReuseGraphSha256Matches"])

    def test_historical_visual_nodes_are_summaries_not_live_render_witnesses(self):
        graph = json.loads((ROOT / "specs/editable-web/graph.json").read_text(encoding="utf-8"))
        nodes = {node["id"]: node for node in graph["nodes"]}
        summaries = {
            "OBS-HISTORICAL-WEB-FIDELITY-0321": "historical-visual-observations.json#/observations/0",
            "OBS-HISTORICAL-WEB-SVG-FIDELITY-0322": "historical-visual-observations.json#/observations/1",
        }
        for identity, source in summaries.items():
            self.assertEqual(nodes[identity]["type"], "reference")
            self.assertEqual(nodes[identity]["status"], "observed")
            self.assertEqual(nodes[identity]["source"], source)
            self.assertFalse(any(edge["to"] == identity and edge["type"] in {"rendered as", "observed in"}
                                 for edge in graph["edges"]))
        actual = {(edge["from"], edge["to"], edge["type"]) for edge in graph["edges"]}
        self.assertIn(("AC-WEB-TRACKING-NATIVE", "OBS-HISTORICAL-WEB-FIDELITY-0321", "summarized in"), actual)
        self.assertIn(("AC-WEB-SVG-FILTER", "OBS-HISTORICAL-WEB-SVG-FIDELITY-0322", "summarized in"), actual)
        self.assertTrue(any(edge["from"] == "AC-WEB-TRACKING-NATIVE" and edge["type"] == "checked by"
                            for edge in graph["edges"]))
        self.assertTrue(any(edge["from"] == "AC-WEB-SVG-FILTER" and edge["type"] == "checked by"
                            for edge in graph["edges"]))

    def test_contribution_release_commands_match_the_current_cli(self):
        text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
        self.assertIn("tools/release_archive.py --ref", text)
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/release_archive.py"), "--help"],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for option in ("--repo", "--ref", "--archive"):
            self.assertIn(option, result.stdout)

    def test_guide_procedure_assets_resolve(self):
        for guide in (ROOT / "docs/guide.md", ROOT / "docs/installation.md"):
            text = guide.read_text(encoding="utf-8")
            for target in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text):
                if target.startswith(("http:", "https:")):
                    continue
                self.assertTrue((guide.parent / target.split("#", 1)[0]).resolve().is_file(), target)

    def test_installation_covers_every_method_and_the_setup_without_computer_use(self):
        text = (ROOT / "docs/installation.md").read_text(encoding="utf-8")
        for anchor in ("method-marketplace", "method-pinned", "method-clone", "method-zip", "method-personal",
                       "method-catalog", "method-other-hosts", "register-workspace", "automatic-startup", "updates"):
            self.assertIn(f'<a id="{anchor}"></a>', text)
        marketplace = json.loads((ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
        self.assertIn(f"codex plugin add {marketplace['plugins'][0]['name']}@{marketplace['name']}", text)
        self.assertIn("## Connect Figma without Computer Use", text)

    def test_rd06_documented_native_read_witness_commands_run(self):
        for script in ("rd06_fresh_read.cjs", "rd06_reject_partial.cjs", "rd06_summary_coverage.cjs"):
            with self.subTest(script=script):
                result = subprocess.run(["node", str(ROOT / "tests" / script)],
                                        cwd=ROOT, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_rd07_and_rd09_documented_command_witnesses_run(self):
        for script in ("rd07_transport_move.cjs", "rd09_audit_log.cjs"):
            with self.subTest(script=script):
                result = subprocess.run(["node", str(ROOT / "tests" / script)],
                                        cwd=ROOT, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

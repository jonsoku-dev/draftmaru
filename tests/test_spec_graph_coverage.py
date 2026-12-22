import json
import tempfile
import unittest
from pathlib import Path

from tools.spec_graph_coverage import check


class SpecGraphCoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.feature = self.root / "specs" / "sample"
        self.feature.mkdir(parents=True)
        (self.root / "src.py").write_text("# source\n", encoding="utf-8")
        (self.root / "test.py").write_text("# test\n", encoding="utf-8")
        self.graph_rel = "specs/sample/graph.json"
        self.graph_path = self.root / self.graph_rel
        self.graph = {"version": 1, "nodes": [
            {"id": "REQ-X", "type": "requirement", "title": "Requirement", "status": "observed"},
            {"id": "AC-X", "type": "acceptance", "title": "Criterion", "status": "verified", "source": "../../test.py"},
            {"id": "CODE-X", "type": "code", "title": "Implementation", "status": "verified", "source": "../../src.py"},
            {"id": "TEST-X", "type": "test", "title": "Verification", "status": "verified", "source": "../../test.py"},
        ], "edges": [
            {"from": "REQ-X", "to": "AC-X", "type": "accepted by"},
            {"from": "REQ-X", "to": "CODE-X", "type": "implemented by"},
            {"from": "AC-X", "to": "TEST-X", "type": "checked by"},
            {"from": "CODE-X", "to": "TEST-X", "type": "verified by"},
        ]}
        self.write_graph()
        (self.root / "specs" / "graph-roots.json").write_text(json.dumps({"version": 1, "roots": [{"path": self.graph_rel, "role": "canonical-feature-graph"}]}), encoding="utf-8")
        (self.root / "specs" / "README.md").write_text(
            "[graph-roots.json](graph-roots.json)\n[Sample](sample/graph.json)\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def write_graph(self):
        self.graph_path.write_text(json.dumps(self.graph), encoding="utf-8")

    def codes(self):
        return {item["code"] for item in check(self.root)}

    def test_exercised_module_alone_does_not_establish_acceptance(self):
        self.graph['edges'] = [e for e in self.graph['edges'] if e['from'] != 'AC-X']
        self.graph['edges'].append({'from':'AC-X','to':'CODE-X','type':'exercised through'})
        self.write_graph()
        self.assertIn('acceptance-no-test', self.codes())
        self.graph['edges'].append({'from':'AC-X','to':'TEST-X','type':'checked by'})
        self.write_graph()
        self.assertNotIn('acceptance-no-test', self.codes())

    def test_accepts_connected_graph_without_requiring_id_duplication_in_prose(self):
        self.assertEqual([], check(self.root))

    def test_detects_missing_registered_graph_and_empty_specs_root(self):
        self.graph_path.unlink()
        self.assertIn("registered-graph-missing", self.codes())
        (self.root / "specs").rename(self.root / "specs.saved")
        self.assertIn("missing-specs-root", self.codes())

    def test_checks_source_path_on_any_node_and_rejects_escape(self):
        self.graph["nodes"][0]["source"] = "../../../../outside.txt"
        self.write_graph()
        self.assertIn("unsafe-source-path", self.codes())

    def test_rejects_typed_endpoint_mismatch_and_accepts_indirect_test_chain(self):
        self.graph["edges"].remove({"from": "AC-X", "to": "TEST-X", "type": "checked by"})
        self.graph["edges"] += [
            {"from": "AC-X", "to": "CODE-X", "type": "evaluated by"},
            {"from": "REQ-X", "to": "TEST-X", "type": "appears on"},
        ]
        self.write_graph()
        codes = self.codes()
        self.assertIn("typed-edge-mismatch", codes)
        # indirect path AC -> code -> test remains a valid evidence chain.
        self.assertNotIn("acceptance-no-test", codes)

    def test_only_explicit_definition_ids_are_required_in_graph(self):
        spec = self.feature / "spec.md"
        spec.write_text("- **REQ-MISSING** — Defined requirement.\n\nRelated to REQ-ALSO-MISSING in prose.\n", encoding="utf-8")
        self.write_graph()
        findings = check(self.root)
        declared = [item for item in findings if item["code"] == "declared-spec-id-unmapped"]
        self.assertEqual([item["identity"] for item in declared], ["REQ-MISSING"])

    def test_screen_and_prose_references_must_resolve_to_graph_ids(self):
        spec = self.feature / "screen-spec.md"
        spec.write_text("`SCR-MISSING` links to `AC-MISSING` and `REQ-X`.\n", encoding="utf-8")
        findings = check(self.root)
        missing = [item["identity"] for item in findings if item["code"] == "referenced-spec-id-unmapped"]
        self.assertEqual(["AC-MISSING", "SCR-MISSING"], missing)

    def test_legacy_typed_convention_mismatch_is_advisory_not_blocking(self):
        self.graph["edges"].append({"from": "TEST-X", "to": "CODE-X", "type": "verified by"})
        self.write_graph()
        finding = next(item for item in check(self.root) if item["code"] == "typed-edge-mismatch")
        self.assertEqual(finding["severity"], "advisory")

    def test_empty_registry_and_unregistered_graph_are_reported(self):
        registry = self.root / "specs" / "graph-roots.json"
        registry.write_text(json.dumps({"version": 1, "roots": []}), encoding="utf-8")
        findings = check(self.root)
        codes = {item["code"] for item in findings}
        self.assertIn("empty-root-registry", codes)
        self.assertIn("unregistered-graph", codes)

    def test_feature_index_resolves_links_and_lists_every_canonical_root(self):
        readme = self.root / "specs" / "README.md"
        readme.write_text("[graph-roots.json](graph-roots.json)\n", encoding="utf-8")
        self.assertIn("root-not-indexed", self.codes())

        readme.write_text(
            "[graph-roots.json](graph-roots.json)\n"
            "[Sample](sample/graph.json)\n"
            "[Missing](does-not-exist.md)\n", encoding="utf-8")
        codes = self.codes()
        self.assertNotIn("root-not-indexed", codes)
        self.assertIn("broken-index-link", codes)

    def test_registry_and_index_problems_are_reported_before_any_graph(self):
        registry = self.root / "specs/graph-roots.json"
        readme = self.root / "specs/README.md"
        entry = {"path": self.graph_rel, "role": "canonical-feature-graph"}
        for text, code in (("{", "invalid-root-registry"), ('{"version": 2, "roots": []}', "unsupported-root-registry"),
                           ("[]", "unsupported-root-registry")):
            with self.subTest(text=text):
                registry.write_text(text)
                self.assertEqual([code], [item["code"] for item in check(self.root)])
        for extra, code in (({"path": self.graph_rel}, "invalid-root-entry"), ({**entry, "path": "../specs/a/graph.json"}, "unsafe-root-entry"),
                            ({**entry, "path": "docs/graph.json"}, "unsafe-root-entry"), (entry, "duplicate-root-entry")):
            with self.subTest(extra=extra):
                registry.write_text(json.dumps({"version": 1, "roots": [entry, extra]}))
                self.assertEqual([code], [item["code"] for item in check(self.root)])
        registry.write_text(json.dumps({"version": 1, "roots": [entry]}))
        readme.write_text("[graph-roots.json](graph-roots.json)\n[Sample](sample/graph.json)\n"
                          "[Web](https://example.com) [Top](#top) [Out](../../outside.md)\n")
        self.assertEqual([("unsafe-index-link", "specs/README.md:3")], [(item["code"], item["source"]) for item in check(self.root)])
        readme.write_text("[Sample](sample/graph.json)\n")
        self.assertEqual({"registry-not-indexed"}, self.codes())
        readme.unlink()
        self.assertEqual({"registry-not-indexed", "root-not-indexed"}, self.codes())

    def test_each_malformed_node_and_edge_has_its_own_finding(self):
        def node(**changes):
            return lambda graph: graph["nodes"][2].update(changes)

        def edge(value):
            return lambda graph: graph["edges"].append(value)
        for change, code in (
                (lambda graph: graph["nodes"].append({"title": "No id"}), "invalid-node"),
                (lambda graph: graph["nodes"].append(graph["nodes"][2]), "duplicate-id"),
                (lambda graph: graph["nodes"][2].pop("status"), "invalid-node-fields"),
                (node(type="module"), "invalid-node-type"), (node(title=""), "invalid-node-title"),
                (node(status="done"), "invalid-status"), (node(status=3), "invalid-status"), (node(status=["verified"]), "invalid-status"),
                (node(source=None), "verified-source-missing"), (node(status="observed", source=" "), "invalid-source"),
                (node(source="mailto:owner"), "unsupported-source"), (node(source="#section"), "unsupported-source"),
                (node(source="//host/file"), "unsupported-source"), (node(source="../../gone.py"), "missing-source-target"),
                (node(source="https://example.com/code"), "external-source-unverified"),
                (edge({"from": "REQ-X", "to": "CODE-X"}), "invalid-edge"), (edge({"from": "REQ-X", "to": "GONE", "type": "depends-on"}), "dangling-edge"),
                (lambda graph: graph["edges"].pop(0), "requirement-unaccepted"), (lambda graph: graph["edges"].pop(0), "acceptance-unowned"),
                (lambda graph: graph["edges"].pop(1), "requirement-no-code-path"), (lambda graph: graph.update(edges=None), "unsupported-schema")):
            with self.subTest(code=code):
                original = json.dumps(self.graph)
                change(self.graph)
                self.write_graph()
                self.assertIn(code, self.codes())
                self.graph = json.loads(original)
        self.graph_path.write_text("{")
        self.assertEqual({"invalid-graph"}, self.codes())

    def test_a_render_receipt_belongs_to_one_screen_and_frame_pair(self):
        pin = "a" * 64
        size = {"width": 390, "height": 844}
        self.graph["nodes"] += [
            {"id": "SCR-X", "type": "screen", "title": "Screen", "status": "observed"},
            {"id": "SCR-Y", "type": "screen", "title": "Other screen", "status": "observed"},
            {"id": "FIG-X", "type": "figma", "title": "Frame", "status": "observed", "frame_width": 390, "frame_height": 844}]
        self.graph["edges"] += [{"from": "SCR-X", "to": "FIG-X", "type": "rendered as"}] + [
            {"from": source, "to": "TEST-X", "type": "observed in"} for source in ("SCR-X", "FIG-X", "SCR-Y")]
        self.write_graph()
        unpaired = [item["message"] for item in check(self.root) if item["code"] == "unpaired-render-observation"]
        self.assertIn("SCR-Y names a render observation without its screen and native frame.", unpaired)
        self.assertTrue(any(message.startswith("SCR-X and FIG-X require matching dimensions") for message in unpaired), unpaired)


if __name__ == "__main__":
    unittest.main()

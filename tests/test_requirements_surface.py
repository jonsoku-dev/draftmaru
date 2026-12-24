"""Behavioral checks for the shipped requirements and evidence inventories."""
import json
import unittest
from pathlib import Path
from urllib.parse import urlparse

from tools.spec_graph_coverage import check as check_spec_graphs


ROOT = Path(__file__).resolve().parents[1]
PARITY_CONTROL_IDS = {
    "nav.tasks", "nav.history", "workspace.history-task-filter", "nav.codex",
    "workspace.task-filters", "profile.declare-plan-seat", "workspace.locale",
    "import.import", "import.fresh-existing-choice", "import.read-export", "import.sync",
    "import.open-source-preview", "review.create", "review.save-readback",
    "review.select-direction", "graph.read", "graph.readback-download", "graph.summary-read",
    "graph.apply", "graph.apply-subset", "graph.diagnostics-download", "workspace.asset-inventory",
    "workspace.carousel-select", "workspace.carousel-open-present", "chat.prepare-send",
    "chat.selection-info", "chat.copy-open", "figma.open-file-select-target",
    "figma.login-authorize", "figma.select-known-node", "figma.launch-plugin-session",
    "figma.present-prototype", "figma.visual-canvas-review", "figma.manual-target-choice",
}
OBSERVATION_ROOT_IDS = {
    "specs/design-inspection/scene-observations.json": {
        "OBS-scene-api-fixtures-stable0", "OBS-scene-owned-writes-v032",
        "OBS-scene-api-extra-after-services-v032", "OBS-scene-instance-main-component-read-v032",
        "OBS-scene-owned-component-reads-v032", "OBS-scene-owned-instance-list-blocked-v032",
        "OBS-scene-final-safe-properties-v032",
    },
    "specs/design-inspection/service-observations.json": {"OBS-SERVICES-032"},
    "specs/design-inspection/value-observations.json": {"OBS-native-value-61015a9cc0ad5b7a"},
    "specs/editable-web/api-observations.json": {
        "OBS-030-api-first", "OBS-030-api-2", "OBS-030-api-3", "OBS-030-vector-first",
        "OBS-030-vector-next", "OBS-030-type-creation",
    },
    "specs/graph-review/api-observations.json": {
        "OBS-DESIGN-first-70", "OBS-DESIGN-next-20", "OBS-DESIGN-all-90",
        "OBS-DESIGN-repeat-70", "OBS-DESIGN-nine-first", "OBS-DESIGN-nine-last",
        "OBS-DESIGN-nine-complete", "OBS-FIGJAM", "OBS-SLIDES",
    },
    "specs/responsive-web/api-observations.json": {
        "OBS-responsive-api-batch-0", "OBS-responsive-api-batch-1",
        "OBS-responsive-api-batch-2", "OBS-responsive-api-batch-3",
    },
}
OBSERVATION_SCOPE_MARKERS = {
    "specs/design-inspection/scene-observations.json": {
        "OBS-scene-api-fixtures-stable0": "public graph omits node IDs and returned values",
        "OBS-scene-owned-writes-v032": "passed and restored",
        "OBS-scene-api-extra-after-services-v032": "owned Design fixture page",
        "OBS-scene-instance-main-component-read-v032": "linked state from the owned instance",
        "OBS-scene-owned-component-reads-v032": "Unowned instance results were excluded",
        "OBS-scene-owned-instance-list-blocked-v032": "No API-member observation was recorded",
        "OBS-scene-final-safe-properties-v032": "Values and fixture node IDs remain private",
    },
    "specs/design-inspection/service-observations.json": {
        "OBS-SERVICES-032": "Raw values remain private",
    },
    "specs/design-inspection/value-observations.json": {
        "OBS-native-value-61015a9cc0ad5b7a": '"union_coverage"',
    },
    "specs/editable-web/api-observations.json": {
        "OBS-030-api-first": "Registered plugin read on a typed Design selection",
        "OBS-030-api-2": "Registered plugin read on a typed Design selection",
        "OBS-030-api-3": "Registered plugin read on a typed Design selection",
        "OBS-030-vector-first": "Registered plugin read on a typed Design selection",
        "OBS-030-vector-next": "Registered plugin read on a typed Design selection",
        "OBS-030-type-creation": "same graph selected the same component on repeat",
    },
    "specs/graph-review/api-observations.json": {
        "OBS-DESIGN-first-70": "읽기 전용 게터",
        "OBS-DESIGN-next-20": "읽기 전용 게터",
        "OBS-DESIGN-all-90": "읽기 전용 게터",
        "OBS-DESIGN-repeat-70": "읽기 전용 게터",
        "OBS-DESIGN-nine-first": "읽기 전용 게터",
        "OBS-DESIGN-nine-last": "읽기 전용 게터",
        "OBS-DESIGN-nine-complete": "읽기 전용 게터",
        "OBS-FIGJAM": "반복 실행 후 수량을 보존했다",
        "OBS-SLIDES": "반복 실행 시 같은 덱을 선택하고 노드 수를 보존했다",
    },
    "specs/responsive-web/api-observations.json": {
        f"OBS-responsive-api-batch-{i}": "Bounded native Figma Plugin API getter batch" for i in range(4)
    },
}


class RequirementsSurfaceTests(unittest.TestCase):
    def test_registered_source_and_acceptance_declarations_remain_closed(self):
        findings = check_spec_graphs(ROOT)
        blocking = [item for item in findings if item.get("severity", "blocker") not in {"advisory", "warning", "info"}]
        self.assertEqual([], blocking)
        self.assertFalse(any(item["code"] in {"declared-spec-id-unmapped", "referenced-spec-id-unmapped", "missing-source-target", "requirement-unaccepted", "acceptance-unowned", "acceptance-no-test"} for item in findings))

    def test_agent_instructions_retain_codex_and_design_acceptance_boundaries(self):
        instructions = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("git config core.hooksPath .githooks", instructions.split("\n## ", 1)[0])
        scope = instructions.split("## Product scope", 1)[1].split("## Run the tests", 1)[0]
        for claim in (
            "Do not add chat input, task management, profile forms or a second approval to the Figma panel.",
            "to acceptance criteria in the canonical graph.",
            "Do not add code, menus, SDK generators or test apps for other editors.",
            "must work without Computer Use and host hooks",
        ):
            self.assertIn(claim, scope)
        self.assertIn("tools/test_env.py", instructions.split("## Run the tests", 1)[1])
        self.assertTrue((ROOT / "specs/codex-relay/spec.md").is_file())
        self.assertTrue((ROOT / "specs/design-specialization/spec.md").is_file())

    def test_product_constitution_retains_admission_and_runtime_claims(self):
        constitution = (ROOT / "CONSTITUTION.md").read_text(encoding="utf-8")
        self.assertIn("The product scope of Draftmaru is Figma Design.", constitution)
        self.assertIn("Record the relations between requirements, screens, components, states, code and observations in the canonical graph.", constitution)
        self.assertIn("The plugin detects the account, file, page and run mode automatically.", constitution)
        self.assertIn('editorType: ["figma"]', constitution)
        self.assertIn("Do not add the official Figma MCP as a required dependency or an execution path.", constitution)

    def test_alignment_example_rules_match_the_written_measurement_contract(self):
        rules = json.loads((ROOT / "specs/alignment-audit/owned-workspace.rules.json").read_text(encoding="utf-8"))
        self.assertEqual("main[data-ready='true'] .data-table", rules["readySelector"])
        self.assertEqual({"app-heading-start", "package-column-start"}, {group["id"] for group in rules["groups"]})
        table = next(group for group in rules["groups"] if group["id"] == "package-column-start")
        self.assertEqual(("x", "start", ".data-table thead th:first-child", [".data-table tbody tr > :first-child"], 0.5),
                         (table["axis"], table["edge"], table["anchor"], table["targets"], table["tolerance"]))
        contract = (ROOT / "specs/alignment-audit/spec.md").read_text(encoding="utf-8")
        self.assertIn("At 320px and 400px, the baseline deviation is at most 0.5px", contract)

    def test_live_change_contract_preserves_no_write_and_no_sla_limits(self):
        spec = (ROOT / "specs/live-change-sync/spec.md").read_text(encoding="utf-8")
        self.assertIn("An event does not prove the previous value or who made the change.", spec)
        self.assertIn("It applies to the local graph and web module and never writes to Figma.", spec)
        self.assertIn("It is not a subsecond notice or a continuous-running SLA.", spec)
        self.assertIn("If the queue result is uncertain, the same batch is not sent again automatically.", spec)

    def test_codex_relay_spec_keeps_dialogue_approval_and_task_authority_in_codex(self):
        spec = (ROOT / "specs/codex-relay/spec.md").read_text(encoding="utf-8")
        self.assertIn("The current Codex conversation is where the user makes requests, chooses a direction, approves, asks for background and receives results.", spec)
        self.assertIn("The plugin home shows status and has no chat, settings form or task buttons.", spec)
        self.assertIn("The relay keeps no conversation with the user and no approval record of its own.", spec)
        self.assertIn("[Linked requirements](graph.json)", spec)

    def test_profile_contract_keeps_plan_declaration_distinct_from_capability(self):
        spec = (ROOT / "specs/local-profile-init/spec.md").read_text(encoding="utf-8")
        self.assertIn("The user asks for work without entering a plan or seat", spec)
        self.assertIn("The User object that Figma exposes has no field for plan, billing state, seat or file write permission.", spec)
        self.assertIn("User input and automatic observations are stored under separate keys.", spec)
        self.assertIn("`devInspect` turns on only in actual `dev/inspect`.", spec)

    def test_privacy_page_names_the_account_data_that_the_panel_reads(self):
        fields = json.loads((ROOT / "library/figma-profile/policy.json").read_text(encoding="utf-8"))["contextFields"]
        # A new account field needs its own words on the page.
        self.assertEqual({"id", "name"}, {field for source, field in fields.values() if source == "user"})
        page = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
        reads, stores = page.split("\n## What it stores", 1)
        stores, sends = stores.split("\n## What leaves your computer", 1)
        self.assertIn("It also reads the ID and the name of your Figma account", reads)
        self.assertIn("the plugin storage holds the ID and the name of your Figma account", stores)
        self.assertIn("also print the ID of your Figma account, and a plan and seat if you set them, but not your name", sends)

    def test_pre_figma_review_contract_does_not_claim_visual_acceptance(self):
        spec = (ROOT / "specs/pre-figma-quality/spec.md").read_text(encoding="utf-8")
        self.assertIn("does not create an aesthetic score", spec)
        self.assertIn("no generated candidates, design assets, Figma inspection, browser/runtime evidence, or visual-quality certification", spec)
        self.assertIn("blocked/unverified", spec)

    def test_design_specialization_requires_a_real_design_use_path(self):
        spec = (ROOT / "specs/design-specialization/spec.md").read_text(encoding="utf-8")
        self.assertIn("a path from requirement to Design use, implementation and acceptance evidence", spec)
        self.assertIn("allows only Design/default.", spec)
        self.assertIn("Collecting official declarations or passing compilation is never recorded as a real observation.", spec)
        self.assertIn("rerun the feature in a real Design file and link the evidence in the graph.", spec)

    def test_readable_spec_contract_keeps_graph_canonical_and_copy_source_bound(self):
        spec = (ROOT / "specs/readable-specifications/spec.md").read_text(encoding="utf-8")
        self.assertIn("Human-readable purpose, journey, first action, behavior, precondition, result, and failure/limits may be recorded only when supported by the source.", spec)
        self.assertIn("graph.json` owns relationships and status", spec)
        self.assertIn("screen-spec.md` is a projection keyed by graph IDs", spec)
        self.assertIn("Stale getters cannot count as current.", spec)

    def test_startup_contract_keeps_stale_runtime_and_native_proof_boundaries(self):
        spec = (ROOT / "specs/startup-freshness/spec.md").read_text(encoding="utf-8")
        self.assertIn("An installed version that resembles a known release does not prove repository identity.", spec)
        self.assertIn("filesystem, package, or server version is insufficient.", spec)
        self.assertIn("Retirement neither re-admits stale inputs nor authorizes execution.", spec)
        self.assertIn("a source test does not substitute for them", spec)

    def test_activity_contract_separates_history_from_acceptance_and_authority(self):
        spec = (ROOT / "specs/workspace-activity/spec.md").read_text(encoding="utf-8")
        self.assertIn("Codex delivers the history and check results; the registered viewer shows only the current status.", spec)
        self.assertIn("State counts are not an acceptance rate for the whole product.", spec)
        self.assertIn("It does not certify the authority of the Python control journal, current native values or cloud storage.", spec)
        self.assertIn("Registering a graph node does not claim a successful run.", spec)

    def test_interactive_web_specs_keep_observed_transitions_and_exclusions(self):
        carousel = (ROOT / "specs/interactive-web/carousel.md").read_text(encoding="utf-8")
        self.assertIn("5,000 ms timer", carousel)
        self.assertIn("Dragging the page outside the rail does not change the page.", carousel)
        self.assertIn("dynamic progress bar and native scroll inertia are not reproduced with the same timing or path.", carousel)
        tabs = (ROOT / "specs/interactive-web/tabs.md").read_text(encoding="utf-8")
        self.assertIn("an unobserved transition", tabs)
        self.assertIn("Click the unobserved third tab", tabs)
        disclosure = (ROOT / "specs/interactive-web/disclosure.md").read_text(encoding="utf-8")
        self.assertIn("single-collapsible", disclosure)
        self.assertIn("directed traversal cannot reach from `initialState`", disclosure)
        self.assertIn("combinations of the other 3 questions", disclosure)

    def test_feature_index_resolves_local_links_and_lists_registered_graphs(self):
        findings = check_spec_graphs(ROOT)
        index_findings = [item for item in findings if item["code"] in {"broken-index-link", "unsafe-index-link", "root-not-indexed", "registry-not-indexed"}]
        self.assertEqual([], index_findings)
        index = (ROOT / "specs/README.md").read_text(encoding="utf-8")
        self.assertIn("That registry, rather than every directory beneath `specs/`, defines which graph roots are required", index)
        self.assertIn("Evidence collections such as `design-inspection/` and the case inventory in `regression-program/` have different roles", index)
        self.assertIn("It is not a product relationship graph.", index)

    def test_observation_inventories_preserve_graph_identity_and_sources(self):
        for relative, expected_root_ids in OBSERVATION_ROOT_IDS.items():
            path = ROOT / relative
            with self.subTest(path=path.relative_to(ROOT)):
                inventory = json.loads(path.read_text(encoding="utf-8"))
                nodes = inventory["nodes"]
                identifiers = [node["id"] for node in nodes]
                self.assertEqual(len(identifiers), len(set(identifiers)))
                self.assertTrue(all(isinstance(node.get("source"), str) and node["source"].strip() for node in nodes))
                self.assertTrue(all(isinstance(node.get("detail"), str) and node["detail"].strip() for node in nodes if node.get("type") == "test"))
                for node in nodes:
                    source = urlparse(node["source"])
                    if source.scheme or not source.path:
                        continue
                    target = (path.parent / source.path.split("#", 1)[0]).resolve()
                    self.assertTrue(target.exists(), f"{node['id']} points to missing local source {node['source']}")
                known = set(identifiers)
                self.assertTrue(all(edge["from"] in known and edge["to"] in known for edge in inventory["edges"]))
                observation_roots = {node["id"]: node for node in nodes if node.get("type") == "test"}
                self.assertEqual(expected_root_ids, set(observation_roots))
                for node in observation_roots.values():
                    self.assertIn(OBSERVATION_SCOPE_MARKERS[relative][node["id"]], node.get("detail", ""))
                    if node.get("observed_at"):
                        self.assertRegex(node["observed_at"], r"^\d{4}-\d\d-\d\dT")
                    else:
                        self.assertFalse(urlparse(node["source"]).scheme, "an untimed observation must cite a local source")
                    if node.get("receipt_sha256"):
                        self.assertRegex(node["receipt_sha256"], r"^[0-9a-f]{64}$")
                if relative.endswith("scene-observations.json"):
                    blocked = observation_roots["OBS-scene-owned-instance-list-blocked-v032"]
                    self.assertEqual("blocked", blocked["status"])
                    self.assertIn("No API-member observation was recorded", blocked["detail"])
                if relative.endswith("value-observations.json"):
                    self.assertIn('"graph_sha256"', observation_roots["OBS-native-value-61015a9cc0ad5b7a"]["detail"])
                    self.assertIn('"policy_sha256"', observation_roots["OBS-native-value-61015a9cc0ad5b7a"]["detail"])
                if relative.endswith("graph-review/api-observations.json"):
                    self.assertIn("21개", observation_roots["OBS-FIGJAM"]["detail"])
                    self.assertIn("21장", observation_roots["OBS-SLIDES"]["detail"])

    def test_panel_parity_inventory_keeps_each_control_and_evidence_limits(self):
        inventory = json.loads((ROOT / "specs/codex-relay/parity-inventory.json").read_text(encoding="utf-8"))
        description = (ROOT / "specs/codex-relay/parity.md").read_text(encoding="utf-8")
        items = inventory["items"]
        identifiers = [item["id"] for item in items]
        categories = set(inventory["categories"])
        self.assertTrue(items)
        self.assertEqual(len(identifiers), len(set(identifiers)))
        self.assertEqual(PARITY_CONTROL_IDS, set(identifiers))
        self.assertTrue(all(item["currentStatus"] in categories for item in items))
        self.assertTrue(all(item.get("evidence") and item.get("limits") for item in items))
        self.assertTrue(all(item.get("legacySurface") and item.get("action") for item in items))
        self.assertTrue(all(item.get("codexPath") for item in items if item["currentStatus"] != "figma_runtime_or_direct_interaction"))
        for item in items:
            for reference in item["evidence"]:
                path, _, _ = reference.partition(":")
                if path.startswith(("tools/", "panel-ui/", "figma-bridge/", "docs/", "library/")):
                    self.assertTrue((ROOT / path).exists(), f"{item['id']} points to missing evidence source {path}")
        self.assertIn("does not claim", inventory["scope"]["runtimeBoundary"])
        self.assertIn("source inventory", description)
        self.assertIn("not a claim that an old screenshot or a CLI parser option proves a live native operation", description)

    def _assert_passed_case_rules(self, case):
        if case["status"] == "passed":
            self.assertTrue(case.get("verified_scope"))
            self.assertFalse(case.get("remaining_scope"))
            self.assertTrue(any(evidence.get("availability") != "owner-local-not-shipped" for evidence in case.get("evidence", [])))

    def test_regression_case_inventory_keeps_unique_cases_and_scoped_receipts(self):
        inventory = json.loads((ROOT / "specs/regression-program/cases.json").read_text(encoding="utf-8"))
        cases = inventory["cases"]
        identifiers = [case["id"] for case in cases]
        allowed = set(inventory["status_values"])
        self.assertTrue(cases)
        self.assertEqual(len(identifiers), len(set(identifiers)))
        self.assertEqual({"unverified"}, {case["status"] for case in cases})
        for key in ("source_head", "plan_source_head"):
            revision = inventory[key]
            self.assertRegex(revision, r"^[0-9a-f]{40}$")
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertIn(case["status"], allowed)
                self.assertTrue(case["title"] and case["level"] and case["acceptance"])
                self._assert_passed_case_rules(case)
                for evidence in case.get("evidence", []):
                    self.assertTrue(evidence.get("path"))
                    self.assertRegex(evidence.get("sha256", ""), r"^[0-9a-f]{64}$")
                    self.assertTrue(evidence.get("kind"))
                    self.assertTrue(evidence.get("claim"))
                    self.assertTrue(evidence.get("availability"))

    def test_passed_regression_case_requires_verified_scope_and_shipped_evidence(self):
        valid = {
            "status": "passed",
            "verified_scope": "local-and-figma",
            "remaining_scope": "",
            "evidence": [{"availability": "tracked-in-repo"}],
        }
        self._assert_passed_case_rules(valid)
        for label, bad in (
            ("missing verified_scope", {**valid, "verified_scope": ""}),
            ("nonempty remaining_scope", {**valid, "remaining_scope": "unverified edge"}),
            ("owner-local-only evidence", {**valid, "evidence": [{"availability": "owner-local-not-shipped"}]}),
        ):
            with self.subTest(label=label), self.assertRaises(AssertionError):
                self._assert_passed_case_rules(bad)


if __name__ == "__main__":
    unittest.main()

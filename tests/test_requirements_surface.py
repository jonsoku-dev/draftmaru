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

    def _assert_passed_case_rules(self, case):
        if case["status"] == "passed":
            self.assertTrue(case.get("verified_scope"))
            self.assertFalse(case.get("remaining_scope"))
            self.assertTrue(any(evidence.get("availability") != "owner-local-not-shipped" for evidence in case.get("evidence", [])))

if __name__ == "__main__":
    unittest.main()

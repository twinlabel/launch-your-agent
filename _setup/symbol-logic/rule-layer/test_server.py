"""Registry and tool-level tests for the read-only Regulations MCP, using local stores."""

import unittest
from pathlib import Path

from server import LocalStore, Registry, _run, build_server, parse_pin

HERE = Path(__file__).resolve().parent
TWIN_AGENT = HERE.parent.parent / "TWIN_AGENT"


def registry() -> Registry:
    # Baseline blob names start with "baseline/", so the store root is TWIN_AGENT.
    return Registry(LocalStore(TWIN_AGENT), LocalStore(HERE))


def request(**overrides):
    base = {
        "market": "EU",
        "member_states": [],
        "product_category": "prepacked_food",
        "product_type": "solid_food",
        "assessment_date": "2026-12-01",
        "pin": {},
        "label_elements": [],
    }
    base.update(overrides)
    return base


class RegistryTests(unittest.TestCase):
    def test_unpinned_request_resolves_latest_versions(self):
        result = registry().get_label_requirements(request())
        self.assertEqual(result["rule_layer_version"], "v001")
        self.assertIn("EU/food_nonalcoholic_beverages@v", result["baseline_version"])
        self.assertIn("EU/cross_category@v", result["baseline_version"])

    def test_pinned_baseline_is_echoed_in_canonical_form(self):
        reg = registry()
        latest = reg.get_label_requirements(request())["baseline_version"]
        pins = {"baseline_version": latest, "rule_layer_version": "v001"}
        result = reg.get_label_requirements(request(pin=pins))
        self.assertEqual(result["baseline_version"], latest)

    def test_missing_pinned_baseline_fails_closed(self):
        pins = {"baseline_version": "EU/food_nonalcoholic_beverages@v999"}
        result = _run(lambda: registry().get_label_requirements(request(pin=pins)))
        self.assertEqual(result["status"], "assessment_unavailable")

    def test_missing_pinned_rule_layer_fails_closed(self):
        result = _run(lambda: registry().get_label_requirements(request(pin={"rule_layer_version": "v999"})))
        self.assertEqual(result["status"], "assessment_unavailable")

    def test_unknown_category_is_unsupported(self):
        result = _run(lambda: registry().get_label_requirements(request(product_category="dairy")))
        self.assertEqual(result["status"], "unsupported_request")

    def test_get_rule_returns_rule_with_parent_record(self):
        reg = registry()
        rule_id = reg.get_label_requirements(request(include_drafts=True))["draft_rules"][0]["rule_id"]
        result = reg.get_rule(rule_id)
        self.assertEqual(result["rule"]["rule_id"], rule_id)
        self.assertEqual(result["parent_record"]["record_id"], result["rule"]["parent_record_id"])

    def test_get_rule_not_found(self):
        self.assertEqual(registry().get_rule("no-such-rule")["status"], "not_found")

    def test_get_record_and_search(self):
        reg = registry()
        found = reg.search_requirements(market="EU", limit=1)
        self.assertGreater(found["count"], 0)
        self.assertIn("effective_or_deadline_date", found["records"][0])
        record_id = found["records"][0]["record_id"]
        self.assertEqual(reg.get_record(record_id)["record"]["record_id"], record_id)
        self.assertEqual(reg.get_record("no-such-record")["status"], "not_found")

    def test_get_record_history_lists_each_version_containing_the_record(self):
        result = registry().get_record("EU-food_nonalcoholic_beverages-fic-mandatory-particulars")
        versions = [h["version"] for h in result["history"]]
        self.assertIn("v001", versions)
        self.assertTrue(all(h["record"]["record_id"] == result["record"]["record_id"] for h in result["history"]))

    def test_baseline_status_lists_cells_and_rule_versions(self):
        status = registry().baseline_status()
        cells = {c["cell"] for c in status["cells"]}
        self.assertIn("EU/food_nonalcoholic_beverages", cells)
        self.assertEqual(status["rule_layer_versions"]["EU/food_nonalcoholic_beverages"], "v001")

    def test_parse_pin_rejects_malformed_value(self):
        with self.assertRaises(Exception):
            parse_pin("EU/food_nonalcoholic_beverages")


class ServerTests(unittest.TestCase):
    def test_server_registers_the_five_spec_tools(self):
        server = build_server(registry())
        names = {t.name for t in server._tool_manager.list_tools()}
        self.assertEqual(
            names,
            {"baseline_status", "search_requirements", "get_record", "get_label_requirements", "get_rule"},
        )


if __name__ == "__main__":
    unittest.main()

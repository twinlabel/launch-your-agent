"""Registry and tool-level tests for the read-only Regulations MCP, using local stores."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

import asyncio
import base64

from server import REQUIRED_ROLE, LocalStore, Registry, RequireRole, _run, build_server, parse_pin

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
        self.assertEqual(result["rule_layer_version"], "v002")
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
        reg = registry()
        result = _run(reg, lambda: reg.get_label_requirements(request(pin=pins)))
        self.assertEqual(result["status"], "assessment_unavailable")

    def test_missing_pinned_rule_layer_fails_closed(self):
        reg = registry()
        result = _run(reg, lambda: reg.get_label_requirements(request(pin={"rule_layer_version": "v999"})))
        self.assertEqual(result["status"], "assessment_unavailable")

    def test_unknown_category_is_unsupported(self):
        reg = registry()
        result = _run(reg, lambda: reg.get_label_requirements(request(product_category="dairy")))
        self.assertEqual(result["status"], "unsupported_request")

    def test_get_rule_does_not_return_draft_in_prod(self):
        reg = registry()
        rule_id = reg.get_label_requirements(request(include_drafts=True))["draft_rules"][0]["rule_id"]
        self.assertEqual(reg.get_rule(rule_id)["status"], "not_found")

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
        self.assertEqual(status["rule_layer_versions"]["EU/food_nonalcoholic_beverages"], "v002")

    def test_parse_pin_rejects_malformed_value(self):
        with self.assertRaises(Exception):
            parse_pin("EU/food_nonalcoholic_beverages")


class DevModeTests(unittest.TestCase):
    """Dev self-review: a dev/ rule is served only by a dev deployment and never by prod."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        seed = json.loads((HERE / "EU" / "food_nonalcoholic_beverages" / "v001.json").read_text(encoding="utf-8"))
        (root / "EU" / "food_nonalcoholic_beverages").mkdir(parents=True)
        (root / "EU" / "food_nonalcoholic_beverages" / "v001.json").write_text(json.dumps(seed), encoding="utf-8")
        dev_rule = copy.deepcopy(seed["rules"][0])
        dev_rule["rule_id"] = "DEV_SELF_REVIEW_TEST"
        dev_rule["review"] = {"state": "approved", "review_class": "dev_unreviewed", "author_id": "dev1",
                              "reviewer_id": "dev1", "reviewed_at": "2026-11-01",
                              "verified_against": "2026-11-01"}
        dev_rule["severity_basis"] = "proposed"
        dev_dir = root / "dev" / "EU" / "food_nonalcoholic_beverages"
        dev_dir.mkdir(parents=True)
        (dev_dir / "v001.json").write_text(
            json.dumps({"rule_layer_version": "v001", "rules": [dev_rule]}), encoding="utf-8")
        self.rules = LocalStore(root)

    def tearDown(self):
        self.tmp.cleanup()

    def dev_registry(self):
        return Registry(LocalStore(TWIN_AGENT), self.rules, environment="dev")

    def prod_registry(self):
        return Registry(LocalStore(TWIN_AGENT), self.rules, environment="prod")

    def test_dev_deployment_serves_dev_rule_and_names_environment(self):
        reg = self.dev_registry()
        result = _run(reg, lambda: reg.get_rule("DEV_SELF_REVIEW_TEST"))
        self.assertEqual(result["rule"]["rule_id"], "DEV_SELF_REVIEW_TEST")
        self.assertEqual(result["environment"], "dev")

    def test_prod_deployment_never_serves_dev_rule(self):
        reg = self.prod_registry()
        result = _run(reg, lambda: reg.get_rule("DEV_SELF_REVIEW_TEST"))
        self.assertEqual(result["status"], "not_found")
        self.assertEqual(result["environment"], "prod")

    def test_dev_get_rule_marks_unapproved_rule_as_not_served(self):
        seed_id = json.loads((HERE / "EU" / "food_nonalcoholic_beverages" / "v001.json").read_text(encoding="utf-8"))["rules"][0]["rule_id"]
        reg = self.dev_registry()
        result = _run(reg, lambda: reg.get_rule(seed_id))
        self.assertEqual(result["rule"]["review"]["state"], "draft")
        self.assertIs(result["rule"]["served_for_assessment"], False)
        self.assertIn("DRAFT", result["rule"]["draft_warning"])

    def test_dev_get_rule_marks_approved_rule_as_served(self):
        reg = self.dev_registry()
        result = _run(reg, lambda: reg.get_rule("DEV_SELF_REVIEW_TEST"))
        self.assertIs(result["rule"]["served_for_assessment"], True)
        self.assertNotIn("draft_warning", result["rule"])
        self.assertEqual(result["parent_record"]["record_id"], result["rule"]["parent_record_id"])

    def test_prod_get_rule_never_returns_unapproved_rule(self):
        seed_id = json.loads((HERE / "EU" / "food_nonalcoholic_beverages" / "v001.json").read_text(encoding="utf-8"))["rules"][0]["rule_id"]
        reg = self.prod_registry()
        result = _run(reg, lambda: reg.get_rule(seed_id))
        self.assertEqual(result["status"], "not_found")
        self.assertNotIn("rule", result)

    def test_prod_unpinned_version_excludes_dev_layer(self):
        reg = self.prod_registry()
        result = _run(reg, lambda: reg.get_label_requirements(request()))
        self.assertEqual(result["rule_layer_version"], "v001")

    def test_dev_unpinned_version_includes_dev_layer(self):
        reg = self.dev_registry()
        result = _run(reg, lambda: reg.get_label_requirements(request()))
        self.assertEqual(result["rule_layer_version"], "v001+dev-v001")

    def test_dev_approval_replaces_unapproved_top_level_copy(self):
        seed_id = json.loads((HERE / "EU" / "food_nonalcoholic_beverages" / "v001.json").read_text(encoding="utf-8"))["rules"][0]["rule_id"]
        dev_file = Path(self.tmp.name) / "dev" / "EU" / "food_nonalcoholic_beverages" / "v001.json"
        rule = json.loads(dev_file.read_text(encoding="utf-8"))["rules"][0]
        rule["rule_id"] = seed_id
        dev_file.write_text(json.dumps({"rule_layer_version": "v001", "rules": [rule]}), encoding="utf-8")
        reg = self.dev_registry()
        overlay = _run(reg, lambda: reg.get_label_requirements(request()))
        result = _run(reg, lambda: reg.get_rule(seed_id))
        self.assertEqual(overlay["rule_layer_version"], "v001+dev-v001")
        self.assertEqual(result["rule"]["review"]["review_class"], "dev_unreviewed")

    def test_dev_approval_never_replaces_approved_top_level_copy(self):
        top = Path(self.tmp.name) / "EU" / "food_nonalcoholic_beverages" / "v001.json"
        doc = json.loads(top.read_text(encoding="utf-8"))
        doc["rules"][0]["review"] = {"state": "approved", "review_class": "regulatory_reviewer",
                                     "author_id": "a", "reviewer_id": "r1", "reviewed_at": "2026-11-01",
                                     "verified_against": "2026-11-01"}
        top.write_text(json.dumps(doc), encoding="utf-8")
        seed_id = doc["rules"][0]["rule_id"]
        dev_file = Path(self.tmp.name) / "dev" / "EU" / "food_nonalcoholic_beverages" / "v001.json"
        rule = json.loads(dev_file.read_text(encoding="utf-8"))["rules"][0]
        rule["rule_id"] = seed_id
        dev_file.write_text(json.dumps({"rule_layer_version": "v001", "rules": [rule]}), encoding="utf-8")
        reg = self.dev_registry()
        result = _run(reg, lambda: reg.get_label_requirements(request()))
        self.assertEqual(result["status"], "assessment_unavailable")
        self.assertIn("more than one rule layer document", result["reason"])

    def test_prod_rejects_pin_naming_dev_layer(self):
        reg = self.prod_registry()
        pins = {"rule_layer_version": "v001+dev-v001"}
        result = _run(reg, lambda: reg.get_label_requirements(request(pin=pins)))
        self.assertNotEqual(result.get("rule_layer_version"), "v001+dev-v001")
        self.assertIn(result["status"], {"assessment_unavailable", "invalid_request", "unsupported_request"})

    def test_unknown_environment_fails_at_startup(self):
        with self.assertRaises(ValueError):
            Registry(LocalStore(TWIN_AGENT), self.rules, environment="staging")


class RequireRoleTests(unittest.TestCase):
    @staticmethod
    def token(claims):
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        return f"Bearer eyJhbGciOiJub25lIn0.{payload}.sig"

    def call(self, authorization):
        sent = []
        reached = []

        async def inner(scope, receive, send):
            reached.append(True)
            await send({"type": "http.response.start", "status": 200, "headers": []})

        async def send(message):
            sent.append(message)

        headers = [(b"authorization", authorization.encode())] if authorization else []
        scope = {"type": "http", "headers": headers}
        asyncio.run(RequireRole(inner, REQUIRED_ROLE)(scope, None, send))
        return sent[0]["status"], bool(reached)

    def test_user_token_without_app_role_is_rejected(self):
        status, reached = self.call(self.token({"scp": "access_as_user", "aud": "api://x"}))
        self.assertEqual((status, reached), (403, False))

    def test_user_token_with_other_role_is_rejected(self):
        status, reached = self.call(self.token({"roles": ["Something.Else"]}))
        self.assertEqual((status, reached), (403, False))

    def test_token_with_rules_read_role_reaches_app(self):
        status, reached = self.call(self.token({"roles": ["Rules.Read"], "idtyp": "app"}))
        self.assertEqual((status, reached), (200, True))

    def test_missing_or_malformed_authorization_is_rejected(self):
        self.assertEqual(self.call(None), (403, False))
        self.assertEqual(self.call("Bearer not-a-jwt"), (403, False))
        self.assertEqual(self.call("Basic abc"), (403, False))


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

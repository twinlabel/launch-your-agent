import copy
import json
import unittest
from pathlib import Path

from rule_layer import (
    AssessmentUnavailable,
    Baseline,
    UnsupportedRequest,
    get_label_requirements,
    load_rule_file,
    validate_rule,
)

HERE = Path(__file__).resolve().parent
BASELINE_DIR = HERE.parent.parent / "TWIN_AGENT" / "baseline"
FIC_RECORD = "EU-food_nonalcoholic_beverages-fic-mandatory-particulars"
PPWR_UPCOMING = "EU-cross_category-ppwr-harmonised-material-label"
CROSS_RECORD = "EU-cross_category-ppwr-misleading-labels-environmental-claims"
NOW = "2026-12-01T00:00:00Z"
REVIEWERS = {
    "r1": {"reviewer_id": "r1", "reviewer_class": "regulatory_reviewer",
           "scope": {"markets": ["EU"], "baseline_categories": ["food_nonalcoholic_beverages"]},
           "active_from": "2026-01-01", "active_to": None},
}
DEV_REVIEWERS = {
    "dev1": {"reviewer_id": "dev1", "reviewer_class": "dev_unreviewed",
             "scope": {"markets": ["EU"], "baseline_categories": ["food_nonalcoholic_beverages"]},
             "active_from": "2026-01-01", "active_to": None},
}


def load_baseline() -> Baseline:
    cells = {}
    for category_dir in sorted(p for p in (BASELINE_DIR / "EU").glob("*") if p.is_dir()):
        latest = sorted(category_dir.glob("v*.json"))[-1]
        cells[f"EU/{category_dir.name}"] = (latest.stem, json.loads(latest.read_text(encoding="utf-8")))
    return Baseline.from_cells(cells)


def request(**overrides):
    base = {
        "market": "EU",
        "member_states": [],
        "product_category": "prepacked_food",
        "product_type": "solid_food",
        "assessment_date": "2026-12-01",
        "pin": {"baseline_version": None, "rule_layer_version": None},
        "label_elements": [],
    }
    base.update(overrides)
    return base


class SeedRuleLayerTests(unittest.TestCase):
    def setUp(self):
        self.baseline = load_baseline()
        self.version, self.rules = load_rule_file(HERE / "EU/food_nonalcoholic_beverages/v001.json")

    def test_seed_rules_pass_validation_against_real_baseline(self):
        for rule in self.rules:
            with self.subTest(rule=rule["rule_id"]):
                self.assertEqual(validate_rule(rule, self.baseline), [])

    def test_draft_seed_rules_are_not_served_but_listed_as_drafts(self):
        result = get_label_requirements(request(), self.baseline, self.version, self.rules, NOW)
        self.assertEqual(result["rules"], [])
        drafts = get_label_requirements(
            request(include_drafts=True), self.baseline, self.version, self.rules, NOW)["draft_rules"]
        self.assertEqual(len(drafts), 12)
        self.assertIn(f"rule_group_without_approved_rules:{FIC_RECORD}", result["coverage"]["not_covered"])


class FicSeedV002Tests(unittest.TestCase):
    def setUp(self):
        self.baseline = load_baseline()
        self.version, self.rules = load_rule_file(HERE / "EU/food_nonalcoholic_beverages/v002.json")

    def test_v002_rules_validate_and_stay_draft_with_verification_notes(self):
        self.assertEqual(self.version, "v002")
        for rule in self.rules:
            with self.subTest(rule=rule["rule_id"]):
                self.assertEqual(validate_rule(rule, self.baseline), [])
                self.assertEqual(rule["review"]["state"], "draft")
                self.assertIsNotNone(rule["review"]["verified_against"])

    def test_v002_drafts_are_not_served(self):
        result = get_label_requirements(
            request(include_drafts=True), self.baseline, self.version, self.rules, NOW)
        self.assertEqual(result["rules"], [])
        self.assertEqual(len(result["draft_rules"]), 13)

    def test_served_origin_rule_carries_default_result_unchanged(self):
        origin = copy.deepcopy(next(r for r in self.rules if r["rule_id"] == "EU_FIC_ORIGIN"))
        origin["severity_basis"] = "reviewed"
        origin["review"] = {"state": "approved", "review_class": "regulatory_reviewer", "author_id": "a1",
                            "reviewer_id": "r1", "reviewed_at": "2026-11-01", "verified_against": "text v2"}
        result = get_label_requirements(request(), self.baseline, self.version, [origin], NOW, reviewers=REVIEWERS)
        (served,) = result["rules"]
        self.assertEqual(served["default_result"], "needs_review")
        self.assertEqual(served["conditions"], origin["conditions"])

    def test_supplement_is_rejected_on_nutrition_rules(self):
        rule = next(r for r in self.rules if r["rule_id"] == "EU_FIC_NUTRITION_PRESENT")
        rule = copy.deepcopy(rule)
        rule["product_types"] = ["supplement"]
        self.assertTrue(validate_rule(rule, self.baseline))


class EnginePassThroughTests(unittest.TestCase):
    def setUp(self):
        self.baseline = load_baseline()
        self.base = {
            "rule_id": "EU_TEST_PASS_THROUGH",
            "parent_record_id": FIC_RECORD,
            "market": "EU", "member_states": [], "product_category": "prepacked_food",
            "product_types": ["solid_food"], "requirement": "test", "applies_to": ["name_of_food"],
            "check": {"type": "presence", "evaluator": "element_present", "params": {}},
            "severity": "major", "severity_basis": "reviewed", "required_action": "add_element",
            "citation": {"regulation": "x", "article": "1", "source_url": "https://example.org/x"},
            "conditions": [], "exemptions": [{"type": "t", "articles": "16(1)", "description": "d", "evaluable": False}],
            "default_result": {"result": "needs_review", "reason": "not evaluated"},
            "review": {"state": "approved", "review_class": "regulatory_reviewer", "author_id": "a1",
                       "reviewer_id": "r1", "reviewed_at": "2026-11-01", "verified_against": "text v1"},
            "confidence": "high", "supersedes": None,
        }

    def test_exemptions_and_default_result_pass_through_unevaluated(self):
        result = get_label_requirements(request(), self.baseline, "v002", [self.base], NOW, reviewers=REVIEWERS)
        (served,) = result["rules"]
        self.assertEqual(served["exemptions"], self.base["exemptions"])
        self.assertEqual(served["default_result"], self.base["default_result"])
        self.assertNotIn("evaluator_result", served)

    def test_rule_without_default_result_does_not_gain_one(self):
        rule = copy.deepcopy(self.base)
        del rule["default_result"]
        result = get_label_requirements(request(), self.baseline, "v002", [rule], NOW, reviewers=REVIEWERS)
        self.assertNotIn("default_result", result["rules"][0])

    def test_same_field_of_vision_is_registered_and_reports_needs_review(self):
        rule = copy.deepcopy(self.base) | {"rule_id": "EU_TEST_FOV",
                                            "check": {"type": "layout", "evaluator": "same_field_of_vision", "params": {}}}
        self.assertEqual(validate_rule(rule, self.baseline), [])
        result = get_label_requirements(request(), self.baseline, "v002", [rule], NOW, reviewers=REVIEWERS)
        (served,) = result["rules"]
        self.assertEqual(served["evaluator_result"],
                         {"result": "needs_review", "reason": "field-of-vision geometry not defined"})
        self.assertTrue(served["needs_review"])
        self.assertNotIn("evaluator_unregistered", served["flags"])


class ApplicabilityTests(unittest.TestCase):
    def setUp(self):
        self.baseline = load_baseline()
        self.rule = {
            "rule_id": "EU_TEST_APPROVED",
            "parent_record_id": FIC_RECORD,
            "market": "EU", "member_states": [], "product_category": "prepacked_food",
            "product_types": ["solid_food"], "requirement": "test", "applies_to": ["claims"],
            "check": {"type": "presence", "evaluator": "element_present", "params": {}},
            "severity": "blocking", "severity_basis": "reviewed", "required_action": "add_element",
            "citation": {"regulation": "x", "article": "1", "source_url": "https://example.org/x"},
            "conditions": [], "exemptions": [],
            "review": {"state": "approved", "review_class": "regulatory_reviewer", "author_id": "a1",
                       "reviewer_id": "r1", "reviewed_at": "2026-11-01", "verified_against": "text v1"},
            "confidence": "high", "supersedes": None,
        }

    def test_approved_rule_is_served_and_upcoming_parent_is_forthcoming_only(self):
        upcoming = self.rule | {"rule_id": "EU_TEST_UPCOMING", "parent_record_id": PPWR_UPCOMING}
        result = get_label_requirements(request(), self.baseline, "v001", [self.rule, upcoming], NOW,
                                        reviewers=REVIEWERS)
        self.assertEqual([r["rule_id"] for r in result["rules"]], ["EU_TEST_APPROVED"])
        self.assertIn(PPWR_UPCOMING, [f["record_id"] for f in result["forthcoming"]])

    def test_null_parent_date_goes_to_forthcoming_not_served(self):
        baseline = load_baseline()
        baseline.records[self.rule["parent_record_id"]].update(
            {"effective_or_deadline_date": None, "date_not_confirmed": True})
        result = get_label_requirements(request(), baseline, "v001", [self.rule], NOW, reviewers=REVIEWERS)
        self.assertEqual(result["rules"], [])
        self.assertIn(self.rule["parent_record_id"], [f["record_id"] for f in result["forthcoming"]])

    def test_unconfirmed_parent_date_goes_to_forthcoming_not_served(self):
        baseline = load_baseline()
        baseline.records[self.rule["parent_record_id"]]["date_not_confirmed"] = True
        result = get_label_requirements(request(), baseline, "v001", [self.rule], NOW, reviewers=REVIEWERS)
        self.assertEqual(result["rules"], [])
        reasons = {f["record_id"]: f["reason"] for f in result["forthcoming"]}
        self.assertEqual(reasons[self.rule["parent_record_id"]], "date_not_confirmed")

    def test_drafts_are_never_served_even_when_requested(self):
        draft = copy.deepcopy(self.rule)
        draft["rule_id"] = "EU_TEST_DRAFT"
        draft["review"] = {"state": "draft", "author_id": "a1", "reviewer_id": None,
                           "reviewed_at": None, "verified_against": None}
        result = get_label_requirements(request(include_drafts=True), self.baseline, "v001", [draft], NOW,
                                        reviewers=REVIEWERS)
        self.assertEqual(result["rules"], [])
        self.assertEqual([r["rule_id"] for r in result["draft_rules"]], ["EU_TEST_DRAFT"])
        self.assertTrue(all(r["draft"] for r in result["draft_rules"]))

    def test_draft_with_unregistered_evaluator_passes_ci_but_approved_does_not(self):
        draft = copy.deepcopy(self.rule)
        draft["review"] = {"state": "draft", "author_id": "a1", "reviewer_id": None,
                           "reviewed_at": None, "verified_against": None}
        draft["check"]["evaluator"] = "made_up"
        self.assertEqual(validate_rule(draft, self.baseline, REVIEWERS), [])
        approved = copy.deepcopy(self.rule)
        approved["check"]["evaluator"] = "made_up"
        self.assertIn("unregistered evaluator: made_up", validate_rule(approved, self.baseline, REVIEWERS))

    def test_reviewer_missing_from_registry_fails_ci(self):
        self.assertIn("reviewer r1 is not registered", validate_rule(self.rule, self.baseline, {}))

    def test_packaging_type_is_listed_as_ignored_in_coverage(self):
        result = get_label_requirements(request(packaging_type="can"), self.baseline, "v001", [self.rule], NOW,
                                        reviewers=REVIEWERS)
        self.assertEqual(result["coverage"]["ignored_request_fields"], ["packaging_type"])
        result = get_label_requirements(request(), self.baseline, "v001", [self.rule], NOW, reviewers=REVIEWERS)
        self.assertEqual(result["coverage"]["ignored_request_fields"], [])

    def test_rule_carrying_its_own_date_fails_validation(self):
        rule = copy.deepcopy(self.rule)
        rule["effective_or_deadline_date"] = "2025-01-01"
        self.assertIn("rule must not carry effective_or_deadline_date or date_not_confirmed; "
                      "those live on the parent record (rule may set optional effective_date)",
                      validate_rule(rule, self.baseline))

    def test_approved_rule_without_reviewer_is_not_served(self):
        rule = copy.deepcopy(self.rule)
        rule["review"]["reviewer_id"] = None
        result = get_label_requirements(request(), self.baseline, "v001", [rule], NOW, reviewers=REVIEWERS)
        self.assertEqual(result["rules"], [])
        self.assertIn(f"rule_without_valid_review:{rule['rule_id']}", result["coverage"]["not_covered"])

    def test_author_cannot_self_approve(self):
        rule = copy.deepcopy(self.rule)
        rule["review"]["reviewer_id"] = rule["review"]["author_id"]
        self.assertIn("reviewer must differ from the rule author", validate_rule(rule, self.baseline))
        result = get_label_requirements(request(), self.baseline, "v001", [rule], NOW,
                                        reviewers=REVIEWERS | {"a1": REVIEWERS["r1"] | {"reviewer_id": "a1"}})
        self.assertEqual(result["rules"], [])

    def test_unregistered_evaluator_is_served_as_needs_review(self):
        rule = copy.deepcopy(self.rule)
        rule["check"]["evaluator"] = "made_up"
        result = get_label_requirements(request(), self.baseline, "v001", [rule], NOW, reviewers=REVIEWERS)
        self.assertEqual(result["rules"][0]["flags"], ["evaluator_unregistered"])
        self.assertTrue(result["rules"][0]["needs_review"])
        self.assertIn("unregistered evaluator: made_up", validate_rule(rule, self.baseline))

    def test_confidence_below_high_is_flagged(self):
        rule = copy.deepcopy(self.rule)
        rule["confidence"] = "medium"
        result = get_label_requirements(request(), self.baseline, "v001", [rule], NOW, reviewers=REVIEWERS)
        self.assertIn("confidence_below_high", result["rules"][0]["flags"])

    def test_unmapped_product_category_is_rejected(self):
        with self.assertRaises(UnsupportedRequest):
            get_label_requirements(request(product_category="cross_category"),
                                   self.baseline, "v001", [self.rule], NOW)

    def test_approved_rule_requires_reviewer_and_reviewed_severity(self):
        bad = copy.deepcopy(self.rule)
        bad["review"]["reviewer_id"] = None
        bad["severity_basis"] = "proposed"
        errors = validate_rule(bad, self.baseline)
        self.assertIn("approved rule missing review.reviewer_id", errors)
        self.assertIn("approved regulatory_reviewer rule must have severity_basis 'reviewed'", errors)

    def test_pinned_version_mismatch_is_unavailable(self):
        with self.assertRaises(AssessmentUnavailable):
            get_label_requirements(
                request(pin={"baseline_version": "999", "rule_layer_version": None}),
                self.baseline, "v001", [self.rule], NOW, reviewers=REVIEWERS)

    def test_uncovered_product_types_are_surfaced_even_when_narrowed(self):
        result = get_label_requirements(
            request(product_type="beverage"), self.baseline, "v001", [self.rule], NOW, reviewers=REVIEWERS)
        self.assertEqual(result["rules"], [])
        self.assertIn("product_type_without_approved_rules:beverage", result["coverage"]["not_covered"])

    def test_alcohol_and_supplement_are_not_covered_by_the_mapping(self):
        for product_type in ("alcoholic_beverage", "supplement"):
            with self.subTest(product_type=product_type):
                result = get_label_requirements(
                    request(product_type=product_type), self.baseline, "v001", [self.rule], NOW,
                    reviewers=REVIEWERS)
                self.assertEqual(result["rules"], [])
                self.assertIn(f"product_type_outside_mapping:{product_type}", result["coverage"]["not_covered"])

    def test_unknown_product_type_flags_and_uncovered_member_state_is_reported(self):
        result = get_label_requirements(
            request(product_type="unknown", member_states=["SE"]),
            self.baseline, "v001", [self.rule], NOW, reviewers=REVIEWERS)
        self.assertEqual(result["rules"][0]["flags"], ["product_type_unknown"])
        self.assertIn("member_state_rules:SE", result["coverage"]["not_covered"])


class DevSelfReviewTests(unittest.TestCase):
    def setUp(self):
        self.baseline = load_baseline()
        self.rule = {
            "rule_id": "EU_TEST_DEV", "parent_record_id": FIC_RECORD,
            "market": "EU", "member_states": [], "product_category": "prepacked_food",
            "product_types": ["solid_food"], "requirement": "test", "applies_to": ["claims"],
            "check": {"type": "presence", "evaluator": "element_present", "params": {}},
            "severity": "major", "severity_basis": "proposed", "required_action": "add_element",
            "citation": {"regulation": "x", "article": "1", "source_url": "https://example.org/x"},
            "conditions": [], "exemptions": [],
            "review": {"state": "approved", "review_class": "dev_unreviewed", "author_id": "dev1",
                       "reviewer_id": "dev1", "reviewed_at": "2026-11-01", "verified_against": "text v1"},
            "confidence": "high", "supersedes": None,
        }

    def test_dev_self_approval_passes_the_review_gate(self):
        self.assertEqual(validate_rule(self.rule, self.baseline, DEV_REVIEWERS), [])

    def test_dev_approval_must_keep_proposed_severity(self):
        rule = copy.deepcopy(self.rule)
        rule["severity_basis"] = "reviewed"
        self.assertIn("approved dev_unreviewed rule must have severity_basis 'proposed'",
                      validate_rule(rule, self.baseline, DEV_REVIEWERS))

    def test_reviewer_class_must_match_the_review_class(self):
        rule = copy.deepcopy(self.rule)
        rule["review"]["review_class"] = "regulatory_reviewer"
        rule["review"]["author_id"] = "a1"
        rule["severity_basis"] = "reviewed"
        self.assertIn("reviewer dev1 is dev_unreviewed, but the rule is approved as regulatory_reviewer",
                      validate_rule(rule, self.baseline, DEV_REVIEWERS))

    def test_prod_never_serves_or_lists_dev_approvals(self):
        result = get_label_requirements(request(include_drafts=True), self.baseline, "v001", [self.rule], NOW,
                                        reviewers=DEV_REVIEWERS, environment="prod")
        self.assertEqual(result["rules"], [])
        self.assertEqual(result["draft_rules"], [])
        self.assertEqual(result["environment"], "prod")
        self.assertFalse(result["unreviewed_rules_served"])

    def test_dev_serves_dev_approval_with_banner_and_proposed_severity(self):
        result = get_label_requirements(request(), self.baseline, "v001", [self.rule], NOW,
                                        reviewers=DEV_REVIEWERS, environment="dev")
        (served,) = result["rules"]
        self.assertEqual(served["banner"], "Unreviewed rules — development only")
        self.assertEqual(served["review_class"], "dev_unreviewed")
        self.assertEqual(served["severity_basis"], "proposed")
        self.assertIn("unreviewed_dev_only", served["flags"])
        self.assertEqual(result["environment"], "dev")
        self.assertTrue(result["unreviewed_rules_served"])
        self.assertEqual(result["coverage"]["rules_by_review_class"],
                         {"regulatory_reviewer": 0, "dev_unreviewed": 1})

    def test_regulatory_rules_carry_no_banner(self):
        rule = copy.deepcopy(self.rule)
        rule["review"] = {"state": "approved", "review_class": "regulatory_reviewer", "author_id": "a1",
                          "reviewer_id": "r1", "reviewed_at": "2026-11-01", "verified_against": "text v1"}
        rule["severity_basis"] = "reviewed"
        result = get_label_requirements(request(), self.baseline, "v001", [rule], NOW,
                                        reviewers=REVIEWERS | DEV_REVIEWERS, environment="dev")
        self.assertNotIn("banner", result["rules"][0])
        self.assertFalse(result["unreviewed_rules_served"])

    def test_unknown_environment_is_rejected(self):
        with self.assertRaises(ValueError):
            get_label_requirements(request(), self.baseline, "v001", [self.rule], NOW, environment="staging")


if __name__ == "__main__":
    unittest.main()

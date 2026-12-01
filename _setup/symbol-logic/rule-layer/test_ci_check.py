import copy
import json
import unittest
from pathlib import Path

from ci_check import approved_logins, check_rule_files, load_baseline, parse_reviews, pr_approval_errors
from test_rule_layer import DEV_REVIEWERS, REVIEWERS, load_baseline as load_fixture_baseline

SEED = Path(__file__).resolve().parent / "EU" / "food_nonalcoholic_beverages" / "v001.json"
REVIEWERS_WITH_LOGIN = {"r1": {**REVIEWERS["r1"], "github_login": "reviewer-one"}}
ALL_REVIEWERS = REVIEWERS_WITH_LOGIN | DEV_REVIEWERS


def approved_rule(**overrides):
    rule = {
        "rule_id": "EU_TEST",
        "check": {"evaluator": "cell_present"},
        "review": {"state": "approved", "review_class": "regulatory_reviewer", "author_id": "a1",
                   "reviewer_id": "r1", "reviewed_at": "2026-11-01", "verified_against": "2026-11-01"},
        "severity_basis": "reviewed",
    }
    rule.update(overrides)
    return rule


class ParseReviewsTests(unittest.TestCase):
    def test_concatenated_pages_are_all_read(self):
        text = '[{"id": 1, "user": {"login": "a"}, "state": "APPROVED"}]\n[{"id": 2, "user": {"login": "b"}, "state": "COMMENTED"}]'
        self.assertEqual([r["id"] for r in parse_reviews(text)], [1, 2])


class ApprovedLoginsTests(unittest.TestCase):
    def test_later_changes_requested_overrides_earlier_approval(self):
        reviews = [
            {"id": 1, "user": {"login": "reviewer-one"}, "state": "APPROVED"},
            {"id": 2, "user": {"login": "reviewer-one"}, "state": "CHANGES_REQUESTED"},
        ]
        self.assertEqual(approved_logins(reviews), set())

    def test_latest_approval_counts(self):
        reviews = [
            {"id": 1, "user": {"login": "reviewer-one"}, "state": "CHANGES_REQUESTED"},
            {"id": 2, "user": {"login": "reviewer-one"}, "state": "APPROVED"},
        ]
        self.assertEqual(approved_logins(reviews), {"reviewer-one"})


class PrApprovalTests(unittest.TestCase):
    def test_approved_rule_without_pr_approval_fails(self):
        errors = pr_approval_errors(approved_rule(), REVIEWERS_WITH_LOGIN, set())
        self.assertEqual(len(errors), 1)

    def test_approved_rule_with_registered_reviewer_approval_passes(self):
        self.assertEqual(pr_approval_errors(approved_rule(), REVIEWERS_WITH_LOGIN, {"reviewer-one"}), [])

    def test_draft_needs_no_pr_approval(self):
        rule = approved_rule()
        rule["review"]["state"] = "draft"
        self.assertEqual(pr_approval_errors(rule, REVIEWERS_WITH_LOGIN, set()), [])


class CheckRuleFilesTests(unittest.TestCase):
    def setUp(self):
        self.baseline = load_fixture_baseline()

    def write_rule_file(self, root, rules):
        path = root / "EU" / "food_nonalcoholic_beverages" / "v001.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"rules": rules}), encoding="utf-8")
        return path

    def test_approved_rule_with_unregistered_evaluator_fails(self):
        import tempfile
        seed = json.loads(SEED.read_text(encoding="utf-8"))["rules"][0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rule = copy.deepcopy(seed)
            rule["review"] = approved_rule()["review"]
            rule["check"]["evaluator"] = "made_up"
            self.write_rule_file(root, [rule])
            problems = check_rule_files(root, self.baseline, REVIEWERS_WITH_LOGIN)
            self.assertTrue(any("unregistered evaluator" in p for p in problems), problems)

    def write_at(self, root, rel_parts, rules):
        path = root.joinpath(*rel_parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"rules": rules}), encoding="utf-8")
        return path

    @staticmethod
    def dev_rule(**overrides):
        review = {"state": "approved", "review_class": "dev_unreviewed", "author_id": "a1",
                  "reviewer_id": "dev1", "reviewed_at": "2026-11-01", "verified_against": "2026-11-01"}
        return approved_rule(review=review, severity_basis="proposed", **overrides)

    def test_dev_unreviewed_rule_outside_dev_folder_fails(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_at(root, ["EU", "food", "v001.json"], [self.dev_rule()])
            problems = check_rule_files(root, self.baseline, ALL_REVIEWERS)
            self.assertTrue(any("outside the dev folder" in p for p in problems), problems)

    def test_regulatory_rule_inside_dev_folder_fails(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_at(root, ["dev", "EU", "food", "v001.json"], [approved_rule()])
            problems = check_rule_files(root, self.baseline, ALL_REVIEWERS)
            self.assertTrue(any("may only hold dev_unreviewed" in p for p in problems), problems)

    def test_file_outside_market_category_depth_fails(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_at(root, ["EU", "v001.json"], [approved_rule()])
            problems = check_rule_files(root, self.baseline, ALL_REVIEWERS)
            self.assertTrue(any("outside MARKET/category" in p for p in problems), problems)

    def test_production_fails_approved_dev_unreviewed_rule(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_at(root, ["dev", "EU", "food", "v001.json"], [self.dev_rule()])
            problems = check_rule_files(root, self.baseline, ALL_REVIEWERS, production=True)
            self.assertTrue(any("cannot be part of a production release" in p for p in problems), problems)

    def test_dev_release_allows_approved_dev_unreviewed_rule(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_at(root, ["dev", "EU", "food", "v001.json"], [self.dev_rule()])
            problems = check_rule_files(root, self.baseline, ALL_REVIEWERS, production=False)
            self.assertFalse(any("production release" in p or "dev folder" in p for p in problems), problems)

    def test_dev_self_approval_needs_no_pr_approval_under_dev(self):
        self.assertEqual(pr_approval_errors(self.dev_rule(), ALL_REVIEWERS, set(), in_dev=True), [])

    def test_dev_self_approval_outside_dev_still_needs_pr_approval(self):
        self.assertEqual(len(pr_approval_errors(self.dev_rule(), ALL_REVIEWERS, set(), in_dev=False)), 1)

    def test_changed_approved_rule_without_pr_approval_fails(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.write_rule_file(root, [approved_rule()])
            problems = check_rule_files(root, self.baseline, REVIEWERS_WITH_LOGIN,
                                        changed={path.resolve()}, logins=set())
            self.assertTrue(any("no PR approval" in p for p in problems), problems)


class RealBaselineTests(unittest.TestCase):
    def test_real_baseline_loads_latest_versions(self):
        baseline = load_baseline(Path(__file__).resolve().parent.parent.parent / "TWIN_AGENT" / "baseline")
        self.assertTrue(baseline.records)


if __name__ == "__main__":
    unittest.main()

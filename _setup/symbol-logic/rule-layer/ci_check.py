"""CI gate for rule-layer files. Run on every PR that touches the rule layer; the publish step runs only when this passes.

Checks every rule file against the baseline and the reviewer registry (admin-only storage), and checks that each
changed approved rule was approved on the PR by its registered reviewer's GitHub login. See ../regulations-mcp.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping

from rule_layer import DEV_FOLDER, DEV_UNREVIEWED, Baseline, load_reviewers, validate_rule

HERE = Path(__file__).resolve().parent
DEFAULT_RULE_DIR = HERE
DEFAULT_BASELINE_DIR = HERE.parent.parent / "TWIN_AGENT" / "baseline"


def load_baseline(baseline_dir: Path) -> Baseline:
    """Latest version of every cell under baseline_dir/MARKET/category/."""
    cells = {}
    for cell_dir in sorted(p for p in baseline_dir.glob("*/*") if p.is_dir()):
        latest = sorted(cell_dir.glob("v*.json"))[-1]
        key = f"{cell_dir.parent.name}/{cell_dir.name}"
        cells[key] = (latest.stem, json.loads(latest.read_text(encoding="utf-8")))
    return Baseline.from_cells(cells)


def parse_reviews(text: str) -> list[dict[str, Any]]:
    """`gh api --paginate` prints one JSON array per page, concatenated. Read them all."""
    decoder = json.JSONDecoder()
    reviews: list[dict[str, Any]] = []
    pos = 0
    text = text.strip()
    while pos < len(text):
        page, pos = decoder.raw_decode(text, pos)
        reviews.extend(page)
        while pos < len(text) and text[pos].isspace():
            pos += 1
    return reviews


def approved_logins(reviews: Iterable[Mapping[str, Any]]) -> set[str]:
    """Logins whose most recent review on the PR is APPROVED. A later CHANGES_REQUESTED or DISMISSED overrides."""
    latest: dict[str, str] = {}
    for review in sorted(reviews, key=lambda r: r["id"]):
        login = review.get("user", {}).get("login")
        if login and review.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[login] = review["state"]
    return {login for login, state in latest.items() if state == "APPROVED"}


def pr_approval_errors(rule: Mapping[str, Any], reviewers: Mapping[str, Mapping[str, Any]],
                       logins: set[str], in_dev: bool = False) -> list[str]:
    review = rule.get("review", {})
    # Only files under dev/ may skip the PR approval for a dev_unreviewed self-approval.
    if review.get("state") != "approved":
        return []
    if in_dev and review.get("review_class") == DEV_UNREVIEWED:
        return []
    reviewer = reviewers.get(review.get("reviewer_id"))
    if reviewer is None:
        return []  # Already reported by validate_rule.
    if reviewer.get("github_login") not in logins:
        return [f"no PR approval from registered reviewer {review.get('reviewer_id')} "
                f"({reviewer.get('github_login')})"]
    return []


def check_rule_files(rule_dir: Path, baseline: Baseline, reviewers: Mapping[str, Mapping[str, Any]],
                     changed: set[Path] | None = None, logins: set[str] | None = None,
                     production: bool = False) -> list[str]:
    """Returns one message per problem. `changed` and `logins` together enable the PR approval check.

    Files live at MARKET/category/vNNN.json (regulatory_reviewer only) or dev/MARKET/category/vNNN.json
    (dev_unreviewed only). `production` also fails any approved dev_unreviewed rule, wherever it sits.
    """
    problems: list[str] = []
    for path in sorted(rule_dir.rglob("v*.json")):
        rel = path.relative_to(rule_dir)
        in_dev = rel.parts[0] == DEV_FOLDER
        if len(rel.parts) != (4 if in_dev else 3):
            problems.append(f"{rel}: rule file is outside MARKET/category or dev/MARKET/category")
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for rule in doc["rules"]:
            rid = rule.get("rule_id")
            review_class = rule.get("review", {}).get("review_class")
            if in_dev and review_class != DEV_UNREVIEWED:
                problems.append(f"{rel}: {rid}: dev folder may only hold dev_unreviewed rules")
            if not in_dev and review_class == DEV_UNREVIEWED:
                problems.append(f"{rel}: {rid}: dev_unreviewed rule outside the dev folder")
            if production and rule.get("review", {}).get("state") == "approved" and review_class == DEV_UNREVIEWED:
                problems.append(f"{rel}: {rid}: dev_unreviewed approval cannot be part of a production release")
            for error in validate_rule(rule, baseline, reviewers):
                problems.append(f"{rel}: {rid}: {error}")
            if changed is not None and logins is not None and path.resolve() in changed:
                for error in pr_approval_errors(rule, reviewers, logins, in_dev):
                    problems.append(f"{rel}: {rid}: {error}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reviewers", type=Path, required=True,
                        help="reviewers.json downloaded from admin-only storage")
    parser.add_argument("--rule-dir", type=Path, default=DEFAULT_RULE_DIR)
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE_DIR)
    parser.add_argument("--changed", type=Path, nargs="*", default=None,
                        help="rule files changed in this PR; each approved rule in them needs a PR approval")
    parser.add_argument("--reviews", type=Path, default=None,
                        help="JSON from `gh api repos/OWNER/REPO/pulls/N/reviews --paginate`")
    parser.add_argument("--production", action="store_true",
                        help="fail any approved dev_unreviewed rule; use for every production release")
    args = parser.parse_args(argv)

    reviewers = load_reviewers(json.loads(args.reviewers.read_text(encoding="utf-8")))
    baseline = load_baseline(args.baseline_dir)
    changed = None
    logins = None
    if args.changed is not None:
        changed = {p.resolve() for p in args.changed}
    if args.reviews is not None:
        logins = approved_logins(parse_reviews(args.reviews.read_text(encoding="utf-8")))
    if (changed is None) != (logins is None):
        parser.error("--changed and --reviews must be given together")

    problems = check_rule_files(args.rule_dir, baseline, reviewers, changed, logins, args.production)
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

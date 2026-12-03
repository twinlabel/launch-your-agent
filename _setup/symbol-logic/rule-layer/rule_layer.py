"""Pure rule-layer logic for the Regulations MCP: schema, review gate, applicability and coverage.

No I/O here. The server loads documents and passes them in. See ../regulations-mcp.md.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

SEVERITIES = ("blocking", "major", "minor", "informational")
SEVERITY_BASIS = ("proposed", "reviewed")
REVIEW_STATES = ("draft", "in_review", "approved", "retired")
CONFIDENCES = ("high", "medium", "low")
REVIEW_CLASSES = ("regulatory_reviewer", "dev_unreviewed")
REGULATORY = "regulatory_reviewer"
DEV_UNREVIEWED = "dev_unreviewed"
# The severity basis an approval of each class must record.
CLASS_SEVERITY_BASIS = {REGULATORY: "reviewed", DEV_UNREVIEWED: "proposed"}
# Rule files for dev_unreviewed approvals live under this folder. Only the dev server reads it.
DEV_FOLDER = "dev"
DEV_BANNER = "Unreviewed rules — development only"
ENVIRONMENTS = ("dev", "prod")
UNKNOWN = "unknown"

# Parent statuses that are never returned, not even as forthcoming.
EXCLUDED_PARENT_STATUSES = ("superseded", "repealed")

# Stub evaluators: registered, but they never pass. Served as needs_review with the reason.
STUB_EVALUATORS = {
    "same_field_of_vision": "field-of-vision geometry not defined",
}

# Placeholder registry; the real list must match services/rules/engine.py.
EVALUATORS = frozenset({
    "min_x_height",
    "language_present",
    "element_present",
    "element_present_conditional",
    "allergen_emphasis",
    "nutrition_table_present",
    "nutrition_table_format",
    *STUB_EVALUATORS,
})

# App product_category -> baseline category. Do not rename either side.
PRODUCT_CATEGORY_MAP = {"prepacked_food": "food_nonalcoholic_beverages"}
# Baseline cells whose parent records are in scope for an app category.
CATEGORY_CELLS = {"prepacked_food": ("food_nonalcoholic_beverages", "cross_category")}
# Product types covered by the mapping above.
MAPPED_PRODUCT_TYPES = ("solid_food", "beverage")
# Request fields accepted but not used by the assessment. Listed in coverage when the caller sends them.
IGNORED_REQUEST_FIELDS = ("packaging_type",)
# Product types whose rules live in other baseline categories. Never served; always not covered.
OUTSIDE_MAPPING_PRODUCT_TYPES = {
    "alcoholic_beverage": "alcoholic_beverages_spirits",
    "supplement": "healthcare_adjacent",
}

RULE_REQUIRED_FIELDS = (
    "rule_id", "parent_record_id", "market", "member_states", "product_category", "product_types",
    "requirement", "applies_to", "check", "severity", "severity_basis", "required_action",
    "citation", "conditions", "exemptions", "review", "confidence",
)


class AssessmentUnavailable(Exception):
    """A pinned version is missing or the rule layer is not usable. The caller must not assess."""


class UnsupportedRequest(Exception):
    """The request names a category or product type this server does not map."""


def baseline_categories(product_category: str) -> tuple[str, ...]:
    if product_category not in CATEGORY_CELLS:
        raise UnsupportedRequest(f"unsupported product_category: {product_category}")
    return CATEGORY_CELLS[product_category]


def rule_file_category(product_category: str) -> str:
    if product_category not in PRODUCT_CATEGORY_MAP:
        raise UnsupportedRequest(f"unsupported product_category: {product_category}")
    return PRODUCT_CATEGORY_MAP[product_category]


def _parse_date(value: Any) -> dt.date | None:
    if value is None:
        return None
    return dt.date.fromisoformat(value)


@dataclass(frozen=True)
class Baseline:
    version: str
    records: dict[str, dict[str, Any]]

    @classmethod
    def from_cells(cls, cells: Mapping[str, tuple[str, dict[str, Any]]]) -> "Baseline":
        records: dict[str, dict[str, Any]] = {}
        for key in sorted(cells):
            _, doc = cells[key]
            for record in doc["records"]:
                record_id = record["record_id"]
                if record_id in records:
                    raise AssessmentUnavailable(f"duplicate record_id across cells: {record_id}")
                records[record_id] = record
        version = "+".join(f"{key}@{cells[key][0]}" for key in sorted(cells))
        return cls(version=version, records=records)


def load_rule_file(path: Path) -> tuple[str, list[dict[str, Any]]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc["rule_layer_version"], doc["rules"]


def load_reviewers(doc: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    registry: dict[str, dict[str, Any]] = {}
    for entry in doc.get("reviewers", []):
        reviewer_id = entry["reviewer_id"]
        if reviewer_id in registry:
            raise ValueError(f"duplicate reviewer_id: {reviewer_id}")
        registry[reviewer_id] = entry
    return registry


def schema_errors(rule: Mapping[str, Any], baseline: Baseline) -> list[str]:
    """Structural checks that must pass for a rule file to load. Fail closed on any error."""
    missing = [f for f in RULE_REQUIRED_FIELDS if f not in rule]
    if missing:
        return [f"missing fields: {', '.join(missing)}"]
    errors: list[str] = []
    if "effective_or_deadline_date" in rule or "date_not_confirmed" in rule:
        errors.append("rule must not carry effective_or_deadline_date or date_not_confirmed; "
                      "those live on the parent record (rule may set optional effective_date)")
    if rule["severity"] not in SEVERITIES:
        errors.append(f"invalid severity: {rule['severity']}")
    if rule["severity_basis"] not in SEVERITY_BASIS:
        errors.append(f"invalid severity_basis: {rule['severity_basis']}")
    if rule["confidence"] not in CONFIDENCES:
        errors.append(f"invalid confidence: {rule['confidence']}")
    review = rule["review"]
    if not isinstance(review, dict) or review.get("state") not in REVIEW_STATES:
        errors.append("review.state must be one of " + ", ".join(REVIEW_STATES))
    check = rule["check"]
    if not isinstance(check, dict) or not check.get("type") or not check.get("evaluator") \
            or not isinstance(check.get("params"), dict):
        errors.append("check needs type, evaluator and params")
    citation = rule["citation"]
    if not isinstance(citation, dict) or not all(citation.get(k) for k in ("regulation", "article", "source_url")):
        errors.append("citation needs regulation, article and source_url")
    product_category = rule["product_category"]
    if product_category not in PRODUCT_CATEGORY_MAP:
        errors.append(f"unmapped product_category: {product_category}")
    types = rule["product_types"]
    if not isinstance(types, list) or not types:
        errors.append("product_types must be a non-empty list")
    else:
        outside = [t for t in types if t not in MAPPED_PRODUCT_TYPES]
        if outside:
            errors.append(f"product_types outside the category mapping: {', '.join(outside)}")

    parent = baseline.records.get(rule["parent_record_id"])
    if parent is None:
        errors.append(f"unknown parent_record_id: {rule['parent_record_id']}")
        return errors
    if parent["market"] != rule["market"]:
        errors.append("rule market differs from parent record market")
    mapped = PRODUCT_CATEGORY_MAP.get(product_category)
    if mapped and parent["product_category"] != mapped:
        errors.append(f"parent is in baseline category {parent['product_category']}, "
                      f"rule category maps to {mapped}")
    if "effective_date" in rule:
        try:
            effective = _parse_date(rule["effective_date"])
            parent_date = _parse_date(parent.get("effective_or_deadline_date"))
        except (TypeError, ValueError):
            errors.append("effective_date or parent date is not an ISO date")
        else:
            if parent_date and effective < parent_date:
                errors.append("effective_date may only narrow the parent date, not precede it")
    return errors


def _registry_errors(rule: Mapping[str, Any], reviewer_id: str,
                     reviewers: Mapping[str, Mapping[str, Any]]) -> list[str]:
    if reviewer_id not in reviewers:
        return [f"reviewer {reviewer_id} is not registered"]
    reviewer = reviewers[reviewer_id]
    errors: list[str] = []
    scope = reviewer.get("scope", {})
    review_class = rule["review"].get("review_class")
    if reviewer.get("reviewer_class") not in REVIEW_CLASSES:
        errors.append(f"reviewer {reviewer_id} has no valid reviewer_class")
    elif reviewer["reviewer_class"] != review_class:
        errors.append(f"reviewer {reviewer_id} is {reviewer['reviewer_class']}, "
                      f"but the rule is approved as {review_class}")
    if rule["market"] not in scope.get("markets", []) or \
            PRODUCT_CATEGORY_MAP.get(rule["product_category"]) not in scope.get("baseline_categories", []):
        errors.append(f"reviewer {reviewer_id} is not in scope for this rule")
    day = (rule["review"].get("reviewed_at") or "")[:10]
    active_from, active_to = reviewer.get("active_from"), reviewer.get("active_to")
    if day and (not active_from or day < active_from or (active_to and day > active_to)):
        errors.append(f"reviewer {reviewer_id} is not active on {day}")
    return errors


def review_errors(rule: Mapping[str, Any],
                  reviewers: Mapping[str, Mapping[str, Any]] | None = None) -> list[str]:
    """Review gate for approved rules. Non-approved rules have nothing to gate.

    The runtime passes no registry (reviewers None): it checks the recorded review only, because
    CI checked the registry and the PR approval before the version was published. CI passes the registry.
    """
    review = rule.get("review", {})
    if review.get("state") != "approved":
        return []
    review_class = review.get("review_class")
    if review_class not in REVIEW_CLASSES:
        return ["approved rule must have review_class regulatory_reviewer or dev_unreviewed"]
    errors: list[str] = []
    expected_basis = CLASS_SEVERITY_BASIS[review_class]
    if rule.get("severity_basis") != expected_basis:
        errors.append(f"approved {review_class} rule must have severity_basis '{expected_basis}'")
    author = review.get("author_id")
    reviewer_id = review.get("reviewer_id")
    if not author:
        errors.append("approved rule missing review.author_id")
    if not reviewer_id:
        errors.append("approved rule missing review.reviewer_id")
    elif reviewer_id == author and review_class == REGULATORY:
        errors.append("reviewer must differ from the rule author")
    elif reviewers is not None:
        errors.extend(_registry_errors(rule, reviewer_id, reviewers))
    if not review.get("reviewed_at"):
        errors.append("approved rule missing review.reviewed_at")
    if not review.get("verified_against"):
        errors.append("approved rule missing review.verified_against")
    return errors


def validate_rule(rule: Mapping[str, Any], baseline: Baseline,
                  reviewers: Mapping[str, Mapping[str, Any]] | None = None) -> list[str]:
    """CI check: schema, review gate against the registry, and evaluator registration for approved rules.

    Drafts may name evaluators that are not registered yet. Approved rules may not.
    """
    errors = schema_errors(rule, baseline)
    if errors:
        return errors
    errors = review_errors(rule, reviewers)
    if rule["review"]["state"] == "approved" and rule["check"]["evaluator"] not in EVALUATORS:
        errors.append(f"unregistered evaluator: {rule['check']['evaluator']}")
    return errors


def _parent_gate(parent: Mapping[str, Any], assessment: dt.date) -> str | None:
    """None when the parent may be assessed; otherwise the forthcoming reason."""
    if parent["status"] != "in_force":
        return f"status:{parent['status']}"
    if parent.get("date_not_confirmed") is True:
        return "date_not_confirmed"
    parent_date = _parse_date(parent.get("effective_or_deadline_date"))
    if parent_date is None:
        return "date_missing"
    if parent_date > assessment:
        return "date_after_assessment_date"
    return None


def _forthcoming_item(parent: Mapping[str, Any], reason: str) -> dict[str, Any]:
    return {
        "record_id": parent["record_id"],
        "status": parent["status"],
        "effective_or_deadline_date": parent.get("effective_or_deadline_date"),
        "date_not_confirmed": parent.get("date_not_confirmed"),
        "confidence": parent.get("confidence"),
        "source_url": parent.get("source_url"),
        "reason": reason,
    }


def get_label_requirements(request: Mapping[str, Any], baseline: Baseline, rule_layer_version: str,
                           rules: list[dict[str, Any]], retrieved_at: str,
                           reviewers: Mapping[str, Mapping[str, Any]] | None = None,
                           environment: str = "prod") -> dict[str, Any]:
    if environment not in ENVIRONMENTS:
        raise ValueError(f"unknown environment: {environment}")
    market = request["market"]
    member_states = list(request.get("member_states") or [])
    product_type = request["product_type"]
    cells = baseline_categories(request["product_category"])
    if product_type != UNKNOWN and product_type not in MAPPED_PRODUCT_TYPES \
            and product_type not in OUTSIDE_MAPPING_PRODUCT_TYPES:
        raise UnsupportedRequest(f"unknown product_type: {product_type}")
    try:
        assessment = dt.date.fromisoformat(request["assessment_date"])
    except ValueError as exc:
        raise UnsupportedRequest(f"invalid assessment_date: {exc}") from exc

    pin = request.get("pin") or {}
    if pin.get("baseline_version") and pin["baseline_version"] != baseline.version:
        raise AssessmentUnavailable(f"pinned baseline_version {pin['baseline_version']} is not {baseline.version}")
    if pin.get("rule_layer_version") and pin["rule_layer_version"] != rule_layer_version:
        raise AssessmentUnavailable(
            f"pinned rule_layer_version {pin['rule_layer_version']} is not {rule_layer_version}")

    element_types = {e["element_type"] for e in request.get("label_elements") or []}

    parents = {
        rid: r for rid, r in baseline.records.items()
        if r["market"] == market and r["product_category"] in cells and r["status"] not in EXCLUDED_PARENT_STATUSES
    }
    gate = {rid: _parent_gate(r, assessment) for rid, r in parents.items()}

    candidates: list[dict[str, Any]] = []
    draft_candidates: list[dict[str, Any]] = []
    not_covered: list[str] = []
    for rule in rules:
        parent_id = rule["parent_record_id"]
        if parent_id not in parents or rule["market"] != market:
            continue
        state = rule["review"]["state"]
        if state == "approved" and rule["review"].get("review_class") == DEV_UNREVIEWED and environment == "prod":
            continue  # Prod never serves or lists a dev-only approval, not even as a draft.
        if state == "draft":
            if request.get("include_drafts"):
                draft_candidates.append(rule)
            continue
        if state != "approved":
            continue
        errors = review_errors(rule, reviewers)
        if errors:
            if gate[parent_id] is None:
                not_covered.append(f"rule_without_valid_review:{rule['rule_id']}")
            continue
        if gate[parent_id] is not None:
            continue
        if "effective_date" in rule:
            try:
                effective = dt.date.fromisoformat(rule["effective_date"])
            except (TypeError, ValueError):
                not_covered.append(f"rule_with_invalid_effective_date:{rule['rule_id']}")
                continue
            if effective > assessment:
                continue
        candidates.append(rule)

    def selected(rule: Mapping[str, Any]) -> bool:
        if element_types and not set(rule["applies_to"]) & element_types:
            return False
        if product_type != UNKNOWN and product_type not in rule["product_types"]:
            return False
        if rule["member_states"] and not set(rule["member_states"]) & set(member_states):
            return False
        return True

    served = []
    for rule in candidates:
        if not selected(rule):
            continue
        flags = []
        if product_type == UNKNOWN:
            flags.append("product_type_unknown")
        if rule["confidence"] != "high":
            flags.append("confidence_below_high")
        if rule["check"]["evaluator"] not in EVALUATORS:
            flags.append("evaluator_unregistered")
        review_class = rule["review"]["review_class"]
        if review_class == DEV_UNREVIEWED:
            flags.append("unreviewed_dev_only")
        item = {**copy.deepcopy(rule), "review_class": review_class, "flags": flags, "needs_review": bool(flags)}
        stub_reason = STUB_EVALUATORS.get(rule["check"]["evaluator"])
        if stub_reason:
            item["evaluator_result"] = {"result": "needs_review", "reason": stub_reason}
            item["needs_review"] = True
        if review_class == DEV_UNREVIEWED:
            item["banner"] = DEV_BANNER
        served.append(item)

    covered_groups = sorted({r["parent_record_id"] for r in candidates})
    covered_types = sorted({t for r in candidates for t in r["product_types"]} & set(MAPPED_PRODUCT_TYPES))
    for rid in sorted(rid for rid, reason in gate.items() if reason is None and rid not in covered_groups):
        not_covered.append(f"rule_group_without_approved_rules:{rid}")
    for t in MAPPED_PRODUCT_TYPES:
        if t not in covered_types:
            not_covered.append(f"product_type_without_approved_rules:{t}")
    for t in OUTSIDE_MAPPING_PRODUCT_TYPES:
        not_covered.append(f"product_type_outside_mapping:{t}")
    for ms in member_states:
        if not any(ms in r["member_states"] for r in candidates):
            not_covered.append(f"member_state_rules:{ms}")

    needs_review = []
    if product_type in OUTSIDE_MAPPING_PRODUCT_TYPES:
        needs_review.append(f"product_type_outside_mapping:{product_type}")

    forthcoming = [
        _forthcoming_item(parents[rid], reason)
        for rid, reason in sorted(gate.items()) if reason is not None
    ]
    unverified = sorted({parents[rid]["source_url"] for rid in parents
                         if parents[rid].get("date_not_confirmed") is True and parents[rid].get("source_url")})

    result: dict[str, Any] = {
        "environment": environment,
        "unreviewed_rules_served": any(r["review_class"] == DEV_UNREVIEWED for r in served),
        "baseline_version": baseline.version,
        "rule_layer_version": rule_layer_version,
        "retrieved_at": retrieved_at,
        "rules": served,
        "forthcoming": forthcoming,
        "coverage": {
            "covered_rule_groups": covered_groups,
            "covered_product_types": covered_types,
            "rules_by_review_class": {c: sum(1 for r in served if r["review_class"] == c) for c in REVIEW_CLASSES},
            "not_covered": not_covered,
            "unverified_sources": unverified,
            "baseline_gaps": [f"{t}: rules sit in baseline category {c}, outside the mapping"
                              for t, c in sorted(OUTSIDE_MAPPING_PRODUCT_TYPES.items())],
            "ignored_request_fields": [f for f in IGNORED_REQUEST_FIELDS if f in request],
        },
        "needs_review": needs_review,
    }
    if request.get("include_drafts"):
        result["draft_rules"] = [{**copy.deepcopy(r), "draft": True} for r in draft_candidates if selected(r)]
    return result

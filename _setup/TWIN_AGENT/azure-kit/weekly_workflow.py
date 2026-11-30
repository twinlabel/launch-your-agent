"""Resumable, isolated per-cell execution for weekly regulatory watches."""
import base64
import binascii
import datetime
import hashlib
import json
import re
import uuid
from collections import Counter, defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator

from runner import ModelRequestTimeout, Tools, run_agent
from service_health import check_service_health, health_lines


CELLAR_URL = "https://publications.europa.eu/webapi/rdf/sparql"
CELLAR_SOURCE_NAME = "EU Publications Office CELLAR SPARQL"
ALERT_HEADINGS = (
    "Headline",
    "Affected markets and product types",
    "What changed",
    "Physical-label impact",
    "Digital-label impact",
    "Key dates",
    "Required action",
    "TwinLabel recommendation",
    "Sources",
    "Confidence and gaps",
)
CHANGE_TYPES = {
    "new_requirement",
    "amendment",
    "clarification",
    "deadline_change",
    "enforcement_change",
    "removed_or_replaced",
    "digital_eligibility_change",
    "scope_change",
    "new_evidence",
}
MATERIAL_CHANGE_TYPES = CHANGE_TYPES - {"new_evidence"}
CELL_PROMPT = "task_weekly_cell.md"


def _json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _parse_result(text):
    if not isinstance(text, str):
        raise ValueError("cell agent returned a non-text response")
    try:
        result = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"cell agent did not return strict JSON: {exc}") from exc
    if not isinstance(result, dict):
        raise ValueError("cell agent response must be a JSON object")
    return result


def _path_version(path):
    match = re.search(r"/v(\d{3})\.json$", path or "")
    if not match:
        raise ValueError(f"invalid versioned path: {path}")
    return int(match.group(1))


def _cell_key(cell):
    return cell["cell"]


def _slug(value):
    return re.sub(r"[^a-z0-9_-]+", "-", value.lower()).strip("-")


def _evidence_url_key(url):
    return url.split("?", 1)[0].split("#", 1)[0].rstrip("/")


def _change_evidence_url_key(url):
    return url.split("#", 1)[0].rstrip("/")


def _celex_ids(text):
    return sorted(set(re.findall(r"\b\d{4}[A-Z]\d{4,6}\b", text)))


def _sources_for_cell(sources, market, category, baseline_records):
    selected = [
        dict(source) for source in sources
        if source.get("market") == market
        and source.get("product_category") in {category, "cross_category"}
    ]
    known_urls = {source.get("source_url") for source in selected}
    for record in baseline_records:
        url = record.get("source_url")
        if not url or url in known_urls:
            continue
        selected.append({
            "market": market,
            "product_category": category,
            "topic": record.get("regulation", ""),
            "source_name": record.get("authority") or record.get("regulation") or record.get("record_id"),
            "source_url": url,
            "source_type": record.get("source_type"),
            "last_verified_date": record.get("last_verified_date"),
            "what_to_watch": record.get("requirement", ""),
        })
        known_urls.add(url)
    return selected


def _validate_email(email):
    if not isinstance(email, dict):
        raise ValueError("alert email must be an object")
    for key in ("to", "subject", "body_markdown"):
        if key not in email:
            raise ValueError(f"alert email is missing {key}")
    if not isinstance(email["to"], list) or not isinstance(email["body_markdown"], str):
        raise ValueError("alert email recipients and body have invalid types")
    if not re.match(r"^\[(CRITICAL|HIGH|MEDIUM|LOW)\] ", email["subject"]):
        raise ValueError("alert email subject must start with [SEVERITY] ")


def _mark_source_unavailable(result, source_result, note):
    source_result["result"] = "source_unavailable"
    source_result["confidence"] = "low"
    source_result["note"] = note
    url = source_result["source_url"]
    if not any(url in gap for gap in result["gaps"]):
        result["gaps"].append(
            f"{source_result['source_name']} could not be verified: {note} ({url})"
        )


def _render_email_body(event, change, gaps):
    deadline = event.get("deadline")
    if deadline:
        key_dates = f"Confirmed deadline: {deadline}."
    elif event.get("date_not_confirmed"):
        key_dates = "No deadline was confirmed by the cited official source."
    else:
        key_dates = "No deadline was provided."
    gap_text = "\n".join(f"- {gap}" for gap in gaps) if gaps else "- None reported for this change."
    section_bodies = [
        f"{event['regulation']} — {change['change_type'].replace('_', ' ')}",
        f"Markets: {', '.join(event['markets'])}. Product types: {', '.join(event['product_categories'])}.",
        f"Before: {json.dumps(change['before'], ensure_ascii=False, sort_keys=True)}\n\n"
        + f"After: {json.dumps(change['after'], ensure_ascii=False, sort_keys=True)}",
        event["physical_label_impact"],
        event["digital_label_impact"],
        key_dates,
        event["twinlabel_action"],
        event["twinlabel_action"],
        f"[Official source]({event['source_url']})",
        f"Confidence: {event['confidence']}.\n\nGaps:\n{gap_text}",
    ]
    return "\n\n".join(
        f"## {heading}\n{body}"
        for heading, body in zip(ALERT_HEADINGS, section_bodies, strict=True)
    )


def _render_email_subject(event, change):
    market = event["markets"][0]
    severity = str(event["severity"]).upper()
    change_type = change["change_type"].replace("_", " ")
    regulation = re.sub(r"\s+", " ", event["regulation"]).strip()
    return f"[{severity}] [{market}] — {change_type}: {regulation}"


def _validate_cell_result(
    result,
    cell,
    sources,
    cellar_required,
    run_date,
    baseline_version,
    plan_version,
    baseline_records=None,
):
    required = {
        "cell",
        "baseline_version_read",
        "monitoring_plan_version_read",
        "sources_checked",
        "updated_records",
        "changes",
        "alerts",
        "gaps",
    }
    missing = sorted(required - result.keys())
    if missing:
        raise ValueError(f"{cell['cell']} result is missing keys: {', '.join(missing)}")
    if result["cell"] != cell["cell"]:
        raise ValueError(f"cell agent returned {result['cell']!r} for {cell['cell']}")
    if result["baseline_version_read"] != baseline_version:
        raise ValueError(f"{cell['cell']} returned the wrong baseline version")
    if result["monitoring_plan_version_read"] != plan_version:
        raise ValueError(f"{cell['cell']} returned the wrong monitoring-plan version")
    if not all(isinstance(result[key], list) for key in ("sources_checked", "changes", "alerts", "gaps")):
        raise ValueError(f"{cell['cell']} sources_checked, changes, alerts, and gaps must be arrays")
    if result["updated_records"] is not None and not isinstance(result["updated_records"], list):
        raise ValueError(f"{cell['cell']} updated_records must be null or an array")
    if (
        result["updated_records"] is not None
        and not result["changes"]
        and baseline_records is not None
        and result["updated_records"] == baseline_records
    ):
        result["updated_records"] = None
    normalized_gaps = []
    for gap in result["gaps"]:
        if isinstance(gap, str):
            normalized_gaps.append(gap)
        elif isinstance(gap, dict):
            normalized_gaps.append(json.dumps(gap, ensure_ascii=False, sort_keys=True))
        else:
            raise ValueError(f"{cell['cell']} gaps must contain strings or objects")
    result["gaps"] = normalized_gaps

    checked_urls = set()
    expected_names = {source.get("source_url"): source.get("source_name") for source in sources}
    if cellar_required:
        expected_names[CELLAR_URL] = CELLAR_SOURCE_NAME
    for source_result in result["sources_checked"]:
        if not isinstance(source_result, dict):
            raise ValueError(f"{cell['cell']} contains a malformed source result")
        if source_result.get("result") not in {"no_change", "change", "source_unavailable"}:
            raise ValueError(f"{cell['cell']} contains an invalid source result status")
        if not source_result.get("source_name") or not source_result.get("source_url"):
            raise ValueError(f"{cell['cell']} source result is missing its name or URL")
        if source_result.get("confidence") not in {"high", "medium", "low"}:
            raise ValueError(f"{cell['cell']} source result is missing a confidence label")
        expected_name = expected_names.get(source_result["source_url"])
        if expected_name and source_result["source_name"] != expected_name:
            source_result["source_name"] = expected_name
        checked_urls.add(source_result["source_url"])

    expected_urls = set(expected_names)
    missing_urls = expected_urls - checked_urls
    if missing_urls:
        raise ValueError(f"{cell['cell']} did not report every configured source: {sorted(missing_urls)}")
    evidence = result.get("tool_evidence")
    if not isinstance(evidence, dict):
        raise ValueError(f"{cell['cell']} result is missing orchestrator source-fetch evidence")
    if not all(
        isinstance(evidence.get(key), list)
        and all(isinstance(url, str) for url in evidence[key])
        for key in ("attempted_urls", "successful_urls", "failed_urls", "search_lead_urls")
    ):
        raise ValueError(f"{cell['cell']} tool evidence has an invalid shape")
    attempts = evidence.get("attempts", [])
    if not isinstance(attempts, list) or not all(
        isinstance(attempt, dict)
        and all(isinstance(attempt.get(key), str) for key in ("url", "path", "status", "tool"))
        for attempt in attempts
    ):
        raise ValueError(f"{cell['cell']} source attempt records have an invalid shape")
    attempted_urls = set(evidence.get("attempted_urls", []))
    successful_urls = set(evidence.get("successful_urls", []))
    failed_urls = set(evidence.get("failed_urls", []))
    search_lead_urls = set(evidence.get("search_lead_urls", []))
    attempted_url_keys = {_evidence_url_key(candidate) for candidate in attempted_urls}
    successful_url_keys = {_evidence_url_key(candidate) for candidate in successful_urls}
    failed_url_keys = {_evidence_url_key(candidate) for candidate in failed_urls}
    allowed_extra_urls = search_lead_urls | {
        url for url in attempted_urls
        if url.startswith("https://publications.europa.eu/resource/celex/")
    }
    if checked_urls - expected_urls - allowed_extra_urls:
        raise ValueError(
            f"{cell['cell']} reports a source that is neither configured nor an official API lead: "
            f"{sorted(checked_urls - expected_urls - allowed_extra_urls)}"
        )
    for source_result in result["sources_checked"]:
        url = source_result["source_url"]
        url_key = _evidence_url_key(url)
        is_cellar_source = url_key == CELLAR_URL
        succeeded = url_key in successful_url_keys
        was_failed = url_key in failed_url_keys
        if source_result["result"] == "source_unavailable" and succeeded and not is_cellar_source:
            # The runner recorded a successful fetch, so the source is reachable. The cell agent
            # cannot mark it unavailable; the content still needs a manual look.
            source_result["result"] = "no_change"
            source_result["confidence"] = "low"
            source_result["note"] = "Fetched successfully, but the cell agent did not classify the content. Review manually."
            result["gaps"].append(
                f"{source_result['source_name']} was fetched but not classified by the cell agent ({url})"
            )
        elif source_result["result"] == "source_unavailable":
            note = (
                "The CELLAR linked-works query could not be verified."
                if is_cellar_source
                else "No verifiable source content was recorded."
            )
            _mark_source_unavailable(result, source_result, note)
        elif not succeeded:
            note = (
                "The CELLAR linked-works query could not be verified."
                if is_cellar_source
                else "No successful fetch evidence was recorded."
            )
            _mark_source_unavailable(result, source_result, note)
        if was_failed and not succeeded and source_result["result"] != "source_unavailable":
            raise ValueError(f"{cell['cell']} reports a failed fetch as {source_result['result']}: {url}")

    change_ids = Counter()
    for change in result["changes"]:
        if not isinstance(change, dict):
            raise ValueError(f"{cell['cell']} contains a malformed change")
        for key in ("record_id", "change_type", "material", "before", "after", "source_url", "confidence"):
            if key not in change:
                raise ValueError(f"{cell['cell']} change is missing {key}")
        if change["change_type"] not in CHANGE_TYPES:
            raise ValueError(f"{cell['cell']} change has invalid type {change['change_type']!r}")
        if not isinstance(change["material"], bool):
            raise ValueError(f"{cell['cell']} change material flag must be boolean")
        if change["confidence"] not in {"high", "medium", "low"}:
            raise ValueError(f"{cell['cell']} change has invalid confidence")
        if change["source_url"] not in checked_urls:
            raise ValueError(f"{cell['cell']} change cites a source not reported as checked")
        cited_sources = [source for source in result["sources_checked"]
                         if source["source_url"] == change["source_url"]]
        if not any(source["result"] == "change" for source in cited_sources):
            raise ValueError(f"{cell['cell']} change cites an unavailable or non-change source: {change['source_url']}")
        if not any(
            attempt["status"] == "success"
            and attempt["tool"] in {"fetch_url", "run_shell"}
            and _change_evidence_url_key(attempt["url"]) == _change_evidence_url_key(change["source_url"])
            for attempt in attempts
        ):
            raise ValueError(f"{cell['cell']} change has no persisted successful source evidence: {change['source_url']}")
        if change["material"] and change["change_type"] not in MATERIAL_CHANGE_TYPES:
            raise ValueError(f"{cell['cell']} marks an ineligible change type as material")
        change_ids[change["record_id"]] += 1

    alert_ids = Counter()
    for alert in result["alerts"]:
        if not isinstance(alert, dict) or not alert.get("record_id"):
            raise ValueError(f"{cell['cell']} contains a malformed alert")
        if not isinstance(alert.get("event"), dict):
            raise ValueError(f"{cell['cell']} alert is missing its event")
        event = alert["event"]
        if event.get("event_type") != "regulatory_change" or event.get("detected_at") != run_date:
            raise ValueError(f"{cell['cell']} alert event has the wrong type or date")
        if not isinstance(event.get("date_not_confirmed"), bool):
            raise ValueError(f"{cell['cell']} alert has an invalid deadline confirmation flag")
        if event["date_not_confirmed"] and event.get("deadline") is not None:
            raise ValueError(f"{cell['cell']} marks a confirmed deadline as unconfirmed")
        if event.get("markets") != [cell["cell"].split("/", 1)[0]]:
            raise ValueError(f"{cell['cell']} alert event has a mismatched market")
        if event.get("product_categories") != [cell["cell"].split("/", 1)[1]]:
            raise ValueError(f"{cell['cell']} alert event has a mismatched product category")
        if event.get("source_url") not in checked_urls:
            raise ValueError(f"{cell['cell']} alert cites a source not reported as checked")
        candidates = [
            item for item in result["changes"]
            if item["record_id"] == alert["record_id"] and item["material"]
        ]
        typed_candidates = [
            item for item in candidates if item["change_type"] == event.get("change_type")
        ]
        if len(typed_candidates) == 1:
            change = typed_candidates[0]
        elif len(candidates) == 1:
            change = candidates[0]
        else:
            raise ValueError(f"{cell['cell']} alert does not match a material change")
        event["change_type"] = change["change_type"]
        if event.get("source_url") != change["source_url"]:
            raise ValueError(f"{cell['cell']} alert source does not match its material change")
        if event.get("confidence") != change["confidence"]:
            raise ValueError(f"{cell['cell']} alert confidence does not match its change")
        severity = event.get("severity")
        email = alert.get("email")
        if not isinstance(email, dict):
            raise ValueError(f"{cell['cell']} alert email must be an object")
        email["subject"] = _render_email_subject(event, change)
        _validate_email(email)
        alert_ids[alert["record_id"]] += 1

    material_ids = Counter(change["record_id"] for change in result["changes"] if change["material"])
    if alert_ids != material_ids:
        raise ValueError(f"{cell['cell']} must have exactly one alert per material change")
    if result["updated_records"] is None and result["changes"]:
        raise ValueError(f"{cell['cell']} has changes but no updated_records array")
    if result["updated_records"] is not None and not result["changes"]:
        raise ValueError(f"{cell['cell']} returned updated_records without a changelog entry")
    if result["updated_records"] is not None:
        updated_ids = {record.get("record_id") for record in result["updated_records"]}
        missing_record_ids = {change["record_id"] for change in result["changes"]} - updated_ids
        if missing_record_ids:
            raise ValueError(
                f"{cell['cell']} updated_records omit changed records: {sorted(missing_record_ids)}"
            )
    return result


def _validate_records(memory, records):
    schema = json.loads(memory.read("schema/record.schema.json"))
    validator = Draft202012Validator(schema)
    errors = []
    for index, record in enumerate(records):
        errors.extend(
            f"records[{index}] {'/'.join(map(str, error.absolute_path))}: {error.message}"
            for error in validator.iter_errors(record)
        )
    if errors:
        raise ValueError("updated baseline records failed schema validation: " + "; ".join(errors[:20]))


def _validate_schema(memory, document, schema_path, label):
    schema = json.loads(memory.read(schema_path))
    errors = list(Draft202012Validator(schema).iter_errors(document))
    if errors:
        details = "; ".join(error.message for error in errors[:20])
        raise ValueError(f"{label} failed schema validation: {details}")


def _write_state(outputs, path, state, progress=None):
    outputs.write(path, _json_text(state))
    if progress is not None:
        progress(state)


def _idempotent_memory_write(tools, path, content):
    if tools.memory.exists(path):
        if tools.memory.read(path) != content:
            raise FileExistsError(f"refusing to overwrite different append-only memory file {path}")
        return
    tools.memory_write(path, content)


def _idempotent_artifact_write(store, path, content):
    if store.exists(path):
        if store.read(path) != content:
            raise FileExistsError(f"refusing to overwrite different published artifact {path}")
        return
    store.write(path, content, overwrite=False)


def _verify_change_evidence(store, evidence_prefix, result):
    attempts = result["tool_evidence"].get("attempts", [])
    for change in result["changes"]:
        matches = [
            attempt for attempt in attempts
            if attempt["status"] == "success"
            and attempt["tool"] in {"fetch_url", "run_shell"}
            and _change_evidence_url_key(attempt["url"]) == _change_evidence_url_key(change["source_url"])
        ]
        for attempt in matches:
            path = attempt["path"]
            if not path.startswith(evidence_prefix + "/") or ".." in path.split("/"):
                raise ValueError(f"source evidence path is outside this run: {path}")
            try:
                record = json.loads(store.read(path))
                body = base64.b64decode(record["body_base64"], validate=True)
            except (KeyError, ValueError, binascii.Error) as exc:
                raise ValueError(f"invalid source evidence: {path}") from exc
            if (not body or record.get("body_bytes") != len(body)
                    or record.get("body_sha256") != hashlib.sha256(body).hexdigest()
                    or any(record.get(key) != attempt[key] for key in ("url", "status", "tool"))):
                raise ValueError(f"source evidence integrity check failed: {path}")


def _resume_plan_is_compatible(memory, state, latest_plan_path):
    starting_path = state["snapshot"]["monitoring_plan_path"]
    if latest_plan_path == starting_path:
        return True
    written_path = state.get("monitoring_plan_written")
    if written_path and latest_plan_path == written_path:
        return True
    if not starting_path or not latest_plan_path:
        return False
    start_version = _path_version(starting_path)
    latest = json.loads(memory.read(latest_plan_path))
    return (
        _path_version(latest_plan_path) == start_version + 1
        and latest.get("supersedes") == f"v{start_version:03d}"
        and any(source.get("source_url") == CELLAR_URL for source in latest.get("sources", []))
    )


def _snapshot_cells(index):
    return {
        cell["cell"]: {"version": cell["latest_version"], "path": cell["path"]}
        for cell in index
    }


def _filter_cells(cells, markets=None, categories=None):
    market_set = {market.strip().upper() for market in markets or [] if market.strip()}
    category_set = {category.strip().lower() for category in categories or [] if category.strip()}
    return [
        cell for cell in cells
        if (not market_set or cell["cell"].split("/", 1)[0].upper() in market_set)
        and (not category_set or cell["cell"].split("/", 1)[1].lower() in category_set)
    ]


def _check_resume_snapshot(state, current_cells):
    snapshot = state["snapshot"]["cells"]
    if set(current_cells) != set(snapshot):
        raise RuntimeError("baseline cells changed since the weekly run started; refusing resume")
    for cell_name, current in current_cells.items():
        initial = snapshot[cell_name]
        initial_version = _path_version(initial["path"])
        current_version = _path_version(current["path"])
        if current_version == initial_version and current["path"] == initial["path"]:
            continue
        staged = state.get("cells", {}).get(cell_name, {})
        expected_path = f"baseline/{cell_name}/v{initial_version + 1:03d}.json"
        if (
            current_version == initial_version + 1
            and current["path"] == expected_path
            and staged.get("status") == "staged"
            and staged.get("result_path")
            and state.get("phase") in {"committing", "outputs_written"}
        ):
            continue
        raise RuntimeError(f"baseline cell {cell_name} changed outside this run; refusing resume")


def _ratio(numerator, denominator):
    return f"{numerator}/{denominator} ({numerator / denominator:.1%})" if denominator else "N/A (0/0)"


class WeeklyStatusReport:
    def __init__(self, store, run_date):
        self.store = store
        self.run_date = run_date
        self.started_at = datetime.datetime.now(datetime.timezone.utc)
        name = self.started_at.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
        self.path = f"run-status/{run_date}/{name}.md"
        self.state = None
        self.health = None

    def update(self, state=None, status="running", error=None, partial_report=None):
        if state is not None:
            self.state = state
        state = self.state
        lines = [
            f"# Weekly run status — {self.run_date}",
            "",
            f"- Execution status: **{status}**",
            f"- Started (UTC): {self.started_at.isoformat()}",
            f"- Updated (UTC): {datetime.datetime.now(datetime.timezone.utc).isoformat()}",
        ]
        if self.health is not None:
            lines.extend(health_lines(self.health))
        if state is None:
            lines.extend([
                "- Cell completion: N/A (scope not yet available).",
                "- Source coverage: N/A (no validated cell results).",
            ])
        else:
            cells = state["snapshot"]["cells"]
            cell_states = state.get("cells", {})
            staged = [cell_states[cell] for cell in cells
                      if cell_states.get(cell, {}).get("status") == "staged"]
            checks, gaps = [], 0
            for entry in staged:
                result = json.loads(self.store.read(entry["result_path"]))
                checks.extend(result["sources_checked"])
                gaps += len(result["gaps"])
            verified = sum(item["result"] in {"no_change", "change"} for item in checks)
            unavailable = sum(item["result"] == "source_unavailable" for item in checks)
            lines.extend([
                f"- Checkpoint phase: {state.get('phase', 'unknown')}",
                f"- Cell completion: **{_ratio(len(staged), len(cells))}** (validated cells / selected cells).",
                f"- Source coverage: **{_ratio(verified, len(checks))}** (verified source-cell checks / reported checks).",
                f"- Unavailable source-cell checks: {unavailable}.",
                f"- Gap entries: {gaps}.",
                "- Source coverage includes validated cells only; unprocessed cells are not in its denominator.",
                "- Repeated sources in different cells count separately; gap entries may be duplicates.",
                "",
                "## Cell status",
                "",
            ])
            for cell in sorted(cells):
                entry = cell_states.get(cell, {})
                cell_status = entry.get("status", "pending")
                detail = f" — {entry['error']}" if cell_status == "timed_out" else ""
                lines.append(f"- {cell}: {cell_status}{detail}")
        if partial_report:
            lines.extend(["", f"Partial report: {partial_report}"])
        if error is not None:
            detail = str(error).replace("\n", " ")[:1000]
            lines.extend(["", f"Failure: {type(error).__name__}: {detail}"])
        lines.extend([
            "",
            "Cell completion does not guarantee source coverage or legal accuracy.",
            "A running report left unchanged after an interruption is not a successful run.",
            "",
        ])
        self.store.write(self.path, "\n".join(lines))
        return self.path


def _build_report(run_date, state, cell_results, source_summary, alert_paths, partial=False, health=None):
    changes = [
        (cell["cell"], change)
        for cell, result in cell_results
        for change in result["changes"]
    ]
    material_count = sum(1 for _, change in changes if change["material"])
    scoped_cells = list(state["snapshot"]["cells"])
    markets = sorted({cell.split("/", 1)[0] for cell in scoped_cells})
    categories = sorted({cell.split("/", 1)[1] for cell in scoped_cells})
    checks = [check for source in source_summary for check in source["checks"]]
    verified = sum(check["result"] in {"no_change", "change"} for check in checks)
    lines = [
        f"# TwinLabel regulatory watch — {run_date}",
        "",
        "## Run status",
        "",
        *(["**Partial run:** one or more cells timed out. Validated results are provisional; "
           "baseline changes and alerts have not been published. Retry this run date to complete it.",
           ""] if partial else []),
        "**No material changes** were verified." if material_count == 0 else
        f"Verified {material_count} material change(s).",
        "",
        f"- Scope: {len(scoped_cells)} baseline cells across markets {', '.join(markets)} "
        f"and categories {', '.join(categories)}.",
        f"- Cell completion: {_ratio(len(cell_results), len(scoped_cells))}.",
        f"- Source coverage: {_ratio(verified, len(checks))} verified source-cell checks; "
        f"{len(checks) - verified} unavailable.",
        "- Baseline versions read: " + (
            ", ".join(
                f"{key} {cell_snapshot['version']}"
                for key, cell_snapshot in state["snapshot"]["cells"].items()
            )
            or "none"
        ),
        f"- Monitoring plan read: {state['snapshot']['monitoring_plan_path'] or 'not found'}",
        f"- Monitoring plan written: {state.get('monitoring_plan_written') or 'no update'}",
        *(health_lines(health) if health else []),
        "",
        "## Changes",
        "",
        "| Cell | Record | Type | Material | Before → after | Confidence | Source |",
        "|---|---|---:|---|---|---|---|",
    ]
    if changes:
        for cell, change in changes:
            before = json.dumps(change["before"], ensure_ascii=False, sort_keys=True)
            after = json.dumps(change["after"], ensure_ascii=False, sort_keys=True)
            lines.append(
                f"| {cell} | {change['record_id']} | {change['change_type']} | "
                f"{'yes' if change['material'] else 'no'} | {before} → {after} | {change['confidence']} | "
                f"[official source]({change['source_url']}) |"
            )
    else:
        lines.append("| — | — | — | — | — | — | — |")

    lines.extend(["", "## Alerts", ""])
    if alert_paths:
        lines.extend(f"- {path}" for path in alert_paths)
    else:
        lines.append("- None.")
    lines.extend([
        "",
        "## Official sources checked",
        "",
        "| Source | Cell | Result | Confidence | Note | URL |",
        "|---|---|---|---|---|---|",
    ])
    for source in source_summary:
        for check in source["checks"]:
            note = check["note"].replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {source['source_name']} | {check['cell']} | {check['result']} | "
                f"{check['confidence']} | {note} | "
                f"[official source]({source['source_url']}) |"
            )
    if not source_summary:
        lines.append("| None configured | — | — | — | — | — |")

    gaps = [gap for _, result in cell_results for gap in result["gaps"]]
    unavailable = [
        f"{source['source_name']} ({source['source_url']})"
        for source in source_summary
        if any(check["result"] == "source_unavailable" for check in source["checks"])
    ]
    lines.extend(["", "## GAPS & REQUIRES VERIFICATION", ""])
    if unavailable:
        lines.extend(f"- Source unavailable in at least one cell: {item}." for item in unavailable)
    if gaps:
        lines.extend(f"- {gap}" for gap in gaps)
    timed_out = [
        (cell, entry) for cell, entry in state.get("cells", {}).items()
        if entry.get("status") == "timed_out"
    ]
    lines.extend(f"- Cell {cell} timed out and was not checked: {entry['error']}"
                 for cell, entry in timed_out)
    if not unavailable and not gaps and not timed_out:
        lines.append("- No source or claim was explicitly flagged as requiring verification.")
    lines.extend([
        "",
        "Coverage is limited to the configured official sources and the EU CELLAR sweep where "
        "applicable; this is not broad web discovery. No legal advice is provided.",
        "",
    ])
    return "\n".join(lines)


def _run_weekly_cells(
    client,
    deployment,
    run_date,
    max_steps,
    memory,
    outputs,
    run_reports,
    all_schemas,
    workdir,
    markets=None,
    categories=None,
    progress=None,
    partial_report_path=None,
    health=None,
):
    """Run isolated cells, persist each completed result, and aggregate idempotently."""
    datetime.date.fromisoformat(run_date)
    tools = Tools(memory, outputs, workdir, run_reports=run_reports)
    index = tools.baseline_index()
    if not index["cells"]:
        raise RuntimeError("weekly watch cannot run: baseline_index returned no cells")
    cells = _filter_cells(index["cells"], markets, categories)
    if not cells:
        raise RuntimeError("weekly watch scope does not match any baseline cells")
    latest_plan_path = index.get("latest_monitoring_plan")
    if not latest_plan_path:
        raise RuntimeError("weekly watch cannot run: no monitoring-plan version exists")
    output_prefix = f"weekly/{run_date}"
    state_store = run_reports or outputs
    state_prefix = f"_weekly/{run_date}"
    state_path = f"{state_prefix}/state.json"
    state = None
    if state_store.exists(state_path):
        state = json.loads(state_store.read(state_path))
        if state.get("run_date") != run_date:
            raise RuntimeError(f"existing weekly state {state_path} has a different run date")
        _check_resume_snapshot(state, {cell["cell"]: cell for cell in cells})
        if not _resume_plan_is_compatible(memory, state, latest_plan_path):
            raise RuntimeError("monitoring plan changed since this run started; refusing unsafe resume")
        if progress is not None:
            progress(state)
        if state.get("phase") == "outputs_written":
            report_path = f"{output_prefix}/watch-report.md"
            report = outputs.read(report_path)
            return {
                "output_prefix": output_prefix,
                "report": report,
                "state": state,
                "artifacts": state.get("artifacts", {}),
            }
        snapshot = state["snapshot"]
        plan_path = snapshot["monitoring_plan_path"]
        cells_by_name = {cell["cell"]: cell for cell in cells}
        for cell_name, entry in snapshot["cells"].items():
            cells_by_name[cell_name]["path"] = entry["path"]
            cells_by_name[cell_name]["latest_version"] = entry["version"]
        cells = [cells_by_name[cell["cell"]] for cell in cells]
    else:
        existing_outputs = outputs.list(output_prefix)
        if existing_outputs:
            raise RuntimeError(
                f"outputs already exist under {output_prefix} but no resume state exists; "
                "inspect them before starting another run for this date"
            )
        plan_path = latest_plan_path
        snapshot = {
            "cells": _snapshot_cells(cells),
            "monitoring_plan_path": plan_path,
        }
        state = {
            "format_version": 1,
            "run_date": run_date,
            "phase": "processing_cells",
            "snapshot": snapshot,
            "cells": {},
            "service_health": health,
        }
        _write_state(state_store, state_path, state, progress)
    plan = json.loads(memory.read(plan_path))
    sources = plan.get("sources", [])
    state["cells"] = state.get("cells", {})
    cell_prompt_template = (Path(__file__).with_name("prompts") / CELL_PROMPT).read_text(encoding="utf-8")
    system_prompt = (Path(__file__).with_name("prompts") / "system_prompt.md").read_text(encoding="utf-8")
    research_names = {"memory_read", "fetch_url", "run_shell", "web_search"}
    research_schemas = [
        schema for schema in all_schemas
        if schema["function"]["name"] in research_names
    ]
    staged_results = []

    for position, cell in enumerate(cells, start=1):
        cell_name = _cell_key(cell)
        market, category = cell_name.split("/", 1)
        slug = f"{position:03d}-{_slug(market)}-{_slug(category)}"
        result_path = f"{state_prefix}/cells/{slug}.json"
        cell_state = state["cells"].get(cell_name, {})
        if cell_state.get("status") == "staged" and state_store.exists(result_path):
            result = json.loads(state_store.read(result_path))
            baseline_path = cell["path"]
            baseline = json.loads(memory.read(baseline_path))
            selected_sources = _sources_for_cell(
                sources, market, category, baseline.get("records", [])
            )
            has_celex = bool(_celex_ids(json.dumps(baseline, ensure_ascii=False)))
            if has_celex and not any(s.get("source_url") == CELLAR_URL for s in selected_sources):
                selected_sources = selected_sources + [{
                    "market": "EU",
                    "product_category": "cross_category",
                    "topic": "CELLAR linked acts sweep",
                    "source_name": CELLAR_SOURCE_NAME,
                    "source_url": CELLAR_URL,
                    "source_type": "official_journal",
                    "check_frequency": "weekly",
                    "what_to_watch": "Linked official EU works published after the last CELLAR sweep.",
                    "last_verified_date": plan.get("generated_at", "1970-01-01"),
                    "confidence": "high",
                }]
            result = _validate_cell_result(
                result, cell, selected_sources, has_celex, run_date,
                cell["latest_version"], f"v{_path_version(plan_path):03d}",
                baseline.get("records", []),
            )
            _verify_change_evidence(state_store, f"{state_prefix}/evidence", result)
            staged_results.append((cell, result, result_path))
            continue

        baseline_path = cell["path"]
        baseline = json.loads(memory.read(baseline_path))
        selected_sources = _sources_for_cell(
            sources, market, category, baseline.get("records", [])
        )
        celex = _celex_ids(json.dumps(baseline, ensure_ascii=False))
        has_celex = bool(celex)
        if has_celex and not any(s.get("source_url") == CELLAR_URL for s in selected_sources):
            selected_sources = selected_sources + [{
                "market": "EU",
                "product_category": "cross_category",
                "topic": "CELLAR linked acts sweep",
                "source_name": CELLAR_SOURCE_NAME,
                "source_url": CELLAR_URL,
                "source_type": "official_journal",
                "check_frequency": "weekly",
                "what_to_watch": "Linked official EU works published after the last CELLAR sweep.",
                "last_verified_date": plan.get("generated_at", "1970-01-01"),
                "confidence": "high",
            }]
        planned = [
            {
                "source_name": source.get("source_name"),
                "source_url": source.get("source_url"),
                "topic": source.get("topic"),
                "last_verified_date": source.get("last_verified_date"),
                "what_to_watch": source.get("what_to_watch"),
            }
            for source in selected_sources
        ]
        task = cell_prompt_template
        for placeholder, value in {
            "{RUN_DATE}": run_date,
            "{CELL}": cell_name,
            "{BASELINE_PATH}": baseline_path,
            "{BASELINE_VERSION}": cell["latest_version"],
            "{PLAN_PATH}": plan_path,
            "{PLAN_VERSION}": f"v{_path_version(plan_path):03d}",
            "{SOURCES_JSON}": json.dumps(planned, ensure_ascii=False, indent=2),
            "{CELEX_JSON}": json.dumps(celex, ensure_ascii=False),
        }.items():
            task = task.replace(placeholder, value)
        state["cells"][cell_name] = {"status": "in_progress", "result_path": result_path}
        _write_state(state_store, state_path, state, progress)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": task},
        ]
        allowed_memory_paths = {
            "README.md",
            baseline_path,
            plan_path,
            "schema/record.schema.json",
            "schema/alert-event.schema.json",
            "schema/monitoring-source.schema.json",
        }
        cell_tools = Tools(
            memory,
            outputs,
            workdir,
            run_reports=run_reports,
            allowed_tools=research_names,
            allowed_memory_paths=allowed_memory_paths,
            evidence_store=state_store,
            evidence_prefix=f"{state_prefix}/evidence/{slug}",
        )
        print(f"== weekly cell {position}/{len(cells)}: {cell_name}", flush=True)
        try:
            cell_tools.clear_source_activity()
            result = None
            for attempt in range(3):
                text = run_agent(
                    client,
                    deployment,
                    messages,
                    cell_tools,
                    research_schemas,
                    max_steps,
                    compact_history=True,
                    tool_choice="auto" if attempt == 0 else "none",
                    response_format={"type": "json_object"} if attempt > 0 else None,
                )
                try:
                    result = _parse_result(text)
                    result["tool_evidence"] = {
                        "attempted_urls": sorted(cell_tools.attempted_source_urls),
                        "successful_urls": sorted(cell_tools.successful_source_urls),
                        "failed_urls": sorted(cell_tools.failed_source_urls),
                        "search_lead_urls": sorted(cell_tools.search_lead_urls),
                        "attempt_records": list(cell_tools.evidence_paths),
                        "attempts": list(cell_tools.evidence_records),
                    }
                    result = _validate_cell_result(
                        result, cell, selected_sources, has_celex, run_date,
                        cell["latest_version"], f"v{_path_version(plan_path):03d}",
                        baseline.get("records", []),
                    )
                    _verify_change_evidence(state_store, f"{state_prefix}/evidence", result)
                    break
                except ValueError as exc:
                    if attempt == 2:
                        raise
                    if not text and messages and messages[-1].get("role") == "assistant":
                        last_message = messages[-1]
                        if not last_message.get("content") and not last_message.get("tool_calls"):
                            messages.pop()
                        correction = (
                            "Your previous final response was empty. Return a complete JSON object "
                            "matching the task contract. Use only the verified tool results already "
                            "in this conversation, and do not claim any unchecked source."
                        )
                    else:
                        correction = (
                            "Your previous final response failed strict JSON or cell validation: "
                            f"{exc}. Return a complete corrected JSON object matching the task contract. "
                            "Do not call tools on this correction; use the verified tool results already "
                            "in this conversation, and do not claim any unchecked source."
                        )
                    messages.append({
                        "role": "user",
                        "content": correction,
                    })
            if result is None:
                raise RuntimeError(f"{cell_name} did not produce a valid cell result after the retry")
        except ModelRequestTimeout as exc:
            state["cells"][cell_name] = {
                "status": "timed_out",
                "result_path": result_path,
                "error": f"{type(exc).__name__}: {exc}",
            }
            _write_state(state_store, state_path, state, progress)
            print(f"weekly cell {cell_name} timed out; continuing to the next cell", flush=True)
            continue
        except Exception as exc:
            state["cells"][cell_name] = {
                "status": "failed",
                "result_path": result_path,
                "error": f"{type(exc).__name__}: {exc}",
            }
            _write_state(state_store, state_path, state, progress)
            raise
        state_store.write(result_path, _json_text(result))
        state["cells"][cell_name] = {"status": "staged", "result_path": result_path}
        _write_state(state_store, state_path, state, progress)
        staged_results.append((cell, result, result_path))

    source_groups = defaultdict(lambda: {"source_name": "", "source_url": "", "checks": []})
    for cell, result, _ in staged_results:
        for source in result["sources_checked"]:
            group = source_groups[source["source_url"]]
            group["source_name"] = source["source_name"]
            group["source_url"] = source["source_url"]
            group["checks"].append({
                "cell": cell["cell"],
                "result": source["result"],
                "confidence": source["confidence"],
                "note": source.get("note", ""),
                "evidence": [
                    attempt for attempt in result["tool_evidence"].get("attempts", [])
                    if _evidence_url_key(attempt["url"]) == _evidence_url_key(source["source_url"])
                ],
            })
    source_summary = sorted(
        ({"source_name": group["source_name"], "source_url": group["source_url"],
          "checks": sorted(group["checks"], key=lambda item: item["cell"])}
         for group in source_groups.values()),
        key=lambda item: (item["source_name"], item["source_url"]),
    )
    if any(entry.get("status") == "timed_out" for entry in state["cells"].values()):
        if not partial_report_path:
            raise RuntimeError("partial report path is required for timed-out cells")
        report = _build_report(
            run_date, state, [(cell, result) for cell, result, _ in staged_results],
            source_summary, [], partial=True, health=health,
        )
        _idempotent_artifact_write(state_store, partial_report_path, report)
        return {
            "output_prefix": partial_report_path,
            "report": report,
            "state": state,
            "artifacts": {},
            "partial": True,
        }

    state["phase"] = "committing"
    _write_state(state_store, state_path, state, progress)
    event_schema = json.loads(memory.read("schema/alert-event.schema.json"))
    alert_paths = []

    change_documents = []
    alert_number = 0
    change_number = 0
    alert_pairs = []
    staged_alerts = defaultdict(list)
    for _, result, _ in staged_results:
        for alert in result["alerts"]:
            staged_alerts[(alert["record_id"], alert["event"].get("change_type"))].append(alert)

    prepared_wrappers = {}
    for cell, result, _ in staged_results:
        if result["updated_records"] is None:
            continue
        _validate_records(memory, result["updated_records"])
        version = _path_version(cell["path"])
        wrapper = {
            "version": version + 1,
            "written_at": run_date,
            "supersedes": f"v{version:03d}",
            "change_summary": "; ".join(
                change.get("after", {}).get("summary", change.get("change_type", "verified update"))
                if isinstance(change.get("after"), dict) else change.get("change_type", "verified update")
                for change in result["changes"]
            ) or "Verified new evidence from official-source checks.",
            "records": result["updated_records"],
        }
        prepared_wrappers[cell["cell"]] = wrapper

    for cell, result, _ in staged_results:
        market, category = cell["cell"].split("/", 1)
        for change in result["changes"]:
            if not change["material"]:
                continue
            alert = next(
                item for item in result["alerts"]
                if item["record_id"] == change["record_id"]
                and item["event"].get("change_type") == change["change_type"]
            )
            event = alert["event"]
            if event.get("markets") != [market] or event.get("product_categories") != [category]:
                raise ValueError(f"alert for {change['record_id']} has a mismatched market or category")
            event_errors = list(Draft202012Validator(event_schema).iter_errors(event))
            if event_errors:
                raise ValueError(
                    f"alert event for {change['record_id']} failed schema validation: "
                    + "; ".join(error.message for error in event_errors[:20])
                )
            _validate_email(alert["email"])
    for cell, result, _ in staged_results:
        market, category = cell["cell"].split("/", 1)
        version = _path_version(cell["path"])
        if cell["cell"] in prepared_wrappers:
            wrapper = prepared_wrappers[cell["cell"]]
            wrapper_path = f"baseline/{market}/{category}/v{version + 1:03d}.json"
            content = _json_text(wrapper)
            _idempotent_memory_write(tools, wrapper_path, content)
            validation = tools.validate_json("memory", wrapper_path)
            if not validation["valid"]:
                raise ValueError(f"{wrapper_path} failed post-write validation: {validation['errors']}")

        for change in result["changes"]:
            change_number += 1
            if change_number > 999:
                raise ValueError("weekly run produced more than 999 changelog entries")
            entry = {
                "detected_at": run_date,
                "market": market,
                "product_category": category,
                **change,
            }
            entry_path = f"changelog/{run_date}-{change_number:03d}-{market}-{category}.json"
            _idempotent_memory_write(tools, entry_path, _json_text(entry))
            saved_entry = {**entry, "changelog_path": entry_path}
            change_documents.append(saved_entry)

            if change["material"]:
                alert_number += 1
                if alert_number > 999:
                    raise ValueError("weekly run produced more than 999 alerts")
                alert = staged_alerts[(change["record_id"], change["change_type"])].pop(0)
                event = alert["event"]
                email = {
                    **alert["email"],
                    "body_markdown": _render_email_body(event, change, result["gaps"]),
                }
                _validate_email(email)
                email_path = f"{output_prefix}/outbox/{alert_number:03d}-email.json"
                event_path = f"{output_prefix}/outbox/{alert_number:03d}-event.json"
                _idempotent_artifact_write(outputs, email_path, _json_text(email))
                _idempotent_artifact_write(outputs, event_path, _json_text(event))
                for path in (email_path, event_path):
                    validation = tools.validate_json("outputs", path)
                    if not validation["valid"]:
                        raise ValueError(f"{path} failed post-write validation: {validation['errors']}")
                alert_paths.extend((email_path, event_path))
                alert_pairs.append({"record_id": change["record_id"], "email": email_path, "event": event_path})

    plan_written = None
    cellar_results = [
        source for cell, result, _ in staged_results
        if _celex_ids(json.dumps(memory.read(cell["path"]), ensure_ascii=False))
        for source in result["sources_checked"] if source["source_url"] == CELLAR_URL
    ]
    if cellar_results:
        newest_path = sorted(memory.list("monitoring-plan/"))[-1]
        newest_plan = json.loads(memory.read(newest_path))
        if not any(source.get("source_url") == CELLAR_URL for source in newest_plan.get("sources", [])):
            version = _path_version(newest_path)
            source_result = next((item for item in cellar_results if item["result"] != "source_unavailable"), cellar_results[0])
            addition = {
                "market": "EU",
                "product_category": "cross_category",
                "topic": "EU law linked acts via CELLAR SPARQL",
                "source_name": CELLAR_SOURCE_NAME,
                "source_url": CELLAR_URL,
                "source_type": "official_journal",
                "source_status": "source_unavailable" if source_result["result"] == "source_unavailable" else "verified",
                "check_frequency": "weekly",
                "what_to_watch": "For CELEX identifiers in the baseline, check linked EU works dated after the prior sweep and read new acts in full.",
                "last_verified_date": run_date,
                "confidence": "low" if source_result["result"] == "source_unavailable" else "medium",
            }
            _validate_schema(memory, addition, "schema/monitoring-source.schema.json", "CELLAR monitoring source")
            updated_plan = dict(newest_plan)
            updated_plan["version"] = version + 1
            updated_plan["written_at"] = run_date
            updated_plan["supersedes"] = f"v{version:03d}"
            updated_plan["change_summary"] = "Added EU Publications Office CELLAR linked-acts sweep."
            updated_plan["sources"] = [*newest_plan.get("sources", []), addition]
            plan_written = f"monitoring-plan/v{version + 1:03d}.json"
            _idempotent_memory_write(tools, plan_written, _json_text(updated_plan))
            validation = tools.validate_json("memory", plan_written)
            if not validation["valid"]:
                raise ValueError(f"{plan_written} failed post-write validation: {validation['errors']}")
            state["monitoring_plan_written"] = plan_written
        else:
            plan_written = newest_path

    artifacts = {
        "run_date": run_date,
        "baseline_versions_read":         {key: value["version"] for key, value in state["snapshot"]["cells"].items()},
        "monitoring_plan_read": state["snapshot"]["monitoring_plan_path"],
        "monitoring_plan_written": plan_written or state.get("monitoring_plan_written"),
        "sources_checked": source_summary,
        "changes": change_documents,
        "alerts": alert_pairs,
        "gaps": [gap for _, result, _ in staged_results for gap in result["gaps"]],
    }
    source_content = _json_text(source_summary)
    changes_content = _json_text({
        "run_date": run_date,
        "changes": change_documents,
    })
    if not isinstance(json.loads(source_content), list) or not isinstance(json.loads(changes_content)["changes"], list):
        raise ValueError("weekly JSON output validation failed")
    _idempotent_artifact_write(outputs, f"{output_prefix}/sources.json", source_content)
    _idempotent_artifact_write(outputs, f"{output_prefix}/changes.json", changes_content)
    report = _build_report(
        run_date,
        state,
        [(cell, result) for cell, result, _ in staged_results],
        source_summary,
        alert_paths,
        health=state.get("service_health"),
    )
    _idempotent_artifact_write(outputs, f"{output_prefix}/watch-report.md", report)
    if run_reports is not None:
        _idempotent_artifact_write(run_reports, f"runs/{run_date}-watch.md", report)
    state["phase"] = "outputs_written"
    state["artifacts"] = artifacts
    _write_state(state_store, state_path, state, progress)
    return {
        "output_prefix": output_prefix,
        "report": report,
        "state": state,
        "artifacts": artifacts,
    }


def run_weekly_cells(
    client, deployment, run_date, max_steps, memory, outputs, run_reports,
    all_schemas, workdir, markets=None, categories=None, client_factory=None,
):
    datetime.date.fromisoformat(run_date)
    status = WeeklyStatusReport(run_reports or outputs, run_date)
    status.update()
    print(f"weekly run status: {status.path}", flush=True)
    try:
        status.health = check_service_health()
        for line in health_lines(status.health):
            print(line, flush=True)
        status.update()
        if not deployment:
            raise RuntimeError("AZURE_OPENAI_DEPLOYMENT is required for a weekly run")
        if client_factory is not None:
            client = client_factory()
        result = _run_weekly_cells(
            client, deployment, run_date, max_steps, memory, outputs, run_reports,
            all_schemas, workdir, markets, categories, progress=status.update,
            partial_report_path=f"partial-weekly/{run_date}/{status.path.rsplit('/', 1)[-1]}",
            health=status.health,
        )
    except Exception as exc:
        status.update(status="failed", error=exc)
        raise
    if result.get("partial"):
        status.update(result["state"], status="partial", partial_report=result["output_prefix"])
    else:
        status.update(result["state"], status="succeeded")
    return result

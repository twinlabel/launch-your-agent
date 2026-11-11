"""Resumable, isolated per-cell execution for weekly regulatory watches."""
import datetime
import json
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from jsonschema import Draft202012Validator

from runner import Tools, run_agent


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


def _celex_ids(text):
    return sorted(set(re.findall(r"\b\d{4}[A-Z]\d{4,6}\b", text)))


def _sources_for_cell(sources, market, category):
    return [
        source for source in sources
        if source.get("market") == market
        and source.get("product_category") in {category, "cross_category"}
    ]


def _validate_email(email):
    if not isinstance(email, dict):
        raise ValueError("alert email must be an object")
    for key in ("to", "subject", "body_markdown"):
        if key not in email:
            raise ValueError(f"alert email is missing {key}")
    if not re.match(r"^\[(CRITICAL|HIGH|MEDIUM|LOW)\] ", email["subject"]):
        raise ValueError("alert email subject must start with [SEVERITY] ")
    missing = [heading for heading in ALERT_HEADINGS if f"## {heading}" not in email["body_markdown"]]
    if missing:
        raise ValueError(f"alert email is missing sections: {', '.join(missing)}")


def _validate_cell_result(result, cell, sources, cellar_required, run_date, baseline_version, plan_version):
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

    checked_urls = set()
    for source_result in result["sources_checked"]:
        if not isinstance(source_result, dict):
            raise ValueError(f"{cell['cell']} contains a malformed source result")
        if source_result.get("result") not in {"no_change", "change", "source_unavailable"}:
            raise ValueError(f"{cell['cell']} contains an invalid source result status")
        if not source_result.get("source_name") or not source_result.get("source_url"):
            raise ValueError(f"{cell['cell']} source result is missing its name or URL")
        checked_urls.add(source_result["source_url"])

    expected_urls = {source.get("source_url") for source in sources}
    if cellar_required:
        expected_urls.add(CELLAR_URL)
    missing_urls = expected_urls - checked_urls
    if missing_urls:
        raise ValueError(f"{cell['cell']} did not report every configured source: {sorted(missing_urls)}")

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
        if event.get("source_url") not in checked_urls:
            raise ValueError(f"{cell['cell']} alert cites a source not reported as checked")
        _validate_email(alert.get("email"))
        alert_ids[alert["record_id"]] += 1

    material_ids = Counter(change["record_id"] for change in result["changes"] if change["material"])
    if alert_ids != material_ids:
        raise ValueError(f"{cell['cell']} must have exactly one alert per material change")
    if result["updated_records"] is None and result["changes"]:
        raise ValueError(f"{cell['cell']} has changes but no updated_records array")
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


def _write_state(outputs, path, state):
    outputs.write(path, _json_text(state))


def _idempotent_memory_write(tools, path, content):
    if tools.memory.exists(path):
        if tools.memory.read(path) != content:
            raise FileExistsError(f"refusing to overwrite different append-only memory file {path}")
        return
    tools.memory_write(path, content)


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


def _build_report(run_date, state, cell_results, source_summary, alert_paths):
    changes = [
        (cell["cell"], change)
        for cell, result in cell_results
        for change in result["changes"]
    ]
    material_count = sum(1 for _, change in changes if change["material"])
    lines = [
        f"# TwinLabel regulatory watch — {run_date}",
        "",
        "## Run status",
        "",
        "**No material changes** were verified." if material_count == 0 else
        f"Verified {material_count} material change(s).",
        "",
        f"- Baseline versions read: {', '.join(f'{key} {value}' for key, value in state['snapshot']['cells'].items()) or 'none'}",
        f"- Monitoring plan read: {state['snapshot']['monitoring_plan_path'] or 'not found'}",
        f"- Monitoring plan written: {state.get('monitoring_plan_written') or 'no update'}",
        "",
        "## Changes",
        "",
        "| Cell | Record | Type | Material | Confidence | Source |",
        "|---|---|---|---:|---|---|",
    ]
    if changes:
        for cell, change in changes:
            lines.append(
                f"| {cell} | {change['record_id']} | {change['change_type']} | "
                f"{'yes' if change['material'] else 'no'} | {change['confidence']} | "
                f"[official source]({change['source_url']}) |"
            )
    else:
        lines.append("| — | — | — | — | — | — |")

    lines.extend(["", "## Alerts", ""])
    lines.extend(f"- {path}" for path in alert_paths) if alert_paths else lines.append("- None.")
    lines.extend([
        "",
        "## Official sources checked",
        "",
        "| Source | Result counts (change / no change / unavailable) | Cells | URL |",
        "|---|---:|---|---|",
    ])
    for source in source_summary:
        counts = source["counts"]
        lines.append(
            f"| {source['source_name']} | {counts['change']} / {counts['no_change']} / "
            f"{counts['source_unavailable']} | {', '.join(source['cells'])} | "
            f"[official source]({source['source_url']}) |"
        )
    if not source_summary:
        lines.append("| None configured | — | — | — |")

    gaps = [gap for _, result in cell_results for gap in result["gaps"]]
    unavailable = [
        f"{source['source_name']} ({source['source_url']})"
        for source in source_summary if source["counts"]["source_unavailable"]
    ]
    lines.extend(["", "## GAPS & REQUIRES VERIFICATION", ""])
    if unavailable:
        lines.extend(f"- Source unavailable in at least one cell: {item}." for item in unavailable)
    if gaps:
        lines.extend(f"- {gap}" for gap in gaps)
    if not unavailable and not gaps:
        lines.append("- No source or claim was explicitly flagged as requiring verification.")
    lines.extend([
        "",
        "Coverage is limited to the configured official sources and the EU CELLAR sweep where "
        "applicable; this is not broad web discovery. No legal advice is provided.",
        "",
    ])
    return "\n".join(lines)


def run_weekly_cells(
    client,
    deployment,
    run_date,
    max_steps,
    memory,
    outputs,
    run_reports,
    all_schemas,
    workdir,
):
    """Run isolated cells, persist each completed result, and aggregate idempotently."""
    datetime.date.fromisoformat(run_date)
    tools = Tools(memory, outputs, workdir, run_reports=run_reports)
    index = tools.baseline_index()
    if not index["cells"]:
        raise RuntimeError("weekly watch cannot run: baseline_index returned no cells")
    plan_path = index.get("latest_monitoring_plan")
    if not plan_path:
        raise RuntimeError("weekly watch cannot run: no monitoring-plan version exists")
    plan = json.loads(memory.read(plan_path))
    sources = plan.get("sources", [])
    version_snapshot = {
        cell["cell"]: cell["latest_version"] for cell in index["cells"]
    }
    run_prefix = f"runs/{run_date}"
    state_path = f"{run_prefix}/state.json"
    state = None
    if outputs.exists(state_path):
        state = json.loads(outputs.read(state_path))
        if state.get("run_date") != run_date or state.get("snapshot", {}).get("cells") != version_snapshot:
            raise RuntimeError(
                f"existing weekly state {state_path} does not match the current baseline; "
                "use a new run date after reviewing the prior run"
            )
        if not _resume_plan_is_compatible(memory, state, plan_path):
            raise RuntimeError("monitoring plan changed since this run started; refusing unsafe resume")
    else:
        state = {
            "format_version": 1,
            "run_date": run_date,
            "phase": "processing_cells",
            "snapshot": {
                "cells": version_snapshot,
                "monitoring_plan_path": plan_path,
            },
            "cells": {},
        }
        _write_state(outputs, state_path, state)

    state["cells"] = state.get("cells", {})
    cell_prompt_template = (Tools.__module__ and __import__("pathlib").Path(__file__).with_name("prompts")
                            / CELL_PROMPT).read_text(encoding="utf-8")
    system_prompt = (Tools.__module__ and __import__("pathlib").Path(__file__).with_name("prompts")
                     / "system_prompt.md").read_text(encoding="utf-8")
    research_names = Tools.READ_ONLY | {"run_shell", "web_search"}
    research_tools = Tools(memory, outputs, workdir, allowed_tools=research_names, run_reports=run_reports)
    research_schemas = [
        schema for schema in all_schemas
        if schema["function"]["name"] in research_names
    ]
    staged_results = []

    for position, cell in enumerate(index["cells"], start=1):
        cell_name = _cell_key(cell)
        market, category = cell_name.split("/", 1)
        slug = f"{position:03d}-{_slug(market)}-{_slug(category)}"
        result_path = f"{run_prefix}/cells/{slug}.json"
        cell_state = state["cells"].get(cell_name, {})
        if cell_state.get("status") == "staged" and outputs.exists(result_path):
            result = json.loads(outputs.read(result_path))
            selected_sources = _sources_for_cell(sources, market, category)
            baseline_path = cell["path"]
            baseline = json.loads(memory.read(baseline_path))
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
            )
            staged_results.append((cell, result, result_path))
            continue

        baseline_path = cell["path"]
        baseline = json.loads(memory.read(baseline_path))
        selected_sources = _sources_for_cell(sources, market, category)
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
        planned = {
            "source_name": source.get("source_name"),
            "source_url": source.get("source_url"),
            "topic": source.get("topic"),
            "last_verified_date": source.get("last_verified_date"),
            "what_to_watch": source.get("what_to_watch"),
        } for source in selected_sources
        task = cell_prompt_template.format(
            RUN_DATE=run_date,
            CELL=cell_name,
            BASELINE_PATH=baseline_path,
            BASELINE_VERSION=cell["latest_version"],
            PLAN_PATH=plan_path,
            PLAN_VERSION=f"v{_path_version(plan_path):03d}",
            SOURCES_JSON=json.dumps(planned, ensure_ascii=False, indent=2),
            CELEX_JSON=json.dumps(celex, ensure_ascii=False),
        )
        state["cells"][cell_name] = {"status": "in_progress", "result_path": result_path}
        _write_state(outputs, state_path, state)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": task},
        ]
        print(f"== weekly cell {position}/{len(index['cells'])}: {cell_name}", flush=True)
        try:
            text = run_agent(client, deployment, messages, research_tools, research_schemas, max_steps)
            result = _validate_cell_result(
                _parse_result(text), cell, selected_sources, has_celex, run_date,
                cell["latest_version"], f"v{_path_version(plan_path):03d}",
            )
        except Exception as exc:
            state["cells"][cell_name] = {
                "status": "failed",
                "result_path": result_path,
                "error": f"{type(exc).__name__}: {exc}",
            }
            _write_state(outputs, state_path, state)
            raise
        outputs.write(result_path, _json_text(result))
        state["cells"][cell_name] = {"status": "staged", "result_path": result_path}
        _write_state(outputs, state_path, state)
        staged_results.append((cell, result, result_path))

    state["phase"] = "committing"
    _write_state(outputs, state_path, state)
    records_schema = json.loads(memory.read("schema/record.schema.json"))
    event_schema = json.loads(memory.read("schema/alert-event.schema.json"))
    monitoring_source_schema = json.loads(memory.read("schema/monitoring-source.schema.json"))

    changes = []
    alert_paths = []
    source_groups = defaultdict(lambda: {"source_name": "", "source_url": "", "cells": set(),
                                         "counts": Counter()})
    for cell, result, _ in staged_results:
        market, category = cell["cell"].split("/", 1)
        for source in result["sources_checked"]:
            group = source_groups[source["source_url"]]
            group["source_name"] = source["source_name"]
            group["source_url"] = source["source_url"]
            group["cells"].add(cell["cell"])
            group["counts"][source["result"]] += 1
        for change in result["changes"]:
            changes.append((cell, change))

    change_documents = []
    alert_number = 0
    change_number = 0
    alert_pairs = []
    for cell, result, _ in staged_results:
        market, category = cell["cell"].split("/", 1)
        version = _path_version(cell["path"])
        if result["updated_records"] is not None:
            _validate_records(memory, result["updated_records"])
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
            _validate_schema(memory, wrapper, "schema/record.schema.json", "baseline wrapper records")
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
                email_path = f"{run_prefix}/outbox/{alert_number:03d}-email.json"
                event_path = f"{run_prefix}/outbox/{alert_number:03d}-event.json"
                outputs.write(email_path, _json_text(alert["email"]))
                outputs.write(event_path, _json_text(event))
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
    if cellar_results and not any(source.get("source_url") == CELLAR_URL for source in sources):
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

    source_summary = []
    for group in source_groups.values():
        counts = {key: group["counts"].get(key, 0) for key in ("change", "no_change", "source_unavailable")}
        source_summary.append({
            "source_name": group["source_name"],
            "source_url": group["source_url"],
            "cells": sorted(group["cells"]),
            "counts": counts,
        })
    source_summary.sort(key=lambda item: (item["source_name"], item["source_url"]))
    artifacts = {
        "run_date": run_date,
        "baseline_versions_read": state["snapshot"]["cells"],
        "monitoring_plan_read": state["snapshot"]["monitoring_plan_path"],
        "monitoring_plan_written": plan_written or state.get("monitoring_plan_written"),
        "sources_checked": source_summary,
        "changes": change_documents,
        "alerts": alert_pairs,
        "gaps": [gap for _, result, _ in staged_results for gap in result["gaps"]],
    }
    output_prefix = f"{run_prefix}"
    outputs.write(f"{output_prefix}/sources.json", _json_text(source_summary))
    outputs.write(f"{output_prefix}/changes.json", _json_text({
        "run_date": run_date,
        "changes": change_documents,
    }))
    report = _build_report(
        run_date,
        state,
        [(cell, result) for cell, result, _ in staged_results],
        source_summary,
        alert_paths,
    )
    outputs.write(f"{output_prefix}/watch-report.md", report)
    if run_reports is not None:
        run_reports.write(f"runs/{run_date}-watch.md", report)
    state["phase"] = "outputs_written"
    state["artifacts"] = artifacts
    _write_state(outputs, state_path, state)
    return {
        "output_prefix": output_prefix,
        "report": report,
        "state": state,
        "artifacts": artifacts,
    }

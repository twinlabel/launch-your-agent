#!/usr/bin/env python3
"""Writes one overview of the weekly watch runs and the source curator runs.

Output: outputs/overview/index.md (download with az storage blob download).
"""
import datetime
import json
import re

from runner import make_stores

MAX_REPORT_CHARS = 6000


def _field(text, label):
    match = re.search(rf"^- {re.escape(label)}: (.+)$", text, re.MULTILINE)
    if not match:
        return "—"
    bold = re.search(r"\*\*(.+?)\*\*", match.group(1))
    return bold.group(1).strip() if bold else match.group(1).strip().rstrip(".")


def _json_count(store, path):
    if not store.exists(path):
        return None
    doc = json.loads(store.read(path))
    return len(doc) if isinstance(doc, list) else None


def _weekly_section(runs, outputs):
    lines = ["## Weekly watch runs", "",
             "| Run date | Execution | Status | Cells | Source coverage | Changes |",
             "|---|---|---|---|---|---|"]
    status_files = [p for p in runs.list("run-status/") if p.endswith(".md")]
    for path in status_files:
        run_date = path.split("/")[1]
        text = runs.read(path)
        changes = _json_count(outputs, f"weekly/{run_date}/changes.json")
        lines.append(f"| {run_date} | {path.rsplit('/', 1)[-1][:-3]} | {_field(text, 'Execution status')} | "
                     f"{_field(text, 'Cell completion')} | {_field(text, 'Source coverage')} | "
                     f"{'—' if changes is None else changes} |")
    if not status_files:
        lines.append("| — | — | no weekly run recorded yet | — | — | — |")
    lines.append("")
    report_dates = sorted({p.split("/")[1] for p in outputs.list("weekly/") if p.endswith("watch-report.md")})
    if report_dates:
        latest = report_dates[-1]
        report = outputs.read(f"weekly/{latest}/watch-report.md")
        lines += [f"### Latest weekly report ({latest})", "", report[:MAX_REPORT_CHARS].rstrip(), ""]
        if len(report) > MAX_REPORT_CHARS:
            lines.append(f"_Report truncated; full file: outputs/weekly/{latest}/watch-report.md_")
            lines.append("")
    return lines


def _curator_section(memory, outputs):
    lines = ["## Source curator runs", ""]
    curator_dates = sorted({p.split("/")[1] for p in outputs.list("curator/") if p.endswith("report.md")})
    plans = sorted(p for p in memory.list("monitoring-plan/") if p.endswith(".json"))
    lines.append(f"Active monitoring plan: **{plans[-1] if plans else 'none'}**. Plan versions: {len(plans)}.")
    lines.append("")
    lines += ["| Run date | Tests run | Passed | Failed |", "|---|---|---|---|"]
    for run_date in curator_dates:
        tests = json.loads(outputs.read(f"curator/{run_date}/tests.json")) if outputs.exists(f"curator/{run_date}/tests.json") else []
        passed = sum(1 for t in tests if t.get("verdict") == "pass")
        lines.append(f"| {run_date} | {len(tests)} | {passed} | {len(tests) - passed} |")
    if not curator_dates:
        lines.append("| — | no curator run recorded yet | — | — |")
    lines.append("")
    if curator_dates:
        latest = curator_dates[-1]
        report = outputs.read(f"curator/{latest}/report.md")
        lines += [f"### Latest curator report ({latest})", "", report[:MAX_REPORT_CHARS].rstrip(), ""]
        if len(report) > MAX_REPORT_CHARS:
            lines.append(f"_Report truncated; full file: outputs/curator/{latest}/report.md_")
            lines.append("")
    return lines


def build_overview(memory, outputs, runs):
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = ["# TwinLabel Regulatory Watch — overview", "",
             f"Generated: {now}. Sources: weekly watch runs, source curator runs, and the monitoring plan.", ""]
    lines += _curator_section(memory, outputs)
    lines += _weekly_section(runs, outputs)
    return "\n".join(lines) + "\n"


def main():
    memory, outputs, runs = make_stores()
    content = build_overview(memory, outputs, runs)
    outputs.write("overview/index.md", content)
    print("overview written to outputs/overview/index.md")


if __name__ == "__main__":
    main()

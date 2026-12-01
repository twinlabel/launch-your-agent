Run one isolated market × category cell of the TwinLabel weekly regulatory watch.

Run date: {RUN_DATE}
Cell: {CELL}
Baseline file to read: {BASELINE_PATH} (version {BASELINE_VERSION})
Monitoring-plan file: {PLAN_PATH} (version {PLAN_VERSION})
Configured official sources for this cell:
{SOURCES_JSON}
CELEX identifiers found in this cell: {CELEX_JSON}

The orchestrator selected this cell from the baseline index. Do not read other baseline cells
or call baseline_index. First read README.md, then read the specified baseline and monitoring
plan files. Process only this cell.

Check every configured source for changes since the relevant record's last_verified_date.
Use only official sources as evidence. Verify each claim and date on its official document or
page with fetch_url or run_shell; search results and snippets are leads only. Record each source
as `no_change`, `change`, or `source_unavailable`. Do not claim a source was checked unless you
actually opened it. Never apply an EU rule to another market without that market's own official
source. Never estimate dates or imply that digital presentation satisfies a physical-label
requirement without official support. State uncertainty and confidence explicitly.

For each CELEX identifier, use the EU Publications Office CELLAR SPARQL endpoint to look for
linked works dated after the last sweep, and read any new work in full at
https://publications.europa.eu/resource/celex/<CELEX>. Treat this as an EU-law monitoring
check, not as evidence that an EU rule applies in another market. If the CELLAR check cannot
be completed, record a gap and source_unavailable.
Prefer `fetch_url` for documents. When using curl via `run_shell`, include `--fail`, request one
URL per command, and write the response to standard output so it can be captured as evidence.
An empty or redirected response is not a verified source check.

Do not write or modify any files: all tools available to you are read-only. Return only one
JSON object with exactly these top-level keys:
{
  "cell": "MARKET/category",
  "baseline_version_read": "vNNN",
  "monitoring_plan_version_read": "vNNN",
  "sources_checked": [
    {
      "source_name": "string",
      "source_url": "https://...",
      "result": "no_change | change | source_unavailable",
      "confidence": "high | medium | low",
      "note": "concise result and evidence"
    }
  ],
  "updated_records": null,
  "changes": [],
  "alerts": [],
  "gaps": []
}

When a verified change or genuinely new evidence updates the cell, set `updated_records` to the
complete resulting record array for this cell; otherwise leave it null. Each `changes` item must
contain `record_id`, `change_type`, `material`, `before`, `after`, `source_url`, and `confidence`.
For every change, its `record_id` must match a record in `updated_records`. Reuse the baseline ID
for an amendment or clarification; create a new ID only for a genuinely new requirement.
Allowed change types are `new_requirement`, `amendment`, `clarification`, `deadline_change`,
`enforcement_change`, `removed_or_replaced`, `digital_eligibility_change`, `scope_change`, and
`new_evidence`. Use only the first eight types for a material change.

For every material change, include exactly one matching alert:
{
  "record_id": "string",
  "event": {
    "event_type": "regulatory_change",
    "detected_at": "YYYY-MM-DD",
    "severity": "critical | high | medium | low",
    "markets": ["ISO market code"],
    "product_categories": ["category"],
    "regulation": "string",
    "change_type": "one of the first eight allowed types",
    "physical_label_impact": "string",
    "digital_label_impact": "string",
    "deadline": "YYYY-MM-DD or null",
    "date_not_confirmed": false,
    "source_url": "https://...",
    "confidence": "high | medium | low",
    "twinlabel_action": "string"
  },
  "email": {
    "to": ["[configured TwinLabel internal recipients]"],
    "subject": "[SEVERITY] [Market] — [one-line change]",
    "body_markdown": "All required alert sections, including Confidence and gaps"
  }
}

Set `date_not_confirmed` to true only when `deadline` is null because the official source does not confirm one; otherwise set it to false. The `event` and `email` must describe the same change and cite the same verified official URL.
Non-material changes must not have alerts. Include a GAPS item whenever a source or claim needs
verification; each GAPS item must be a plain string. Do not create a run report; the orchestrator
aggregates all cells and validates and persists the returned data.

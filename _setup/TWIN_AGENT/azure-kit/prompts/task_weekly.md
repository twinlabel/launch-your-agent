RUN_DATE: {RUN_DATE}

Run the weekly TwinLabel regulatory watch as of RUN_DATE.

Steps, in order:

1. Read the existing baseline from the memory store: call `baseline_index`, then read the highest version of every baseline/<MARKET>/<category>/ cell (one at a time) and of monitoring-plan/.
2. Check the official sources in the monitoring plan (and any official source the baseline records cite) for changes published since each record's last_verified_date. For each search, pass that date as `since` to `web_search`; its API results cover the official Federal Register and GOV.UK search APIs, while `planned_sources` points to matching sources already in the plan. This tool is not general web search. For other jurisdictions, use the official RSS/API/page listed by the monitoring plan, or record the source and discovery gap if no suitable feed/API is available.
3. Diff what you find against the stored baseline.
4. Update only records with a verified change or new evidence: write a new /baseline/<MARKET>/<category>/v<N+1>.json (full record set, with "supersedes" and "change_summary"). Never modify or delete an existing version.
5. Append every change, material or not, to /changelog/<run date>-<NNN>-<MARKET>-<category>.json. Never overwrite history.
6. Generate alerts only for material changes. For each one write outbox/NNN-email.json and outbox/NNN-event.json (with `write_output`) as specified in your instructions.
7. Write watch-report.md and /runs/<run date>-watch.md: the changes found (table), the alerts raised, sources checked, sources unavailable, and "GAPS & REQUIRES VERIFICATION". If no material changes are found, write a short "No material changes" run report instead, and still list sources checked and gaps.

Also write changes.json with `write_output`: {"run_date", "changes": [changelog entries written this run]}.

Additional steps for this run:
- Each weekly run must also sweep EU law systematically: for every CELEX number cited in the baseline, query the EU Publications Office CELLAR SPARQL endpoint for works linked to it that are dated after the last sweep, and read any new document in full through `https://publications.europa.eu/resource/celex/<CELEX>`. Add the sweep to the monitoring plan if it is not there.
- Do not imply that official-source checks provide broad web discovery. Report which official APIs, feeds, and pages were checked and any jurisdictions or topics not covered by a suitable source.
- Do not trust search snippets for dates. Confirm each date on the official page or document.
- Validate every file you wrote with `validate_json` before you finish.

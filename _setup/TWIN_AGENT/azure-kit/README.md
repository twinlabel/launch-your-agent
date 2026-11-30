# TwinLabel Regulatory Watch Agent: Azure kit

An Azure OpenAI / Microsoft Foundry version of the agent described in `twinlabel-regulatory-watch-agent-spec.md` (v7). The prompts come from the spec's Appendices A and B, with the platform-specific parts replaced by function-calling tools.

For the deployed architecture, current scope, schedule and run status, see [CURRENT_SOLUTION.md](CURRENT_SOLUTION.md).

## What is in the kit

| File | Purpose |
|---|---|
| `prompts/system_prompt.md` | The agent's system prompt. Appendix A with Claude Managed Agents paths and tool names replaced, plus four new rules (11 to 14) on tool use, working cell by cell, revision rounds and finishing |
| `prompts/task_weekly.md` | Appendix B, adapted, plus a CELLAR SPARQL sweep step |
| `prompts/task_baseline.md`, `prompts/task_topup.md` | **Reconstructed** from spec §6.1 and §6.2. The original task prompts were not in the files you shared, so check them against your own |
| `prompts/grader_system.md`, `prompts/rubric_*.md` | The independent grader and the rubrics. The weekly rubric is from the original. The baseline and top-up rubrics are reconstructed |
| `tools.json` | Eleven function definitions in the Azure OpenAI `tools` format |
| `runner.py` | Tool implementations, the model loop and command entry point |
| `weekly_workflow.py` | Isolated weekly cell jobs, durable checkpoints, validation and idempotent aggregation |
| `prompts/task_weekly_cell.md` | Read-only task contract for a single market × category cell |
| `Dockerfile` | Non-root Python image with the shell/PDF utilities required by the tools |
| `schedule_entrypoint.py` | Guards two UTC schedules so the watch runs at 08:00 Europe/Stockholm |
| `requirements.txt` | Python runtime dependencies |

## Tools

| Tool | What it does |
|---|---|
| `memory_list`, `memory_read` | Read the memory store (the baseline) |
| `memory_write` | Create a file. Append-only for baseline history; run reports can be revised between grader rounds |
| `baseline_index` | One call gives the latest version, record count and IDs of every cell. Without it the weekly run would have to read about 300 kB of baseline into the context |
| `write_output`, `read_output`, `list_outputs` | Deliverables and the outbox |
| `validate_json` | Checks files against the three schemas in `schema/`. Also checks the baseline wrapper keys, that `top10.json` has exactly 10 records, and the email subject and section headings |
| `run_shell` | `bash` in a scratch directory with network access. For `curl` against official APIs and for PDFs |
| `web_search`, `fetch_url` | Query the official Federal Register and GOV.UK APIs, find matching entries in the monitoring plan, and fetch official HTML/PDF pages |

## Setup

1. **Model.** In Azure AI Foundry, deploy the strongest reasoning model your subscription offers. Note the *deployment name*, not the model name.
2. **Storage.** Create containers for immutable baseline memory (`memory`), deliverables (`outputs`), and mutable run reports (`runs`). Enable blob versioning and an unlocked 365-day immutability policy on `memory`. Keeping `runs` separate allows the grader loop to revise the current run report without weakening baseline retention.
3. **Load the baseline.** Upload your exported `memory_export/memories/` folder into the `memory` container, with the same paths (`README.md`, `schema/`, `baseline/`, ...).
4. **Official-source discovery.** `web_search` queries the public Federal Register and GOV.UK APIs without a provider key, and returns matching official sources already in the monitoring plan. The weekly task also queries the EU Publications Office CELLAR SPARQL endpoint. This is not general web search: add official APIs or RSS feeds to the monitoring plan as needed for other jurisdictions, and report any coverage gaps. Confirm all findings with the official document or page.
5. **Run environment.** Build the image from this folder and run it as Azure Container Apps Jobs. Container Apps cron schedules are UTC, so use Monday 06:00 and 07:00 UTC schedules; the entry point runs the watch only when the local time is Monday 08:00 in `Europe/Stockholm`, skipping the other trigger after daylight-saving changes.
6. **Identity and model compatibility.** Use a user-assigned managed identity for model and storage access. No search-provider key is required. Set `RUNS_CONTAINER` for the run-report container. For `gpt-6.1-terra` through Chat Completions with function tools, set `REASONING_EFFORT=none`; this model rejects function tools when reasoning effort is enabled. To retain reasoning with function tools, use the Responses API instead.
7. **Weekly resumability and scope.** The weekly runner snapshots baseline and monitoring-plan versions, processes one cell per model conversation with bounded history compaction, and persists each validated cell result in the `runs` store before proceeding. Optional comma-separated `TWINLABEL_MARKETS` and `TWINLABEL_CATEGORIES` environment variables limit the cells to monitor; without them the full baseline is checked. Source-attempt records are persisted under the run checkpoint; changes require a matching successful captured document and a valid content hash. `fetch_url` returns at most 8,000 characters per call, with additional chunks available via `offset`, and duplicate successful fetches within a cell point back to the original result. Up to two format-correction retries are allowed when a cell response is invalid; if the response is empty, the runner removes the empty assistant turn and retries against verified tool results with JSON mode enabled. Empty-response diagnostics include the model finish reason, refusal, and token counts. Alert event change types and email subjects/sections are normalized from the validated change and event fields, not accepted as free-form model text. An unchanged copy of baseline records without changes is treated as no update. Re-running the same run date resumes staged cells and will not repeat completed cell calls; set `TWINLABEL_RUN_DATE` only when explicitly resuming a different run date. Older staged changes without captured evidence cannot be resumed without review. Final memory writes and published files are create-only and idempotent; published files live under `outputs/weekly/<YYYY-MM-DD>/`. Review that run's `watch-report.md`, `changes.json`, `sources.json`, and `outbox/` before treating it as complete. Do not manually remove a run's internal `_weekly/` checkpoint files while the run is active or may be resumed.

## First test (do this before a full run)

1. Run the weekly task against your migrated baseline with a new run date.
2. Check the report for the exact baseline versions read, per-source results, and the GAPS section. A no-change run must say "No material changes" and have no files in that run's `outbox/`.
3. If interrupted, rerun with the same run date to resume from staged cells. Do not modify the baseline or monitoring plan between attempts.

## Weekly execution status

Before each weekly attempt, the runner queries subscription-specific Azure
Service Health events for Azure OpenAI and the configured region, including
global events and active advisories, using the managed identity. Set
`AZURE_SERVICE_HEALTH_SUBSCRIPTION_ID` and `AZURE_SERVICE_HEALTH_REGION`;
the identity needs `Microsoft.ResourceHealth/events/read` at subscription
scope. The check looks back 365 days based on the event's last update and is
advisory: it does not skip or delay the watch. Its result is included in the
attempt status and new run's watch report. API, authentication and
configuration failures are reported as `unknown`, not healthy. An empty
event list does not guarantee availability; Service Health can lag or omit
issues, and Azure OpenAI requests can still fail.

Each watch attempt writes and updates a separate Markdown report in
`runs/run-status/<YYYY-MM-DD>/`. Cell completion counts validated cells against
selected cells; source coverage counts `change` and `no_change` checks against
all checks reported in validated cells. Unprocessed cells and unreported
sources are excluded, so source coverage is not a completeness guarantee.
Zero denominators are N/A. The published watch report also includes both ratios.
Check the execution status separately: a run can finish with coverage gaps or
fail after all cells were validated. Reports are stored, not emailed.

If a model request times out (HTTP 408, HTTP 504 after retries, or a client
timeout after retries), the cell is marked `timed_out` and remaining cells are
processed. The attempt ends as `partial`, not `succeeded`, with a provisional
report under `runs/partial-weekly/<YYYY-MM-DD>/`. No baseline changes, final
weekly outputs or alert drafts are committed on a partial attempt. Rerun the
same date to retry timed-out cells and reuse staged cells, subject to the
existing scope, baseline and monitoring-plan compatibility checks. Other errors
still fail the run. A job-level timeout or infrastructure termination cannot
be handled as a cell timeout.

An abrupt termination can leave the report marked `running`; failures before
storage is ready or a storage outage may prevent a report entirely. Check Azure
Container Apps execution history and logs as a fallback. The daylight-saving
guard's intentional skip is not a watch attempt.

## Differences from the original

- **Tools instead of a mounted store.** The original agent saw `/mnt/memory/` as files. Here the layout rules are enforced in `memory_write`, which is stricter than the original.
- **Run date is passed in.** The task message carries `RUN_DATE`.
- **No built-in fetch restriction.** The original `web_fetch` only fetched URLs that had first appeared in search results. `fetch_url` here fetches any http(s) URL.
- **Isolated weekly context.** The weekly generator does not carry one cell's search history into another cell. It returns a structured result and the runner stages it before continuing; it cannot write directly to memory or published outputs.
- **Round limits.** The baseline and top-up retain their original generator/grader rounds. Weekly runs use deterministic schema and consistency checks before committing or publishing each artifact; there is no whole-run model grader pass.

## Known limits

- **Search coverage is bounded.** The built-in APIs cover the Federal Register and GOV.UK. Other jurisdictions depend on official APIs, RSS feeds, and pages tracked in the monitoring plan; this does not discover arbitrary new websites.
- **Live-run verification is incomplete.** A scoped GPT-4o mini run completed in Azure and wrote outputs, but its final report contents have not been independently inspected due to blob access permissions. The scheduled GPT-6.1 Terra configuration still needs a successful scheduled run and artifact review.
- **API version and parameters.** `AZURE_OPENAI_API_VERSION` and `reasoning_effort` depend on the model you deploy. Remove `REASONING_EFFORT` if your model rejects it.
- **Security.** `run_shell` runs model-written commands. Run the container with no secrets in its environment (the tool already passes only `PATH`, `HOME` and `LANG`), a restricted identity and egress limited to what you need.
- **Alerts are drafts.** Nothing in the kit sends email. Add a separate step that reads `outbox/` and sends through Azure Communication Services or a Logic App.

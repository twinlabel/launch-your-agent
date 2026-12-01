# TwinLabel regulatory watch: current solution

Status as of 30 November 2026. This describes the deployed solution, not the full
scope envisioned in the original specification.

## Purpose and scope

The watch checks configured official sources for regulatory changes relevant to
TwinLabel, compares findings with a versioned baseline, and produces a report
and draft alerts. It is not legal advice and does not replace human verification.

The weekly configuration selects available baseline cells across Canada,
Germany, EEA, Spain, EU, France, Italy, Netherlands, Sweden, UK and US, and
seven product categories. The 30 November run selected 68 cells.

## Architecture

The workload runs in **Azure Container Apps Jobs**, not on the user's computer.
It calls an Azure OpenAI model deployment and stores state and outputs in Azure
Blob Storage. It is custom container code using Foundry/Azure OpenAI models;
it is not a Foundry-hosted agent or a Foundry routine.

| Component | Current configuration |
|---|---|
| Subscription | `a6623ab5-2dda-40ee-93b1-cbd2ab1a56b6` |
| Resource group / region | `rg-twinlabel-regulatory-watch` / Sweden Central |
| Azure OpenAI resource | `twinlabel-regwatch-1d5d78` |
| Scheduled model deployment | `gpt-6.1-terra`, with `REASONING_EFFORT=none` and `MAX_COMPLETION_TOKENS=12000` |
| Storage account | `sttlregwatch1d5d78` |
| Container registry | `acrtlregwatch1d5d78` |
| Weekly job image | `twinlabel-regulatory-watch:2026-11-30-health-v36` |
| Identity | User-assigned managed identity `id-twinlabel-regulatory-watch` |
| Logs | Log Analytics workspace `law-tlregwatch-1d5d78` |

The storage account requires HTTPS and does not allow public blob access.
The container uses a managed identity for Azure access; no search-provider API
key is required. Blob versioning is enabled, as are 30-day blob and container
soft delete for recovery. These controls are not a locked WORM policy. The
`memory` container has an unlocked 365-day immutability policy; output
immutability and retention requirements still need an explicit decision before
locking a policy.

### Storage layout

| Container | Purpose |
|---|---|
| `memory` | Versioned baseline, monitoring plan, schemas and change history; the runner uses append-only writes for baseline history. |
| `runs` | Per-run checkpoints and a copy of the watch report. |
| `outputs` | Published reports, source and change JSON, and draft alert files. |

Each actual weekly execution writes a separate progress report to
`runs/run-status/YYYY-MM-DD/<UTC timestamp>-<unique ID>.md`. It records
`running`, `succeeded`, `partial` or `failed`, with cell completion and source coverage
ratios, per-cell status, unavailable checks and gap counts. A resumed execution
gets its own report, including previously validated cells. Cell completion is
validated cells divided by selected cells; it can reach 100% before publication
finishes. Source coverage is `change` or `no_change` checks divided by all
reported checks in validated cells. It excludes unprocessed cells and does not
prove that every planned source was reported. Repeated source checks in
different cells count separately; gap entries may be duplicates. A ratio with
no denominator is N/A. A technically successful run can still have coverage
gaps, and the published watch report includes both ratios.

Reports are updated as checkpoints advance, but a killed process can leave
`running` behind. Startup failures before the report store is ready, storage
outages, and infrastructure failures can prevent a report or final update. The
intentionally skipped daylight-saving trigger is not a watch run and does not
create a watch status report. Check Azure execution history and logs as a
fallback; a separate watchdog would be needed for stronger guarantees. These
reports are stored in Blob Storage; they are not sent as notifications.

For a run dated `YYYY-MM-DD`, outputs are under
`outputs/weekly/YYYY-MM-DD/`: `watch-report.md`, `sources.json`, `changes.json`
and, when material changes are detected, `outbox/` event and email JSON files.
The checkpoint state is under `runs/_weekly/YYYY-MM-DD/`; the report copy is
`runs/runs/YYYY-MM-DD-watch.md`. These are container/blob paths, not local
files.

New runs also save source-attempt records under
`runs/_weekly/YYYY-MM-DD/evidence/<cell>/`. Successful `fetch_url` responses
include the captured raw body as base64 and a SHA-256 hash; failed and empty
fetches are recorded as failures. Responses exceeding 15 MB are recorded as
truncated failures. Search API responses and `run_shell` standard output are
also recorded where applicable; shell output is not necessarily a raw source
document. A shell fetch is considered verifiable only when it uses `--fail`,
contains one URL and returns non-empty captured standard output. `sources.json`
links source checks to available attempt records. Captured pages and URLs may
contain personal data; access and long-term retention need an explicit policy.

## Schedule

Two Azure jobs account for Stockholm daylight-saving changes:

| Job | UTC cron |
|---|---|
| `job-twinlabel-regwatch-mon-06` | `0 6 * * 1` |
| `job-twinlabel-regwatch-mon-07` | `0 7 * * 1` |

Both use the same image, model and scope (11 markets × 7 categories). The entry
point checks `Europe/Stockholm` time and runs only at **08:00 on Monday**,
skipping the other trigger. Each execution has a 14,400-second timeout. A
successful skipped trigger does not mean the weekly watch itself succeeded.

### Source curator

The source curator tests and ranks official sources and writes a new
`memory/monitoring-plan/vNNN.json` version. It is deployed separately from the
weekly jobs.

| Job | Trigger |
|---|---|
| `job-twinlabel-curator-fri-06` | `0 6 * * 5` UTC, paused (`0 0 31 2 *`) |
| `job-twinlabel-curator-fri-07` | `0 7 * * 5` UTC, paused (`0 0 31 2 *`) |
| `job-twinlabel-curator-manual` | Manual; start with `az containerapp job start`. Args: `curator --manual` |

The Friday gate runs the curator only at **08:00 on Friday** in
`Europe/Stockholm`. The curator's output must be reviewed before a new plan is
trusted. The 2026-11-22 manual run produced an incomplete plan (see
[overview](#overview-report)), so the Friday triggers were paused.

### Overview report

`outputs/overview/index.md` summarises every curator run (tests, pass and fail
counts, latest report), every weekly run (status, cell completion, source
coverage, changes), and the active monitoring plan. It is regenerated after
each curator and weekly execution. Download it with:

```
az storage blob download --account-name sttlregwatch1d5d78 -c outputs \
  -n overview/index.md -f index.md --auth-mode login
```

Your identity needs Storage Blob Data Reader on the account.

## Weekly workflow

1. Before each weekly attempt, query Azure Service Health for active Azure
   OpenAI incidents, maintenance and advisories affecting Sweden Central or
   global scope. The check searches events updated in the preceding 365 days.
   The result appears in the per-attempt status report; the first attempt's
   result is also retained in the final watch report. This is advisory: the
   watch proceeds even when events exist or the health query is unavailable.
   Unknown is reported explicitly, and no reported events is not a guarantee
   of availability.
2. Load the baseline index and select the configured cells. Snapshot their
   versions and the monitoring-plan version.
3. Process each cell in a separate model conversation using the relevant
   baseline and planned sources. Official-source discovery is bounded by the
   monitoring plan and available APIs; EU CELLAR is used where applicable. This
   is not general web search.
4. Check structured results, source-fetch evidence and consistency. An
   unverified or unavailable source is recorded as a coverage gap rather than
   treated as proof of no change. A change requires a matching successful
   document-fetch attempt, and its stored evidence is checked for integrity.
   This validates provenance, not whether the content actually supports the
   model's interpretation. Invalid results can receive up to two correction
   attempts.
5. Persist each validated cell result in the run checkpoint. If interrupted,
   rerunning the same date can resume staged cells, provided the scope and
   baseline/plan state remain compatible.
   A model request timeout marks only that cell `timed_out` and processing
   continues. If any cells time out, the execution is marked `partial` and a
   provisional report is written under `runs/partial-weekly/YYYY-MM-DD/`.
   No baseline changes, final weekly outputs or alert drafts are committed
   until all cells are validated. A same-date retry reuses staged results and
   retries timed-out cells, subject to the usual compatibility checks. HTTP 408,
   exhausted HTTP 504 retries and exhausted client timeouts are covered; a
   job-level timeout or infrastructure failure can still interrupt the run.
6. Validate and publish changes, versioned baseline updates where applicable,
   the source summary, the report and any draft alerts. Baseline history
   writes are append-only and idempotent. Published output writes are
   create-only: identical retry writes are accepted, while different content
   at an existing path fails rather than overwriting it.

The weekly workflow uses deterministic validation rather than a separate
whole-run model grader. The outbox contains **drafts only**: the kit does not
send email or deliver notifications.

### Future alert delivery

A delivery service would need a durable status record per logical change,
recipient and channel, an idempotency key, retry and failure handling, and an
explicit approval policy. It should read approved outbox drafts rather than
allowing the model to send directly. A queue and database outbox can provide
reliable retries, but a crash after a provider accepts an email and before the
sender records success can cause a duplicate. Avoiding that requires provider
support for a stable idempotency key or reconciliation; without it, exactly-once
delivery cannot be guaranteed. Acknowledgment is a separate recipient action,
not proof that an email was sent or read. No delivery service is configured.

## Token and reliability controls

- Each cell has its own conversation; older tool results are compacted.
- Source fetches return at most 8,000 characters per call, with pagination
  available. Successful duplicate fetches within a cell are cached.
- Azure rate-limit responses trigger bounded retries using the service's retry
  hint or exponential backoff; the job can still fail if limits persist or its
  timeout is reached.
- Scope filters reduce total work, but do not guarantee that an individual
  request or burst stays below tokens-per-minute or context limits.
- The scheduled deployment has 200,000 tokens/minute and 200 requests/minute
  allocated from the existing regional quota, and responses are capped at
  12,000 tokens. Token-aware pacing and automatic quota scaling have not been
  implemented. Actual calls and storage use can incur charges.

## Latest verified run and limitations

The scheduled watch on 30 November failed after 64 of 68 cells were staged:
an Azure OpenAI HTTP 408 interrupted `US/cross_category`. Its status report
recorded 213 verified checks out of 310 reported checks in staged cells. Three
subsequent cells were not processed and no final weekly report was published.
The timeout-continuation change was deployed afterward; it did not rerun this
execution.

### Historical preflight

The manually started GPT-4o mini execution
`job-twinlabel-regwatch-mon-06-xb9rk28` succeeded on 15 November 2026 after
resuming the scoped run dated `2026-11-14`. Logs show cells 3-6 being processed,
rate-limit retries and output generation under `weekly/2026-11-14`. Earlier
cells were resumed from checkpoints. The execution status is not a substitute
for reviewing the final report and source gaps.

At the time of that manual execution, the interactive Azure identity could not read the blob
containers because it lacked Blob Data Reader permission. Consequently, the
final report contents, change list and outbox have not been independently
inspected. Grant an appropriate **Storage Blob Data Reader** role at the
appropriate scope to a reviewer, then inspect the report and JSON artifacts.
Some source requests in the manual run failed or returned empty content, so
review the report's **GAPS & REQUIRES VERIFICATION** section before relying on
its findings.

The manual run predates source-snapshot capture; its historical snapshots
cannot be reconstructed from the new mechanism. Older staged results with
changes but without captured evidence will fail the new validation on resume
and require review rather than being silently published.

The scheduled jobs use a different model, `gpt-6.1-terra`; the successful mini
execution does not verify that the scheduled Terra run will succeed. An isolated
Terra preflight on 15 November completed all six cells using a 12,000-token
response limit and temporary local outputs, without changing production
baseline or reports. It recorded 57 gap entries and 25 unavailable source
checks; these counts may include duplicates. A separate model smoke test
confirmed that the 200,000 TPM allocation reached the data plane. These tests
do not guarantee availability or complete coverage on a later run. Monitor the
next actual 08:00 Stockholm run and review its artifacts.

## Operations and source files

- Inspect execution status in Azure Portal: **Container Apps Jobs** → select
  the job → execution history. Inspect container logs in the job or Log
  Analytics. Distinguish the DST skip from an actual watch run.
- Review `watch-report.md`, `sources.json`, `changes.json` and any `outbox/`
  files with a suitably authorized identity. A successful execution does not
  guarantee complete source coverage.
- To resume an interrupted run, use the same run date and compatible scope and
  baseline/plan state. Do not remove its checkpoint files while the run may be
  resumed. Manual job overrides must include all required environment values;
  they do not change the stored schedule.
- The implementation is in [runner.py](runner.py) and
  [weekly_workflow.py](weekly_workflow.py); the DST guard is in
  [schedule_entrypoint.py](schedule_entrypoint.py). See [README.md](README.md)
  for setup and [the specification](twinlabel-regulatory-watch-agent-spec.md)
  for the intended broader agent.

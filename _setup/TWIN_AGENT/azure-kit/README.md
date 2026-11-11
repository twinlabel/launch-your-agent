# TwinLabel Regulatory Watch Agent: Azure kit

An Azure OpenAI / Microsoft Foundry version of the agent described in `twinlabel-regulatory-watch-agent-spec.md` (v7). The prompts come from the spec's Appendices A and B, with the platform-specific parts replaced by function-calling tools.

## What is in the kit

| File | Purpose |
|---|---|
| `prompts/system_prompt.md` | The agent's system prompt. Appendix A with Claude Managed Agents paths and tool names replaced, plus four new rules (11 to 14) on tool use, working cell by cell, revision rounds and finishing |
| `prompts/task_weekly.md` | Appendix B, adapted, plus a CELLAR SPARQL sweep step |
| `prompts/task_baseline.md`, `prompts/task_topup.md` | **Reconstructed** from spec §6.1 and §6.2. The original task prompts were not in the files you shared, so check them against your own |
| `prompts/grader_system.md`, `prompts/rubric_*.md` | The independent grader and the rubrics. The weekly rubric is from the original. The baseline and top-up rubrics are reconstructed |
| `tools.json` | Eleven function definitions in the Azure OpenAI `tools` format |
| `runner.py` | Tool implementations, the model loop and the generator-plus-grader loop |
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

## First test (do this before a full run)

1. Run the weekly task against your migrated baseline with `--run-date` set to the last run date plus a few days.
2. Expect the result to be mostly "No material changes" with an empty outbox. If it invents changes, tighten the grader.
3. For a baseline-quality test, start from an empty store (keep only `README.md` and `schema/`) and restrict the task prompt to one cell, for example SE cosmetics. Compare the result with the three real versions in the spec's Appendix D.

## Differences from the original

- **Tools instead of a mounted store.** The original agent saw `/mnt/memory/` as files. Here the layout rules are enforced in `memory_write`, which is stricter than the original.
- **Run date is passed in.** The task message carries `RUN_DATE`.
- **No built-in fetch restriction.** The original `web_fetch` only fetched URLs that had first appeared in search results. `fetch_url` here fetches any http(s) URL.
- **Context trimming.** Old tool results are cut to 800 characters after 20 messages. The agent keeps its state in `notes/progress.md` and in the files it writes. Raise `keep_last` in `compact()` if your model has a large context.
- **Round limits.** 3 rounds for the baseline, 2 for the top-up and the weekly run, as in the original. Grader verdicts are saved in `outputs/grader/round-N.json`.

## Known limits

- **Search coverage is bounded.** The built-in APIs cover the Federal Register and GOV.UK. Other jurisdictions depend on official APIs, RSS feeds, and pages tracked in the monitoring plan; this does not discover arbitrary new websites.
- **Not tested against live Azure services.** The tool code was tested locally against the real schemas and sample files (memory writes, version checks, validation of a real top-10, event and email file). Calls to Azure OpenAI, Blob Storage and the official search APIs still require a live smoke test.
- **API version and parameters.** `AZURE_OPENAI_API_VERSION` and `reasoning_effort` depend on the model you deploy. Remove `REASONING_EFFORT` if your model rejects it.
- **Security.** `run_shell` runs model-written commands. Run the container with no secrets in its environment (the tool already passes only `PATH`, `HOME` and `LANG`), a restricted identity and egress limited to what you need.
- **Alerts are drafts.** Nothing in the kit sends email. Add a separate step that reads `outbox/` and sends through Azure Communication Services or a Logic App.

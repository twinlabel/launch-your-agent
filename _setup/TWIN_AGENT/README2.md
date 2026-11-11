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

## Tools

| Tool | What it does |
|---|---|
| `memory_list`, `memory_read` | Read the memory store (the baseline) |
| `memory_write` | Create a file. Append-only: refuses overwrites (except `runs/`), paths outside the layout, non-consecutive version numbers and invalid JSON |
| `baseline_index` | One call gives the latest version, record count and IDs of every cell. Without it the weekly run would have to read about 300 kB of baseline into the context |
| `write_output`, `read_output`, `list_outputs` | Deliverables and the outbox |
| `validate_json` | Checks files against the three schemas in `schema/`. Also checks the baseline wrapper keys, that `top10.json` has exactly 10 records, and the email subject and section headings |
| `run_shell` | `bash` in a scratch directory with network access. For `curl` against official APIs and for PDFs |
| `web_search`, `fetch_url` | Search (you supply the provider) and fetch with HTML and PDF to text |

## Setup

1. **Model.** In Azure AI Foundry, deploy the strongest reasoning model your subscription offers. Note the *deployment name*, not the model name.
2. **Storage.** Create a storage account with two containers (`memory`, `outputs`). On `memory`, enable blob versioning and an immutability policy, so that "append-only" does not depend only on the code.
3. **Load the baseline.** Upload your exported `memory_export/memories/` folder into the `memory` container, with the same paths (`README.md`, `schema/`, `baseline/`, ...).
4. **Search provider.** `runner.py` calls the Brave Search API if `BRAVE_API_KEY` is set. Replace `Tools.web_search` if you use something else, for example a Foundry grounding tool. Check that your provider can find official government pages.
5. **Run environment.** Build a container image with Python 3.11+, `pip install openai azure-storage-blob azure-identity jsonschema`, plus `curl`, `jq` and `poppler-utils` (for `pdftotext`). Run it as an Azure Container Apps Job. Use a cron trigger for the weekly run. Use a managed identity for storage and Key Vault for the API key.
6. **Environment variables.** See the top of `runner.py`.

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

- **Not tested against live Azure services.** The tool code was tested locally against the real schemas and sample files (memory writes, version checks, validation of a real top-10, event and email file). Calls to Azure OpenAI, Blob Storage and the search API were not.
- **API version and parameters.** `AZURE_OPENAI_API_VERSION` and `reasoning_effort` depend on the model you deploy. Remove `REASONING_EFFORT` if your model rejects it.
- **Security.** `run_shell` runs model-written commands. Run the container with no secrets in its environment (the tool already passes only `PATH`, `HOME` and `LANG`), a restricted identity and egress limited to what you need.
- **Alerts are drafts.** Nothing in the kit sends email. Add a separate step that reads `outbox/` and sends through Azure Communication Services or a Logic App.

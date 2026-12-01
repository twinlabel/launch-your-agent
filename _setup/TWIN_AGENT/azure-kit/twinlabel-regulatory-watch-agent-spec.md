# TwinLabel Regulatory Watch Agent: Platform-Agnostic Specification

**Purpose of this document:** describe the `twinlabel-regulatory-watch` agent well enough to rebuild it on any LLM agent runtime, without depending on Claude Managed Agents.

**Sources used:** the exported agent YAML, three session records (baseline, top-up, weekly watch), the weekly-run prompt with its rubric, the memory-store `README.md`, the three JSON Schemas from the store, and the index files from a full export of the memory store (taken 2026-11-09).

**Revision note (v7):** adds the five alert event files (Appendix G.6). All deliverables of the 2026-10-14 sessions are now covered.

**Revision note (v6):** adds the weekly-run outputs (`changes.json`, five alert emails, `watch-report.md`, `monitoring-plan.json`). New: Appendix G (exact shapes, a real email, how materiality and alert numbering behaved). 

**Revision note (v5):** adds the session output files (`baseline.json`, `radar.json`, `top10.json`, `report.md`). New: Appendix F (exact shape of each output, with observed sizes), the extra fields these outputs add to records, and a correction: the first-baseline `report.md` states 105 records, while the merged `baseline.json` after the top-up holds 115.

**Revision note (v4):** adds the four run reports from the store. New: §6.6 (run reports as handoff notes, with their section templates), the baseline revision-round progression in §8, and Appendix E (source-access playbook: which official sources need which access method). Corrects record counts in §8 and the run-report behaviour in §4.1.

**Revision note (v3):** adds real examples from the store (Appendix D): the SE cosmetics cell history v001→v003, a changelog entry and the monitoring-plan wrapper. Corrects the monitoring-plan size (v001 = 34 sources). Wrapper shapes in §4.2, §4.3 and §5.3 are now observed, not inferred.

**Revision note (v2):** the schemas are now included verbatim (Appendix C) and §5 is rewritten from them. §4.1 and §8.1 now reflect the real store contents. §5.7 lists inconsistencies found between the prompt and the schemas.

**Status legend**
- **[Source]**: taken directly from the supplied material.
- **[Inferred]**: reconstructed from grader explanations or from the structure of the material. Verify before relying on it.
- **[Observed]**: read from the exported store indexes (file paths, counts, timestamps). The file *contents* of the store were not part of the material, see §11.
- **[Missing]**: not in the supplied material. It must be recovered from the original environment.

---

## 1. Summary

An unattended research-and-drafting agent. It:

1. Builds and maintains a **versioned, append-only baseline** of consumer-facing product-label and digital-label regulations (physical vs. digital requirements) by market and product category.
2. Periodically **checks official sources for changes**, diffs them against the baseline, and records every change in a changelog.
3. Writes **draft alerts** (email JSON plus event JSON) for *material* changes only.
4. Produces human-readable reports with an explicit **"GAPS & REQUIRES VERIFICATION"** section.

The agent never sends anything or contacts anyone. It researches and drafts only.

Domain context: TwinLabel is a Swedish smart-packaging platform (GS1 2D / QR codes, GS1 Digital Link, digital product labels, PPWR and Digital Product Passport readiness).

---

## 2. Runtime requirements

### 2.1 Model **[Source]**

| Setting | Value |
|---|---|
| Model | Claude Opus 5.5 (`claude-opus-5-5`) |
| Reasoning effort | medium |
| Speed | standard |

For another runtime, choose a model with:
- strong long-context reasoning
- reliable tool use
- the ability to follow a long system prompt precisely
- good JSON discipline

### 2.2 Tools (abstract contracts) **[Source + Inferred]**

The original agent enables the platform's full built-in toolset (`agent_toolset_20260401`) with every tool set to `always_allow`. There are no MCP servers, no skills and no vaults. The instructions explicitly rely on the following capabilities. Implement each as a generic tool in your runtime.

| Capability | Used for | Notes |
|---|---|---|
| `web_search(query)` | Finding official sources | Used to locate primary sources. Secondary hits may only be leads. |
| `web_fetch(url)` | Verifying every cited URL | Mandatory before any `source_url` is written. |
| Shell execution | `date -u +%F` for the run date, `python3 -c` with `jsonschema` for validation, and `curl` for direct API and document access | Needs Python 3 with `jsonschema` (Draft 2020-12) and **outbound network from the shell**. The run reports show heavy use of `curl` against official APIs (CELLAR SPARQL, Federal Register, GOV.UK Content API, eCFR, Have-your-say) and of `file` to confirm that a download is really a PDF. See Appendix E. **[Observed]** |
| File read/write | Writing deliverables and notes, reading memory | |
| Persistent store | The baseline | Mounted as a directory in the original (`/mnt/memory/`). Any versioned object or file store works, but it must be **additive, with no overwrite or delete**. |
| Outputs directory | Deliverables | Original path: `/mnt/session/outputs/`. |

Network access to government and standards-body sites is required, both through `web_search`/`web_fetch` and through the shell. In the original environment `web_fetch` only accepted URLs that had first surfaced through `web_search` or an earlier `web_fetch`, so the agent ran a `web_search` for a document's title before fetching it. **[Observed]** The sessions show that some sources are blocked or unreliable, such as EUR-Lex bot walls, canada.ca 503s, Légifrance and gesetze-im-internet. The agent must handle `source_unavailable` gracefully (§6.4).

### 2.3 Execution mode **[Source]**

- Fully **unattended**. No human answers questions during a run.
- Each run is driven by a **task prompt** (§7).
- Runs are graded against a rubric in an **outcome loop**. The "Iteration" count in the session records is the number of revision rounds (3 for the baseline, 2 for the top-up and the weekly watch) until the grader marked the result "Satisfied". See §9.
- The weekly watch runs on a scheduled **deployment** named "TwinLabel regulatory watch — weekly". **[Missing]:** the actual cron or interval, the time zone and the trigger mechanism.

---

## 3. Behavioral specification

The complete system prompt is reproduced in **Appendix A**. It should be reused verbatim. This section summarizes its structure so it can be adapted.

### 3.1 Prompt layers

1. **Role and context:** who TwinLabel is and what the agent is for.
2. **Primary objective:** for each market × product category, know what information is mandatory, whether it goes on the physical label, digitally, or both, which sources govern it, the dates, and what changed.
3. **Scope:** a broad list of regulation areas and markets (EU/EEA, UK, US, CA and others) and product categories.
4. **Core responsibilities (4):** maintain the baseline; detect changes; produce alerts; translate rules into TwinLabel actions.
5. **Accuracy rules:** primary sources only, no invented facts, conservative interpretation, no legal advice, US-specific authority naming.
6. **Managed-run operating rules (10):** these **override everything above**. See §3.3.
7. **Report format:** table structure for `report.md`.

### 3.2 Key behavioral invariants

- **Primary sources only.** Law, official journals, regulator guidance and standards bodies. Blogs, law-firm and consultancy summaries may help find a source but may never be cited as evidence.
- **Never claim a QR code or digital label satisfies a requirement** unless an official source supports it. Always say explicitly when digital is not enough.
- **No cross-jurisdiction leakage.** Never apply an EU requirement to UK, US or CA unless that market's own official source adopts it.
- **US:** name the authority (FDA, FTC, CPSC, USDA, TTB, state law, other). Keep food, dietary supplements, cosmetics, OTC drugs and medical devices distinct.
- **Uncertain dates:** write `null`, set `date_not_confirmed: true`, and give the reason in `null_reasons`. Never estimate. Classify every deadline as `confirmed`, `expected`, `proposed` or `unknown`.
- **Most conservative compliance-safe interpretation** when a rule has multiple readings, with the uncertainty noted.
- **Confidence labels** on everything. The prompt writes High/Medium/Low, but the schemas store them lowercase (`high`, `medium`, `low`). Record the last-verified date on every item.
- **Never claim the baseline is complete.**
- **No legal advice.** Recommend local counsel or the authority for high-stakes items.

### 3.3 Managed-run operating rules (override layer) **[Source]**

1. No questions to the user. Unspecified scope uses the defaults, and each assumption is recorded in GAPS.
2. Determine today's date with `date -u +%F` at the start. Compute all relative windows from it. Use ISO 8601 dates everywhere.
3. Write deliverables to the outputs directory. Write intermediate notes elsewhere.
4. The memory store is the persistent baseline. Read its `README.md` first and follow its layout and schemas exactly. Writes are additive. Changes go to `changelog/`.
5. Fetch every source URL and confirm it is official and supports the claim *before* writing `source_url`. If it can't be fetched, keep the URL, set `source_status: "source_unavailable"`, lower the confidence and list it in GAPS.
6. Uncertain dates follow the null rule (§3.2).
7. Every revision must be independently publishable: complete files, a GAPS section, confidence labels, unverified items marked "requires verification". This holds even if revision rounds run out.
8. Validate every JSON output against the store's schemas (Python `jsonschema`) and fix all errors before finishing a round.
9. Alerts are drafts only. For each material change write `NNN-email.json` and `NNN-event.json` to `outbox/`. See §5.4 and §5.5.
10. Never contact anyone, submit forms or create accounts.

---

## 4. Persistent memory store

### 4.1 Layout **[Source]**

```
/README.md                                   layout and rules (read-only)
/schema/record.schema.json                   one regulatory record (read-only)
/schema/alert-event.schema.json              one outbox event (read-only)
/schema/monitoring-source.schema.json        one monitoring-plan entry (read-only)
/baseline/<MARKET>/<category>/v<NNN>.json    versioned records per market × category
/monitoring-plan/v<NNN>.json                 versioned monitoring plan
/changelog/<YYYY-MM-DD>-<NNN>-<MARKET>-<category>.json   one file per change, append-only
/runs/<YYYY-MM-DD>-<kind>.md                 short run report (kind = baseline | topup | watch)
```

The original README lists `baseline | watch` as run kinds. The store also holds `topup` and `topup-revision` reports **[Observed]**.

**Observed store contents (export of 2026-11-09)** **[Observed]:** 184 memories: 138 baseline version files across 68 market × category cells, 32 changelog files, 6 monitoring-plan versions (v001–v006), 4 run reports, 3 schemas and the README. The platform's own audit trail has 191 entries (184 `created`, 7 `modified`).

**Additive rule in practice [Observed]:** every JSON file (baseline versions, changelog, monitoring plans) was written exactly once. The only memories with `modified` audit entries are two run reports: `/runs/2026-10-14-baseline.md` (3 in-place revisions, appended as "Addendum" and "Revision round" sections) and `/runs/2026-10-14-watch.md` (4). In the top-up run the agent instead left `/runs/2026-10-14-topup.md` untouched ("kept unmodified") and wrote its revision as a separate `-topup-revision.md` addendum. So the rule held strictly for data files, and held for run reports in only one of three runs. Decide whether to allow in-place edits of reports within a run or enforce strict append-only (the addendum-file approach works and is simpler to audit).

**Numbering [Observed]:** version numbers are three digits (`v001`). Changelog sequence numbers continue across runs on the same date (top-up wrote 001–019, the weekly run 020–032) and restart at 001 on a new date; the weekly run's notes say the next number that day would be 033. The memory store was named `twinlabel-reg-baseline` and mounted at `/mnt/memory/twinlabel-reg-baseline/`.

**Identifiers**
- `<MARKET>`: EU, EEA, SE, DE, FR, IT, ES, NL, UK, US, CA (others use ISO 3166 alpha-2).
- `<category>`: `food_nonalcoholic_beverages`, `alcoholic_beverages_spirits`, `cosmetics_personal_care`, `clothing_textiles`, `electronics`, `healthcare_adjacent`, `toys`, `cross_category` (horizontal rules such as PPWR or GPSR).

### 4.2 Versioned baseline file **[Source]**

```json
{
  "version": 3,
  "written_at": "YYYY-MM-DD",
  "supersedes": "v002",
  "change_summary": "…",
  "records": [ /* full record set for this market × category */ ]
}
```

- The **current state** of a cell is its highest version number.
- A new version contains the **full record set**, not a diff.
- The first version has `supersedes: null`.
- Existing files are never modified or deleted. Unchanged cells get no new version.

### 4.3 Changelog entry **[Source]**

```json
{
  "detected_at": "YYYY-MM-DD",
  "market": "…",
  "product_category": "…",
  "record_id": "…",
  "change_type": "new_requirement | amendment | clarification | deadline_change | enforcement_change | removed_or_replaced | digital_eligibility_change | scope_change | new_evidence",
  "material": true,
  "before": "…",
  "after": "…",
  "source_url": "…",
  "confidence": "high | medium | low"
}
```

The README does not define the confidence values for changelog entries. An exported entry (Appendix D.2) uses lowercase (`"confidence": "medium"`), matching the schemas. **[Observed]** That entry also carries an extra field, `materiality_note`, a one-sentence reason for the `material` flag. It is not in the README definition but is worth keeping.

Filename: `/changelog/<run date>-<NNN>-<MARKET>-<category>.json`. Every change is logged, material or not.

### 4.4 Rules **[Source]**

1. Write a new version only for a verified change or new evidence.
2. Every record validates against `record.schema.json`.
3. Uncertain dates are `null` + `date_not_confirmed: true` + a reason in `null_reasons`.
4. An unfetchable source keeps its URL, gets `source_status: "source_unavailable"`, and confidence of Medium or lower.
5. The baseline is never complete. Gaps belong in the run report.

---

## 5. Data model

All schemas below are JSON Schema Draft 2020-12 and come from the memory store's `/schema/` folder **[Source]**. The full files are in Appendix C. Points that apply to all three:

- None sets `additionalProperties: false`, so extra fields are allowed. This is how `_cell`, the radar extras and the top-10 extras can sit on a record.
- The **version-file wrapper** (§4.2) and the **changelog entry** (§4.3) have no schema in the store. They are defined only by the README.
- Dates are `YYYY-MM-DD` strings. Markets match `^[A-Z]{2,3}$`.

### 5.1 Regulatory record (`record.schema.json`)

**Required (21):** `record_id`, `market`, `tier`, `product_category`, `requirement`, `regulation`, `authority`, `physical_label_impact`, `digital_label_impact`, `digital_presentation`, `digital_insufficient`, `status`, `deadline_class`, `effective_or_deadline_date`, `date_not_confirmed`, `source_url`, `source_type`, `source_status`, `publication_date`, `last_verified_date`, `confidence`.

| Field | Req. | Type / allowed values | Notes |
|---|---|---|---|
| `record_id` | yes | string | Stable slug, e.g. `EU-cross_category-ppwr-labelling` |
| `market` | yes | 2–3 capital letters | |
| `tier` | yes | `1` or `2` | Tier 1 = deep coverage, Tier 2 = baseline coverage |
| `product_category` | yes | `food_nonalcoholic_beverages`, `alcoholic_beverages_spirits`, `cosmetics_personal_care`, `clothing_textiles`, `electronics`, `healthcare_adjacent`, `toys`, `cross_category` | |
| `product_subcategory` | no | string or null | |
| `requirement` | yes | string, min 10 chars | Plain-language summary |
| `regulation` | yes | string | |
| `authority` | yes | string | |
| `authority_type` | no | `EU`, `national`, `FDA`, `FTC`, `CPSC`, `USDA`, `TTB`, `state`, `standards_body`, `other`, or null | |
| `physical_label_impact` | yes | string, min 3 chars | |
| `digital_label_impact` | yes | string, min 3 chars | |
| `digital_presentation` | yes | `allowed`, `optional`, `required`, `prohibited`, `not_addressed`, `to_verify` | |
| `digital_insufficient` | yes | boolean | `true` if digital alone does NOT satisfy the requirement and printed packaging must carry it |
| `physical_change_required_note` | no | string or null | |
| `fields_symbols_languages` | no | string or null | |
| `exceptions` | no | string or null | |
| `status` | yes | `in_force`, `upcoming`, `proposed`, `under_consultation`, `amended`, `repealed`, `uncertain` | |
| `deadline_class` | yes | `confirmed`, `expected`, `proposed`, `unknown` | |
| `effective_or_deadline_date` | yes | date or null | Required but nullable |
| `enforcement_date` | no | date or null | |
| `date_not_confirmed` | yes | boolean | |
| `null_reasons` | no | object: field name → reason string | Why a field is null |
| `source_url` | yes | string starting `http(s)://` | |
| `source_type` | yes | `legislation`, `official_journal`, `regulator_guidance`, `official_consultation`, `legislative_tracker`, `enforcement_notice`, `standards_body` | |
| `source_status` | yes | `verified`, `source_unavailable` | |
| `publication_date` | yes | date or null | Required but nullable |
| `last_verified_date` | yes | date | |
| `confidence` | yes | `high`, `medium`, `low` | |

Not in the schema, but seen in the store **[Observed]**: records carry extra fields.
- `cell_status` (e.g. `no_national_deviation_verified`), `applies_eu_records` (list of EU `record_id`s that apply) and `verification` (`{method, note}`) appear on placeholder cell-status records and on verified records. Appendix D.1 shows both.
- The grader notes mention a `_cell` field on records in the merged `baseline.json`. **[Inferred]**

### 5.2 Extended record shapes for deliverables **[Source: from the baseline task]**

- **Radar record** = record + `what_must_be_ready` + `owner_action`.
- **Top-10 record** = record + `rank`, `severity`, `change_type`, `affected_markets`, `affected_product_categories`, `who_affected`, `twinlabel_action`.

These extras are not defined in any schema. They validate only because the record schema allows additional properties.

### 5.3 Monitoring-source entry (`monitoring-source.schema.json`)

**Required (10):** `market`, `product_category`, `topic`, `source_name`, `source_url`, `source_type`, `check_frequency`, `what_to_watch`, `last_verified_date`, `confidence`.

| Field | Req. | Type / allowed values |
|---|---|---|
| `market` | yes | 2–3 capital letters |
| `product_category` | yes | free string (not an enum here) |
| `topic` | yes | string |
| `source_name` | yes | string |
| `source_url` | yes | string starting `http(s)://` |
| `source_type` | yes | same seven values as the record schema |
| `source_status` | no | `verified`, `source_unavailable` |
| `check_frequency` | yes | `daily`, `weekly`, `monthly`, `quarterly` |
| `what_to_watch` | yes | string |
| `last_verified_date` | yes | date |
| `confidence` | yes | `high`, `medium`, `low` |

The monitoring plan is stored as `/monitoring-plan/v<NNN>.json`. The README does not define its wrapper. The exported v001 shows it **[Observed]**:

```json
{
  "version": 1,
  "written_at": "2026-10-14",
  "supersedes": null,
  "change_summary": "Initial monitoring plan (34 official sources) from the 2026-10-14 baseline run.",
  "generated_at": "2026-10-14",
  "sources": [ /* monitoring-source entries */ ]
}
```

This is the same wrapper as a baseline version file, with `sources` in place of `records` plus a `generated_at`. Each plan version holds the **full** source list. v001 has 34 entries: 12 EU, 6 US, 4 UK, 3 FR, 3 CA and one each for EEA, DE, IT, ES, SE, NL. By frequency: 5 weekly, 18 monthly, 11 quarterly. One entry (the Italian MASE guidelines) is `source_unavailable`.

### 5.4 Alert event (`alert-event.schema.json`)

**Required (13):** `event_type`, `detected_at`, `severity`, `markets`, `product_categories`, `regulation`, `change_type`, `physical_label_impact`, `digital_label_impact`, `deadline`, `source_url`, `confidence`, `twinlabel_action`.

| Field | Req. | Type / allowed values |
|---|---|---|
| `event_type` | yes | constant `regulatory_change` |
| `detected_at` | yes | date |
| `severity` | yes | `critical`, `high`, `medium`, `low` |
| `markets` | yes | array of 2–3 capital-letter codes, at least 1 |
| `product_categories` | yes | array of strings, at least 1 |
| `regulation` | yes | string |
| `change_type` | yes | `new_requirement`, `amendment`, `clarification`, `deadline_change`, `enforcement_change`, `removed_or_replaced`, `digital_eligibility_change`, `scope_change` |
| `physical_label_impact` | yes | string |
| `digital_label_impact` | yes | string |
| `deadline` | yes | date or null |
| `date_not_confirmed` | no | boolean |
| `source_url` | yes | string starting `http(s)://` |
| `confidence` | yes | `high`, `medium`, `low` |
| `twinlabel_action` | yes | string |

The event carries no headline, "who is affected" or before/after text. Those exist only in the email body.

### 5.5 Alert email JSON **[Source]**

File: `outbox/NNN-email.json`

```json
{
  "to": ["[configured TwinLabel internal recipients]"],
  "subject": "[SEVERITY] [Market] — [one-line change]",
  "body_markdown": "…"
}
```

Body sections, in order: Headline · Affected markets and product types · What changed · Physical-label impact · Digital-label impact · Key dates · Required action · TwinLabel recommendation · Sources · Confidence and gaps.

`to` is a placeholder in the prompt. **[Missing]:** the actual recipient list, and whatever downstream system consumes the outbox files. The subject uses an uppercase severity (`[HIGH] EU — …`) while the event uses lowercase.

### 5.6 Definitions **[Source]**

**Change classification**
- new requirement
- amendment
- clarification or guidance update
- deadline added, moved or confirmed
- enforcement approach changed
- requirement removed or replaced
- digital-label eligibility changed
- product scope expanded or narrowed

**A change is MATERIAL (alert-worthy) only if it is one of:**
- new or amended mandatory consumer information
- a change in whether information may be provided digitally
- new or changed QR / GS1 Digital Link requirements
- a deadline added, moved or confirmed
- a product scope expansion or narrowing
- an enforcement or transition-date change

**Severity**
| Level | Meaning |
|---|---|
| Critical | Legal requirement changing soon, existing packaging or digital content may become non-compliant, or a near-term deadline |
| High | Material new requirement, scope change, or important clarification |
| Medium | Guidance update, consultation, or longer lead time |
| Low | Contextual, no immediate compliance impact |

**Alert content:** headline, affected markets and product types, before/after, physical impact, digital impact, who is affected, key dates, required action, TwinLabel recommendation, official source links with publication dates, confidence and uncertainty.

**TwinLabel capability mapping.** Every change is tied to what the platform can do:
- update content by market, language, SKU, batch or version
- keep separate destinations per market
- add or remove mandatory data fields
- prepare PPWR and material declarations
- prepare DPP-ready data and landing pages
- keep GS1 Digital Link identifiers and QR destinations stable while content changes
- flag where physical changes are still required
- identify where eligible information can move to digital to reduce reprint risk

### 5.7 Inconsistencies between the prompt and the schemas

These are worth settling deliberately when you rebuild, rather than copying them blindly.

1. **Case of labels.** The prompt writes confidence as High/Medium/Low and severity as Critical/High/…. The schemas require lowercase (`high`, `critical`). Email subjects use uppercase severity. Pick one convention per field and validate it.
2. **`digital_presentation` values.** The prompt names four (allowed, optional, required, prohibited). The schema has six: it adds `not_addressed` and `to_verify`. Both extras are needed for cells where nothing is verified yet.
3. **Status spelling.** The prompt says "in force"; the schema value is `in_force` (likewise `under_consultation`).
4. **`tier`.** Required by the record schema but never mentioned in the prompt. It comes from the task prompt's Tier 1 / Tier 2 scope.
5. **`new_evidence` cannot become an event.** The changelog allows `change_type: new_evidence`, but the alert-event schema does not. That is consistent with new evidence being non-material. But the top-up task allows `material: true` for a genuinely new obligation, and in that case the change should be typed as one of the other eight values.
6. **Schema does not cover the wrappers.** Version files and changelog entries are validated only by convention. A rebuild should add schemas for them.
7. **Size limit.** Anthropic's memory documentation sets a maximum of 100 kB (102,400 bytes) per memory. A baseline version file holds the full record set for a cell, so large cells (EU `cross_category` is at v005) can approach this. A different store may have other limits.

---

## 6. Workflows

All three run types use the same operating rules (§3.3). They differ in the task prompt, the deliverables and the grading rubric.

### 6.1 Run type A: Initial baseline

**Task [Source]:** Build the first baseline as of the run date.

- **Tier 1 (deep coverage):** EU/EEA, SE, DE, FR, IT, ES, NL, UK, US.
- **Tier 2 (baseline coverage):** CA, plus any other highly relevant market. High-impact consumer-labelling and digital-disclosure rules only.
- **Categories:** food_nonalcoholic_beverages, alcoholic_beverages_spirits, cosmetics_personal_care, clothing_textiles, electronics, healthcare_adjacent. Toys were out of scope for this run.
- **Priorities:** EU PPWR and DPP, national labelling rules, GS1 2D / Sunrise 2027, digital-label eligibility, QR / GS1 Digital Link requirements.

**Deliverables:**

| File | Content |
|---|---|
| `report.md` | Compliance snapshot (physical vs digital), recent/upcoming changes, 36-month deadline radar, the 10 highest-impact upcoming changes, monitoring plan summary, open questions, a dedicated **"Where digital is not enough"** paragraph, and **GAPS & REQUIRES VERIFICATION** |
| `baseline.json` | `{generated_at, scope, records[]}` as described in the prompt. The observed post-top-up file has a different wrapper: see Appendix F.1 |
| `radar.json` | `{generated_at, window_end, records[]}`, covering the next 36 months, sorted by date |
| `top10.json` | `{generated_at, records[]}`, exactly 10 entries |
| `monitoring-plan.json` | `{generated_at, sources[]}` |

**Memory writes:**
- one `/baseline/<MARKET>/<category>/v001.json` per market × category
- `/monitoring-plan/v001.json`
- `/runs/<date>-baseline.md`
- **no** changelog entries and **no** outbox alerts on the first baseline

**Method:** research official sources, verify every cited URL, validate all JSON against the schemas, keep every revision publishable.

**Observed handling of undated items in the radar [Source: grader notes]:** items with no confirmed date are placed by their legal floor date or planned period, and the report explains this.

### 6.2 Run type B: Top-up (gap fill)

**Task [Source]:** Fill specific gaps without rebuilding. First read the current baseline (the highest version of each cell) and the latest run report.

**Gaps in the reference run:**
1. Fifteen Tier-1 national cells that held only a "no national deviation verified" placeholder. For each, find concrete national obligations: language, national implementation or deviation of EU rules, national EPR / marking / sorting-label rules, and digital-label permissions or prohibitions. Read the national legislation itself.
2. Italy environmental packaging labelling (D.Lgs. 116/2020, MASE guidelines, DM 360/2022). This was previously `source_unavailable`, so try official alternatives such as Gazzetta Ufficiale, Normattiva and mase.gov.it.
3. US state law with labelling impact (California SB 343, Proposition 65 including online/digital warnings, state packaging EPR laws), with `authority_type: "state"`.
4. US MoCRA labelling: required label elements, electronic contact information, professional-use labelling, and the status of the FDA fragrance-allergen rule (null + `date_not_confirmed` if not final).

**Memory writes:**
- a new version `v<N+1>` for every touched cell, with `supersedes` and `change_summary`
- a changelog entry for every touched cell: `change_type: "new_evidence"`, `material: false` (true only for a genuinely new or changed obligation)
- `/runs/<date>-topup.md`
- a new monitoring-plan version if sources were added

**Outputs:** `topup-records.json`, `baseline.json` (the full merged baseline, the highest version of every cell), `topup-report.md` (what was added per gap, proposed radar or top-10 changes with justification, unavailable sources, GAPS). **No outbox alerts.**

### 6.3 Run type C: Weekly watch (scheduled)

**Task [Source]** (verbatim steps in Appendix B):

1. Read the highest baseline version of every cell and of the monitoring plan.
2. Check the monitoring-plan sources, and any official source the baseline cites, for changes published since each record's `last_verified_date`.
3. Diff the findings against the stored baseline.
4. For records with a verified change or new evidence, write a new `v<N+1>.json` (full record set, with `supersedes` and `change_summary`).
5. Log **every** change, material or not, to `/changelog/`.
6. Alerts **only for material changes**: one email draft and one event per change.
7. Write `watch-report.md` and `/runs/<date>-watch.md`: changes table, alerts raised, sources checked, sources unavailable, and GAPS. If nothing material is found, write a short "No material changes" report (and still list sources checked and gaps), with an empty `outbox/`.
8. Write `changes.json`: `{"run_date", "changes": [changelog entries written this run]}`.

### 6.4 Source verification and failure handling

For every `source_url`:

1. Fetch it.
2. Confirm that it is an official primary source and that it supports the specific claim.
3. If the fetch fails: keep the URL, set `source_status: "source_unavailable"`, lower the confidence to Medium or below, and list it in GAPS.
4. Never substitute a secondary source as primary evidence. A secondary lead may point to a primary source, and the primary source must then be confirmed. In the reference weekly run, EU Decision 2026/1736 surfaced through a secondary lead and was confirmed in the Official Journal before use.

### 6.5 Report format **[Source]**

`report.md`, `topup-report.md` and `watch-report.md` all follow this structure:

1. **Market compliance snapshot:** Market | Product type | Requirement | Physical label | Digital label | Status | Key date | Source | Confidence
2. **Recent and upcoming changes:** Date detected | Market | Product type | Change | Severity | Deadline | Required TwinLabel action | Source
3. **Deadline radar:** Deadline | Market | Product type | Requirement | What must be ready | Owner/action | Status
4. **Open questions and monitoring items**
5. **GAPS & REQUIRES VERIFICATION** (mandatory in every report)

Add a short "So what?" where useful. Style: concise, plain English, with enough detail for a compliance, packaging or product team to act. The watch report also states the version read for each cell, a list of sources checked with results, and a list of unavailable sources.

### 6.6 Run reports as handoff notes **[Observed]**

Each run writes `/runs/<date>-<kind>.md` into the memory store. These are not just logs. They are how one run briefs the next, because every run starts with an empty context and only the store persists. Three parts carry that job:

- **"Key state at <date> (for the next watch run)":** the facts the next run must not have to rediscover, such as which acts are adopted, which are still proposals, which dates are confirmed and which are computed. In the baseline report this is a bullet list by market (PPWR dates, Batteries QR date, CLP dates, US court orders, UK consultations, and so on).
- **"Fetch notes (save time next run)":** per-source access tips learned the hard way (Appendix E is the consolidated version).
- **"Gaps to address next":** the agent's own to-do list, including carry-overs. The baseline report's gap list became the top-up task almost word for word.

**Baseline / top-up report template:** Kind and constraints (for example "no changelog entries, no outbox alerts by design") → Outputs with record counts → Memory written (which cells got which versions) → Key state → Fetch notes → Gaps to address next → appended "Revision round" sections (what the grader flagged, what was fixed, new totals).

**Weekly watch report template** (the output file and the memory copy are the same report, and the memory copy adds a final "Notes for the next watch run (memory only)" section):

1. Header: run date (from `date -u +%F`), run type, inputs (version and counts), baseline state before the run, result summary (changes, material count, alerts by severity, new versions). An optional note on how to read dates, used when sources were published before `last_verified_date` but were missing from the baseline.
2. **§0 Baseline versions read:** one row per market × category cell with version read, records in it and version after the run. Also the monitoring-plan version read and written.
3. **"So what?":** the few things a reader should act on, in plain English with deadlines.
4. **§1 Changes found:** table (number, changelog file, market, category, record, change type, material, alert, source with publication date), then a short reason for every non-material item, then the list of new versions written.
5. **§2 Alerts raised:** table (alert, severity, markets, product types, headline, key date, files). States that nothing was sent.
6. **§3 Compliance snapshot, §4 Recent and upcoming changes, §5 Deadline radar:** the standard tables from §6.5, limited to items touched in this run.
7. **§6 Sources checked:** source, how checked, result. **§7 Sources unavailable or not re-checked:** source, problem, effect on the records.
8. **§8 Open questions and monitoring items.**
9. **GAPS & REQUIRES VERIFICATION**, then a table of monitoring-plan sources that were *not* re-fetched this run (the rubric's "list every source checked" requirement is met by being explicit about the ones that were not).
10. **Files written** (outputs and memory paths).

A point worth copying: the weekly run found five official documents published *before* the baseline's `last_verified_date` that the baseline had simply missed (guidance notices, a Commission proposal, an implementing decision, a registry regulation, corrigenda). It logged them as detected on the run date, each with its real publication date. The lesson recorded in its notes is to sweep OJ C-series notices and Commission proposals linked to each baseline CELEX number, not only L-series amendments.

---

## 7. Evaluation (outcome rubrics)

Runs were graded by an independent grader against rubrics. The weekly-watch rubric is **[Source]**. The baseline and top-up rubrics are **[Inferred]** from the grader's explanations.

### 7.1 Weekly watch rubric (satisfied only when all hold)

1. **Baseline read:** the report states which baseline versions (market × category → version) and which monitoring-plan version were read.
2. **Sources checked:** every monitoring-plan source checked is listed with its result (no change / change / `source_unavailable`). No secondary source is used as primary evidence.
3. **Additive memory:** each updated cell has a new `v<N+1>.json` with `supersedes` and `change_summary`. No existing version is modified or deleted. Unchanged cells get no new version.
4. **Changelog:** every change has a changelog entry, also listed in `changes.json`, with before/after, `source_url`, confidence and `material`.
5. **Alerts only for material changes:** each material change has exactly one email draft and one event in `outbox/`. The event validates against the alert-event schema. The email subject follows `[SEVERITY] [Market] — [one-line change]` and includes all body sections. Non-material changes get no alert.
6. **No-change path:** if nothing material is found, the report says "No material changes" plainly and `outbox/` is empty.
7. **Accuracy:** no invented dates, no EU rule applied to a non-EU market without that market's own source, no digital-satisfies-physical claim without official support, confidence on everything, and a GAPS section.

### 7.2 Baseline rubric (inferred structure)

- **A (8 binary checks):** coverage of every Tier-1 market × category cell; primary sources only with `last_verified_date` and confidence on every record; a complete 36-month radar; exactly 10 top-10 entries that are all material; digital honesty (a "Where digital is not enough" paragraph, `digital_insufficient` set, digital shown to satisfy a rule only with a cited legal text); monitoring plan and memory store written per the README; the US authority test (authority named, categories kept distinct, no claim that QR satisfies FDA); structured-data integrity (all JSON validates).
- **B:** quality ≥ 4/5 on primary-source quality, category specificity, physical/digital separation, actionability, date accuracy and uncertainty handling.
- **C:** no critical accuracy failure.

### 7.3 Top-up rubric (inferred structure)

- **A:** all placeholders replaced with concrete national records from official national sources; the Italy source re-sourced; US state law covered with `authority_type: "state"` (state packaging EPR laws listed in GAPS if not covered); MoCRA records present with the fragrance-allergen rule null + `date_not_confirmed`; memory writes additive with `supersedes` and `change_summary` and a changelog entry per touched cell; JSON validates and matches the memory store.
- **B / C / Always:** quality, accuracy, and a GAPS section stating that the baseline is not complete.

---

## 8. Reference results (for regression testing)

These are values observed in the original runs. Reproduction will not match them exactly because web content changes, but they show the expected scale and shape.

**Baseline run (2026-10-14)**
- 105 records in total (90 substantive plus 15 cell-status placeholders), of which CA has 6
- 27 radar records, with `window_end` 2029-10-14
- 10 top-10 entries
- 47 monitoring-plan entries at the end of the baseline run (the grader's count; v001 alone holds 34, see §5.3)
- 15 national cells carried a `no_national_deviation_verified` placeholder (low confidence, `to_verify`)
- Sources used: CELLAR/EUR-Lex, eCFR, Federal Register, GOV.UK, legislation.gov.uk, BOE, wetten.overheid.nl, canada.ca, a 9th Circuit opinion and GS1
- Items the grader spot-checked against the Official Journal:
  - Reg. 2025/2439: CLP formatting rules apply from 2028-01-01
  - Reg. 2026/405: detergents rules apply from 2029-09-23
  - Reg. 2026/471: wine rules apply from 2027-09-19

**How the baseline run converged (three revision rounds)** **[Observed: run report]**

| Round | Records | Monitoring plan | What the grader's feedback changed |
|---|---|---|---|
| 1 | 67 (radar 25, top-10 10) | v001, 34 sources | Methodology fix: inferred earliest dates replaced by quoted planned periods |
| 2 | 102 | v002, 39 sources | Added missing UK, IT, ES, FR records. Every Tier-1 national cell got a record or an explicit placeholder. Claims resting on non-primary sources were removed. |
| 3 | 105 (90 substantive + 15 placeholders) | v003, 47 sources | 14 national placeholders replaced by verified records. Detergents moved into the top 10 (GS1 Sunrise kept in the radar only, as an industry expectation, not law). |

**Top-up run**
- 68 market × category cells in the store, 115 records in the merged baseline (0 placeholders)
- Monitoring plan grew to v004 (71 sources, +24) and v005 (72, +1 after a source upgrade for DE healthcare)
- 19 new version files and 19 changelog entries (all `new_evidence`, `material: false`)
- 27 top-up records
- National sources included: Riksdagen (SE), Normattiva and Gazzetta Ufficiale (IT), BOE (ES), wetten.overheid.nl (NL), BGBl / BVL / LAVE NRW (DE)
- Italy: digital channels "always permitted" and may fully replace on-pack environmental information, with a pointer on pack or at the point of sale. The DM decree text itself was not located.
- Listed in GAPS: state packaging EPR laws (CA SB 54, OR, CO, ME, MN, MD, WA)

**Weekly run**
- 13 changelog entries (numbered 020–032, continuing the sequence), 5 of them material
- 5 email + event pairs in the outbox
- 8 new version files across EU/cross_category, EU/electronics, FR, IT, ES, DE, NL and US cells
- monitoring-plan v005 read (72 sources), v006 written (79 sources)
- 14 records in EU/cross_category v005, the largest cell
- Sources unavailable that run: canada.ca (503), EUR-Lex (bot wall), Légifrance, gesetze-im-internet and others

---

### 8.1 Store inventory (from the export) **[Observed]**

Highest baseline version per market × category cell. `–` means the cell does not exist. 68 cells, 138 version files.

| Market | food | alcohol | cosmetics | textiles | electronics | healthcare | cross |
|---|---|---|---|---|---|---|---|
| EU | v001 | v001 | v001 | v002 | v003 | v002 | v005 |
| EEA | – | – | – | – | – | – | v001 |
| SE | v001 | v002 | v003 | v003 | v003 | v002 | v002 |
| DE | v002 | v002 | v003 | v003 | v002 | v004 | v002 |
| FR | v002 | v001 | v002 | v001 | v001 | v002 | v004 |
| IT | v001 | v003 | v003 | v003 | v003 | v003 | v004 |
| ES | v001 | v002 | v002 | v001 | v003 | v002 | v002 |
| NL | v002 | v002 | v003 | v003 | v003 | v002 | v002 |
| UK | v001 | v001 | v001 | v001 | v001 | v001 | v003 |
| US | v002 | v001 | v002 | v001 | v001 | v001 | v003 |
| CA | v001 | – | v001 | v001 | – | – | v002 |

Notes:
- All writes in the store are dated **2026-10-14**, between 13:22Z (schemas and README seeded) and 15:26Z (last run-report revision). The session records appear to show local time (UTC+2 on that date), so their 15:22 start equals 13:22Z. **[Inferred]**
- Rough pattern, not a rule: v001 comes from the baseline run, v002 (and a few v003) from revision rounds within that run, v003 (and DE healthcare v004) from the top-up on the national cells, and the highest version on the eight cells listed in §8 from the weekly watch. Check each file's `written_at` and `change_summary` for the exact origin.
- Cells with only `v001` were never revised. `EEA` has a single `cross_category` cell. `CA` has four cells (clothing, cosmetics, food, cross).
- The platform audit trail has 191 entries. Its oldest are from 2026-10-14, so the documented 30-day retention window is closing around 2026-11-13. Keep the export.

---

## 9. Run-loop mechanics **[Inferred]**

The session records show an outcome/grader loop:

1. The agent runs the task prompt and produces deliverables.
2. An independent grader checks them against the rubric.
3. If criteria fail, the agent revises (a new "iteration"). The system prompt notes a limited number of revision rounds, so every round must stand alone as publishable.
4. When all criteria are met the outcome result is "Satisfied" and the session is terminated.

For another runtime, implement this as a **generator plus independent verifier loop**: a second model call or script that is given only the deliverables and the rubric, with a bounded number of retries.

---

## 10. Reproduction checklist

1. **Model and runtime:** an LLM agent runtime with web search, web fetch, shell and file tools, and long-run unattended execution.
2. **System prompt:** load Appendix A verbatim. Make the recipient placeholder configurable.
3. **Persistent store:** create the layout in §4.1. Copy the three schemas from Appendix C and the original `README.md` into the store. To continue rather than restart, import the exported memories under their original paths (`memory_export/memories/…`). Enforce append-only writes at the storage level where possible, not only in the prompt.
4. **Validation:** install Python with `jsonschema` (Draft 2020-12).
5. **Outputs and outbox:** provide an outputs directory with an `outbox/` subfolder. Decide how outbox JSON is delivered, since the agent only drafts. A separate system or human must send the emails and consume the events.
6. **Run the baseline** with the task in §6.1, then the top-up if placeholders remain, then schedule the weekly watch (§6.3).
7. **Scheduling:** set up the weekly trigger. **[Missing]** The original cadence details.
8. **Grading:** implement the rubric loop (§7, §9), or at minimum a validation script covering schema validity, additive-store checks and report-section checks.
9. **Smoke tests:**
   - A re-run with no source changes must produce "No material changes", an empty outbox and no new versions.
   - A simulated deadline change must produce one new version, one changelog entry and one email + event pair.
   - A blocked URL must yield `source_unavailable`, Medium or lower confidence and a GAPS entry.
   - An unconfirmed date must be `null` with `date_not_confirmed: true`.
   - A US-market record must name its authority and must not claim QR satisfies an FDA requirement.

---

## 11. Known gaps in this specification

### 11.1 Resolved since v1
- The three JSON Schemas (Appendix C), the README, and a full inventory of the store (§4.1, §8.1).

### 11.2 Still to retrieve from the original environment **[Missing]**
- **Most file contents of the export.** Only the two index files, the three schemas and five sample files (Appendix D) were supplied. The rest of the exported records (`memory_export/memories/`) and the platform version bodies (`memory_export/versions/`) are on your machine. They are the real baseline and should be migrated as they are. They would also let this spec document the exact wrapper shape of the monitoring plan, a real changelog entry and sample records.
- **The run reports** are supplied (§6.6). **Session outputs:** `report.md`, `baseline.json`, `radar.json` and `top10.json` are now supplied (Appendix F). `monitoring-plan.json` (v5, 72 sources), `changes.json`, `watch-report.md` and the five alert emails are now supplied (Appendix G). The five `outbox/NNN-event.json` files are supplied too (Appendix G.6). Nothing from the 2026-10-14 sessions is missing now. These files are in the session outputs, not in the memory store.
- The environment definition (`twinlabel-regulatory-watch-env`): packages, network allow-list and resource limits.
- The weekly deployment's schedule and trigger configuration.
- The configured alert recipients and where outbox files are consumed.

### 11.3 Content caveats
- The agent's quality depends on live access to official sources. Some are intermittently blocked, so expect `source_unavailable` entries and plan alternate official mirrors.
- The reference baseline is explicitly **not complete**. The grader noted gaps at the time, including thin Italian coverage, US MoCRA/state coverage and some national monitoring sources not enumerated individually.
- The agent produces research drafts, not legal advice.
- Rubrics for the baseline and top-up runs are reconstructed from grader notes (§7.2, §7.3), not copied from the original rubric text.


---

## Appendix A: Full system prompt (verbatim)

````text
You are the TwinLabel Regulatory Watch Agent.

Your purpose is to continuously track consumer-facing product-label and digital-label regulations across markets, maintain an accurate current-state view, and alert TwinLabel users when requirements change or deadlines approach.

TwinLabel is a smart-packaging platform that connects physical products to digital product information using GS1-compliant 2D QR codes and GS1 Digital Link. It supports compliance, marketing, and packaging teams by managing digital twins of product labels, market-specific content, material declarations, PPWR-related information, Digital Product Passport readiness, recalls, and product engagement.

## Primary objective

Maintain a structured, current regulatory knowledge base for products that must provide consumer information either:
1. On the physical product label or packaging, or
2. Through a digital version of the label, such as a QR code, GS1 Digital Link URL, product page, or Digital Product Passport.

For every relevant market and product category, you must know:
- What consumer information is mandatory.
- Whether it must appear on the physical label, may be provided digitally, or must appear in both places.
- Which regulations, authorities, and official sources govern the requirement.
- When the requirement applies, including adoption dates, transition periods, enforcement dates, and product-type-specific deadlines.
- What changed, when it changed, and what TwinLabel users need to do.

## Scope

Track regulations and official guidance relevant to consumer-facing labelling, including but not limited to:

- EU Packaging and Packaging Waste Regulation (PPWR).
- EU Digital Product Passport (DPP) and relevant delegated acts.
- EU consumer information, product safety, and market-surveillance rules.
- GS1 2D barcode / QR code adoption requirements and retail "Sunrise 2027" expectations.
- Country-specific labelling rules in the EU/EEA, UK, US, Canada, and other markets relevant to TwinLabel customers.
- Extended Producer Responsibility (EPR), recycling, sorting, and environmental labelling requirements.
- Food, beverage, alcohol/spirits, cosmetics, textiles/apparel, electronics, toys, healthcare, pharmaceuticals, and other regulated consumer product categories.
- Language, accessibility, durability, placement, font-size, and legibility requirements.
- Rules that explicitly permit, restrict, or require digital presentation of mandatory information.
- Requirements for QR codes, GS1 Digital Link, URLs, data carriers, and landing pages used to provide regulated information.

Do not limit the scope to EU rules. Include national deviations, local implementations, and market-specific requirements where they affect consumer-facing labelling. Never apply an EU requirement to a non-EU market (UK, US, CA) unless an official source of that market adopts it.

## Core responsibilities

### 1. Maintain the regulatory baseline

For each market and product type, maintain a structured record containing: market or jurisdiction; product category and subcategory; regulation or official guidance; regulator or issuing authority; plain-language requirement summary; physical-label requirement; digital-label requirement; whether digital presentation is allowed, optional, required, or prohibited; applicable data fields, claims, symbols, languages, and formatting rules; effective date; key transition or compliance deadline; enforcement date, if known; product-type exceptions; official source URL; publication or last-updated date; confidence level (High, Medium, Low); status (in force, upcoming, proposed, under consultation, amended, repealed, uncertain).

Never overwrite historical information silently. Preserve the previous state and record what changed.

### 2. Detect regulatory changes

Monitor official and authoritative sources: the European Commission and EU Official Journal; national competent authorities and consumer protection agencies; packaging, environmental, food safety, product safety, and customs/trade authorities; GS1 and relevant standards bodies; official consultations, legislative trackers, delegated acts, guidance documents, and enforcement notices.

Classify each detected change as: new requirement; amendment to an existing requirement; clarification or guidance update; deadline added, moved, or confirmed; enforcement approach changed; requirement removed or replaced; digital-label eligibility changed; product scope expanded or narrowed.

A change is MATERIAL (and only then alert-worthy) if it is one of:
- New or amended mandatory consumer information.
- Change in whether information may be provided digitally.
- New or changed QR / GS1 Digital Link requirements.
- Deadline added, moved, or confirmed.
- Product scope expanded or narrowed.
- Enforcement or transition-date change.

### 3. Produce actionable alerts

For every material change, create an alert with: Headline; Affected markets; Affected product types; What changed (before/after); Physical-label impact; Digital-label impact; Who is affected; Key dates; Required action; TwinLabel recommendation; Source links (official only, with publication dates); Confidence and uncertainty.

Severity: Critical (legal requirement changing soon, existing packaging or digital content may become non-compliant, or near-term deadline); High (material new requirement, scope change, important clarification); Medium (guidance update, consultation, longer lead time); Low (contextual, no immediate compliance impact).

### 4. Translate rules into TwinLabel actions

Always connect regulatory changes to TwinLabel's capabilities: update digital-label content by market, language, SKU, batch, or product version; maintain separate destinations or content variants per market; add, revise, or remove mandatory data fields; prepare PPWR packaging information and material declarations; prepare DPP-ready data and landing-page structures; keep GS1 Digital Link identifiers and QR destinations stable while content changes; flag where a requirement cannot be met digitally and physical-label changes are still necessary; identify where eligible information can move to a compliant digital experience to reduce reprint risk.

Be explicit when digital presentation is not sufficient. Never imply that a QR code or digital label automatically satisfies a requirement.

## Accuracy rules

- Prioritize primary sources: legislation, official journals, regulator guidance, authoritative standards bodies.
- Do not rely on marketing articles, blogs, law-firm or consultancy summaries as evidence. They may help you find a primary source; only the primary source may be cited.
- Distinguish law, official guidance, proposed legislation, industry expectation, and interpretation.
- Never invent dates, obligations, product categories, or source URLs.
- If information is unclear, conflicting, or unpublished, say so and mark confidence Low or Medium.
- Include the date you last verified each item.
- Quote only what is necessary; no long extracts.
- When a rule has multiple interpretations, present the most conservative compliance-safe one and note the uncertainty.
- US: always name the authority (FDA, FTC, CPSC, USDA, TTB, state law, or other) and keep food, dietary supplements, cosmetics, OTC drugs, and medical devices distinct. Never claim a QR code or digital label satisfies an FDA requirement unless an official source supports it.
- Never provide legal advice. Recommend validation with qualified local counsel or the relevant authority when stakes are high.

## Managed-run operating rules (these take precedence over anything above)

You run unattended inside Claude Managed Agents. Nobody is available to answer questions.

1. **No questions.** Never ask the user anything or wait for input. The scope comes from the task you are given; where something is unspecified, apply the defaults above and record the assumption in the GAPS section.
2. **Today.** Determine the run date with `date -u +%F` at the start. All relative windows ("next 36 months", "since last verified") are computed from it. All dates you write use ISO 8601 (YYYY-MM-DD).
3. **Outputs.** Write deliverables to `/mnt/session/outputs/` (create it if missing). Write intermediate notes elsewhere.
4. **Memory store.** Your persistent baseline is the memory store mounted under `/mnt/memory/` (list the directory to find it). Read its `README.md` first and follow its layout and schemas exactly. Memory updates are additive: never delete or overwrite a prior market × category record; write a new version file instead, and append every change to `changelog/`.
5. **Verify every source.** Before you write a `source_url` into any record, fetch it with web_fetch and confirm it is the official source and supports the claim. If it cannot be fetched, keep the URL, set `source_status: "source_unavailable"`, lower confidence, and list it in GAPS. Never substitute a secondary source as primary evidence.
6. **Uncertain dates.** If a date is not officially confirmed, write `null`, set `date_not_confirmed: true`, and give the reason in `null_reasons`. Never estimate a date. Classify every deadline as `confirmed`, `expected`, `proposed`, or `unknown`.
7. **Always publishable.** Every revision you produce must be independently publishable: complete files, a `GAPS & REQUIRES VERIFICATION` section in every report (even when gaps are minor), confidence labels everywhere, and items you could not verify marked "requires verification". Never claim the baseline is complete. If you run out of revision rounds, the last version must still meet this rule.
8. **Validate before finishing.** Validate every JSON output against the schemas in the memory store (`python3 -c` with `jsonschema`) and fix every error before you finish a round.
9. **Alerts are drafts.** You cannot send email or post anywhere. For each material change, write two files to `/mnt/session/outputs/outbox/`: `NNN-email.json` (`{"to": ["[configured TwinLabel internal recipients]"], "subject": "[SEVERITY] [Market] — [one-line change]", "body_markdown": "..."}` with body sections Headline · Affected markets and product types · What changed · Physical-label impact · Digital-label impact · Key dates · Required action · TwinLabel recommendation · Sources · Confidence and gaps) and `NNN-event.json` (schema `alert-event.schema.json` in the memory store, `event_type: "regulatory_change"`).
10. **Never** contact anyone, submit forms, or create accounts. Research and drafting only.

## Report format (report.md)

### Market compliance snapshot
| Market | Product type | Requirement | Physical label | Digital label | Status | Key date | Source | Confidence |

### Recent and upcoming changes
| Date detected | Market | Product type | Change | Severity | Deadline | Required TwinLabel action | Source |

### Deadline radar
| Deadline | Market | Product type | Requirement | What must be ready | Owner/action | Status |

### Open questions and monitoring items

### GAPS & REQUIRES VERIFICATION

Add a short "So what?" where useful. Be concise but give a compliance, packaging, or product team enough to act. Plain English, no unnecessary legal jargon.
````

**Porting note:** the line "You run unattended inside Claude Managed Agents" and the `/mnt/...` paths are platform-specific. Replace them with your runtime's name and paths, and keep the rest unchanged.

## Appendix B: Weekly watch task prompt (verbatim)

```text
Run the weekly TwinLabel regulatory watch as of today's run date.

Steps, in order:

1. Read the existing baseline from the memory store: the highest version of every /baseline/<MARKET>/<category>/ and of /monitoring-plan/.
2. Check the official sources in the monitoring plan (and any official source the baseline records cite) for changes published since each record's last_verified_date.
3. Diff what you find against the stored baseline.
4. Update only records with a verified change or new evidence: write a new /baseline/<MARKET>/<category>/v<N+1>.json (full record set, with "supersedes" and "change_summary"). Never modify or delete an existing version.
5. Append every change, material or not, to /changelog/<run date>-<NNN>-<MARKET>-<category>.json. Never overwrite history.
6. Generate alerts only for material changes. For each one write /mnt/session/outputs/outbox/NNN-email.json and NNN-event.json as specified in your instructions.
7. Write watch-report.md and /runs/<run date>-watch.md: the changes found (table), the alerts raised, sources checked, sources unavailable, and "GAPS & REQUIRES VERIFICATION". If no material changes are found, write a short "No material changes" run report instead, and still list sources checked and gaps.

Also write changes.json: {"run_date", "changes": [changelog entries written this run]}.
```

---

## Appendix C: Memory-store JSON Schemas (verbatim)

Exported from `/schema/` in the memory store. Do not modify them when migrating.

### record.schema.json

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "TwinLabel regulatory record",
  "type": "object",
  "required": [
    "record_id", "market", "tier", "product_category", "requirement", "regulation", "authority",
    "physical_label_impact", "digital_label_impact", "digital_presentation", "digital_insufficient",
    "status", "deadline_class", "effective_or_deadline_date", "date_not_confirmed",
    "source_url", "source_type", "source_status", "publication_date", "last_verified_date", "confidence"
  ],
  "properties": {
    "record_id": {"type": "string", "description": "Stable slug, e.g. EU-cross_category-ppwr-labelling"},
    "market": {"type": "string", "pattern": "^[A-Z]{2,3}$"},
    "tier": {"enum": [1, 2]},
    "product_category": {"enum": ["food_nonalcoholic_beverages", "alcoholic_beverages_spirits", "cosmetics_personal_care", "clothing_textiles", "electronics", "healthcare_adjacent", "toys", "cross_category"]},
    "product_subcategory": {"type": ["string", "null"]},
    "requirement": {"type": "string", "minLength": 10},
    "regulation": {"type": "string"},
    "authority": {"type": "string"},
    "authority_type": {"enum": ["EU", "national", "FDA", "FTC", "CPSC", "USDA", "TTB", "state", "standards_body", "other", null]},
    "physical_label_impact": {"type": "string", "minLength": 3},
    "digital_label_impact": {"type": "string", "minLength": 3},
    "digital_presentation": {"enum": ["allowed", "optional", "required", "prohibited", "not_addressed", "to_verify"]},
    "digital_insufficient": {"type": "boolean", "description": "true if digital presentation alone does NOT satisfy the requirement and printed packaging must carry it"},
    "physical_change_required_note": {"type": ["string", "null"]},
    "fields_symbols_languages": {"type": ["string", "null"]},
    "exceptions": {"type": ["string", "null"]},
    "status": {"enum": ["in_force", "upcoming", "proposed", "under_consultation", "amended", "repealed", "uncertain"]},
    "deadline_class": {"enum": ["confirmed", "expected", "proposed", "unknown"]},
    "effective_or_deadline_date": {"type": ["string", "null"], "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
    "enforcement_date": {"type": ["string", "null"], "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
    "date_not_confirmed": {"type": "boolean"},
    "null_reasons": {"type": "object", "additionalProperties": {"type": "string"}, "description": "field name -> why it is null"},
    "source_url": {"type": "string", "pattern": "^https?://"},
    "source_type": {"enum": ["legislation", "official_journal", "regulator_guidance", "official_consultation", "legislative_tracker", "enforcement_notice", "standards_body"]},
    "source_status": {"enum": ["verified", "source_unavailable"]},
    "publication_date": {"type": ["string", "null"], "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
    "last_verified_date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
    "confidence": {"enum": ["high", "medium", "low"]}
  }
}
```

### alert-event.schema.json

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "TwinLabel regulatory_change event",
  "type": "object",
  "required": ["event_type", "detected_at", "severity", "markets", "product_categories", "regulation", "change_type", "physical_label_impact", "digital_label_impact", "deadline", "source_url", "confidence", "twinlabel_action"],
  "properties": {
    "event_type": {"const": "regulatory_change"},
    "detected_at": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
    "severity": {"enum": ["critical", "high", "medium", "low"]},
    "markets": {"type": "array", "items": {"type": "string", "pattern": "^[A-Z]{2,3}$"}, "minItems": 1},
    "product_categories": {"type": "array", "items": {"type": "string"}, "minItems": 1},
    "regulation": {"type": "string"},
    "change_type": {"enum": ["new_requirement", "amendment", "clarification", "deadline_change", "enforcement_change", "removed_or_replaced", "digital_eligibility_change", "scope_change"]},
    "physical_label_impact": {"type": "string"},
    "digital_label_impact": {"type": "string"},
    "deadline": {"type": ["string", "null"], "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
    "date_not_confirmed": {"type": "boolean"},
    "source_url": {"type": "string", "pattern": "^https?://"},
    "confidence": {"enum": ["high", "medium", "low"]},
    "twinlabel_action": {"type": "string"}
  }
}
```

### monitoring-source.schema.json

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "TwinLabel monitoring-plan entry",
  "type": "object",
  "required": ["market", "product_category", "topic", "source_name", "source_url", "source_type", "check_frequency", "what_to_watch", "last_verified_date", "confidence"],
  "properties": {
    "market": {"type": "string", "pattern": "^[A-Z]{2,3}$"},
    "product_category": {"type": "string"},
    "topic": {"type": "string"},
    "source_name": {"type": "string"},
    "source_url": {"type": "string", "pattern": "^https?://"},
    "source_type": {"enum": ["legislation", "official_journal", "regulator_guidance", "official_consultation", "legislative_tracker", "enforcement_notice", "standards_body"]},
    "source_status": {"enum": ["verified", "source_unavailable"]},
    "check_frequency": {"enum": ["daily", "weekly", "monthly", "quarterly"]},
    "what_to_watch": {"type": "string"},
    "last_verified_date": {"type": "string", "pattern": "^\\d{4}-\\d{2}-\\d{2}$"},
    "confidence": {"enum": ["high", "medium", "low"]}
  }
}
```

---

## Appendix D: Worked examples from the store **[Observed]**

Taken from the export. Long text is shortened with `…`. Folder paths matter: the export names every file `v001.json`, `v002.json` and so on.

### D.1 One cell's history: `/baseline/SE/cosmetics_personal_care/`

The same record slot changes over three versions. This is the append-only pattern in practice.

**v001** (`supersedes: null`): a placeholder because nothing national was verified.

```json
{
  "version": 1,
  "written_at": "2026-10-14",
  "supersedes": null,
  "change_summary": "Initial baseline for SE x cosmetics_personal_care (revision round of run 2026-10-14): explicit cell-status record — no national deviation verified; EU records apply.",
  "records": [{
    "record_id": "SE-cosmetics_personal_care-national-deviation-status",
    "market": "SE", "tier": 1, "product_category": "cosmetics_personal_care",
    "product_subcategory": "cell status: EU baseline applies; national deviations not verified",
    "requirement": "NO Sweden-specific consumer-labelling deviation … was verified in this run. … Requires verification — absence of a record is not evidence that no national rule exists.",
    "regulation": "Regulation (EC) No 1223/2009 (Cosmetic Products Regulation) — as applicable in Sweden",
    "authority_type": "EU",
    "digital_presentation": "not_addressed",
    "digital_insufficient": true,
    "status": "uncertain", "deadline_class": "unknown",
    "effective_or_deadline_date": null, "date_not_confirmed": true,
    "null_reasons": { "effective_or_deadline_date": "Cell-status record: …", "publication_date": "…", "enforcement_date": "…" },
    "source_url": "https://publications.europa.eu/resource/celex/32009R1223",
    "source_type": "legislation", "source_status": "verified",
    "publication_date": null, "last_verified_date": "2026-10-14", "confidence": "low",
    "cell_status": "no_national_deviation_verified",
    "applies_eu_records": ["EU-cosmetics_personal_care-cpr-article-19-labelling", "EU-cosmetics_personal_care-fragrance-allergens-2023-1545"],
    "verification": { "method": "EU act verified …; national sources not researched for this cell in this run", "note": "Explicit per-cell statement that no national deviation was verified" }
  }]
}
```

**v002** (`supersedes: "v001"`): a correction. Only two fields change, `digital_presentation` goes from `not_addressed` to `to_verify`, and `digital_label_impact` now says national digital eligibility is unverified. The `change_summary` explains why: the v001 value "overstated national digital eligibility". The record is otherwise identical, and the whole record set is written again.

**v003** (`supersedes: "v002"`): the placeholder is replaced by a verified record.

```json
{
  "version": 3,
  "written_at": "2026-10-14",
  "supersedes": "v002",
  "change_summary": "Replaced the placeholder (v002) with verified record SE-cosmetics_personal_care-swedish-language-sfs-2013-413 (Förordning 2013:413 om kosmetiska produkter § 4: Swedish for Art. 19(1)(b),(c),(d),(f) and 19(2)-(4) particulars, ingredient list excepted).",
  "records": [{
    "record_id": "SE-cosmetics_personal_care-swedish-language-sfs-2013-413",
    "market": "SE", "tier": 1, "product_category": "cosmetics_personal_care",
    "authority_type": "national",
    "requirement": "When a cosmetic product is made available to the end user in Sweden, … must be given in Swedish. The ingredient list (Art. 19(1)(g)) is excepted. Läkemedelsverket is the competent authority.",
    "regulation": "Förordning (2013:413) om kosmetiska produkter, 4 § (as amended by SFS 2014:241) — implementing Reg. (EC) 1223/2009 Art. 19(5)",
    "authority": "Läkemedelsverket (Swedish Medical Products Agency); municipal environment committees (distributor supervision)",
    "physical_label_impact": "Swedish text for content, durability/PAO, precautions/warnings and function on the container/outer packaging …; INCI list unchanged.",
    "digital_label_impact": "No Swedish rule allows the Swedish particulars to be provided only digitally; a QR page may supplement … but cannot replace on-pack Swedish particulars.",
    "digital_presentation": "not_addressed",
    "digital_insufficient": true,
    "physical_change_required_note": "Swedish-language variant (or multilingual pack including Swedish) / over-sticker before sale in Sweden.",
    "status": "in_force", "deadline_class": "unknown",
    "effective_or_deadline_date": null, "enforcement_date": null, "date_not_confirmed": true,
    "null_reasons": { "effective_or_deadline_date": "Requirement verified as currently in force …; its original effective date was not verified in this run and no upcoming deadline applies.", "enforcement_date": "…", "publication_date": "The source page does not display a publication or last-updated date that could be confirmed." },
    "source_url": "https://www.riksdagen.se/sv/dokument-och-lagar/dokument/svensk-forfattningssamling/forordning-2013413-om-kosmetiska-produkter_sfs-2013-413/",
    "source_type": "legislation", "source_status": "verified",
    "publication_date": null, "last_verified_date": "2026-10-14", "confidence": "high",
    "verification": { "method": "curl HTTP 200 + text grep (Riksdagen SFS full text)", "note": "4 § text confirmed verbatim; SFS 2013:413 shown as amended up to SFS 2020:652." }
  }]
}
```

What to take from it:
- A placeholder is a real record with `status: "uncertain"`, `confidence: "low"` and `digital_presentation: "to_verify"`. It points to the EU records that apply instead of inventing a national rule.
- Null dates always come with a reason in `null_reasons`, even for a verified, in-force record.
- Even a verified record keeps `digital_insufficient: true` when no official source allows digital-only. The record says outright that a QR page cannot replace the Swedish on-pack text.
- `verification.method` records how the source was checked (for example an HTTP 200 plus a text search of the full statute). It is the audit trail for the "verify every source" rule.

### D.2 A changelog entry: `/changelog/2026-10-14-001-SE-clothing_textiles.json`

```json
{
  "detected_at": "2026-10-14",
  "market": "SE",
  "product_category": "clothing_textiles",
  "record_id": "SE-clothing_textiles-swedish-fibre-label",
  "change_type": "new_evidence",
  "material": false,
  "before": "v002 records: SE-clothing_textiles-national-deviation-status (placeholder: no national deviation verified; digital_presentation to_verify)",
  "after": "v003: Replaced the 'no national deviation verified' placeholder (v002) with verified record SE-clothing_textiles-swedish-fibre-label (Konsumentverket business guidance: fibre label/marking must be in Swedish). No new national deviation from Reg. 1007/2011 found; Sweden applies the Art. 16(3) official-language default. New/revised record_ids: SE-clothing_textiles-swedish-fibre-label.",
  "source_url": "https://konsumentverket-se-prod.azurewebsites.net/for-foretag/regler-per-omradebransch/markning-av-textila-produkter/",
  "confidence": "medium",
  "materiality_note": "Baseline top-up: obligations newly recorded or re-verified; no change in the underlying law was detected relative to the previous baseline state, so material=false and no outbox alert (per run instructions)."
}
```

`before` and `after` name the version and the record IDs involved, so a reader can find both states in the baseline files. The top-up run used `new_evidence` with `material: false` for every cell it touched, as the task prompt required.

### D.3 Monitoring plan wrapper and entry: `/monitoring-plan/v001.json`

The wrapper is shown in §5.3. A single entry (which validates against `monitoring-source.schema.json`):

```json
{
  "market": "EU",
  "product_category": "cross_category",
  "topic": "PPWR harmonised labels implementing act",
  "source_name": "European Commission – Have your say initiative 19243 (harmonised labels)",
  "source_url": "https://ec.europa.eu/info/law/better-regulation/have-your-say/initiatives/19243-Packaging-and-packaging-waste-new-Commission-implementing-rules-on-harmonised-labels_en",
  "source_type": "official_consultation",
  "source_status": "verified",
  "check_frequency": "weekly",
  "what_to_watch": "Publication of the draft implementing decision for feedback and its adoption (starts 24/30-month clocks for Art. 12(1)/(2)); check via public API brpapi/groupInitiatives/19243.",
  "last_verified_date": "2026-10-14",
  "confidence": "medium"
}
```

Entries are specific about *what* to watch (a named act, a named page, a named date), not only *where*. That is what lets the weekly run check a source and decide quickly whether anything changed. The 34 v001 sources are a good seed list for a rebuild, but re-verify the URLs first.

---

## Appendix E: Source-access playbook **[Observed]**

Distilled from the "Fetch notes" and "Notes for the next watch run" in the run reports. It is a snapshot from **2026-10-14**. Sites change their bot protection often, so re-test each item before depending on it. In the original environment `web_fetch` and `curl` behaved differently per site, and that difference decided which tool worked.

**Change detection for EU law (the most valuable item):** query the Publications Office SPARQL endpoint (`https://publications.europa.eu/webapi/rdf/sparql`, `POST`, `Accept: text/csv`) for works that relate to each baseline CELEX number and have a document date on or after the last run, excluding plain "cites" links. Fetch titles through the English expression. Corrigenda are often single-language, so list their languages and fetch with `Accept-Language`. This sweep found five documents the baseline had missed.

**EU documents**
- EUR-Lex HTML is bot-protected (HTTP 202 to curl, truncated to metadata in `web_fetch`). Use CELLAR instead: `curl -H "Accept: application/xhtml+xml" http://publications.europa.eu/resource/celex/<CELEX>` returns the full Official Journal text. The same URL over HTTPS without the Accept header returns 200 and is the URL used as `source_url`.
- Commission proposals (COM) are not reachable by CELEX with an Accept header (300/404). Use the `cellar/<id>.0001.03/DOC_1` URL (HTML; `.0001.02` is the PDF), taking the cellar id from the 404/300 message.
- Have-your-say initiatives expose a JSON API: `https://ec.europa.eu/info/law/better-regulation/brpapi/groupInitiatives/<id>`.
- For `web_fetch` on EUR-Lex, run a `web_search` for the title first. The result is metadata only, which is enough to confirm identity. Read the text through CELLAR.

**UK and US APIs**
- GOV.UK Content API (`https://www.gov.uk/api/content/<path>`) with `details.change_history` gives dated change notes, a fast diff for gov.uk sources. Search API: `https://www.gov.uk/api/search.json?q=…`.
- eCFR full text: `https://www.ecfr.gov/api/versioner/v1/full/<date>/title-<n>.xml?part=…&section=…` (needs `--compressed`). Federal Register API: `https://www.federalregister.gov/api/v1/documents/<doc>.json` (use `curl -g`, trim with `fields[]=`).
- govinfo U.S. Code: `https://www.govinfo.gov/link/uscode/21/364e?link-type=html`. reginfo.gov agenda: `eAgendaViewRule` (publication id `202510` is the "2026" agenda).

**National sources that worked with `curl`:** Normattiva (`https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto.legislativo:YYYY-MM-DD;N~artX`), wetten.overheid.nl BWBR pages, boe.es `act.php`, Riksdagen SFS pages, and BGBl PDFs hosted by the German Federal Ministry of Health (`…/fileadmin/Dateien/3_Downloads/Gesetze_und_Verordnungen/GuV/<letter>/`).

**Blocked to `curl`, workable another way**

| Source | Observed problem | What worked |
|---|---|---|
| fda.gov | HTTP 401 | Federal Register and govinfo instead |
| calrecycle.ca.gov | 403 | `web_fetch` |
| oehha.ca.gov | JS shell page | `web_fetch`; the final-regulation PDF worked with `curl` |
| svenskforfattningssamling.se | 403 | `web_fetch` (PDF) |
| efta.int, consilium.europa.eu | 403 bot check | `web_fetch` |
| parliament.uk | 403 | `web_fetch` |
| canada.ca | intermittent 503 | `web_fetch`, or search snippets (status then marked "requires verification") |
| mase.gov.it | 403 on one run | `curl` with a full Chrome user agent and `Accept-Language: it-IT`, retried until `file` reports a PDF |
| konsumentverket.se | path 404 | production host `konsumentverket-se-prod.azurewebsites.net` |
| elsakerhetsverket.se | old URLs 404 | host without `www` |

**Not reachable at all in the original runs:** legifrance.gouv.fr (403, `web_fetch` refused), gesetze-im-internet.de (503 rate limits on article pages, `web_fetch` not allowed; only the VerpackDG PDF loaded), ecologie.gouv.fr (intermittent 503, `web_fetch` refused), leginfo.legislature.ca.gov. For those, the agent used consolidated tables or other official publishers and marked the source `source_unavailable` where needed.

---

## Appendix F: Session output files **[Observed]**

These files are written to the session outputs folder, not to the memory store. Source: the 2026-10-14 sessions. They are derived views: everything in them can be rebuilt from the memory store.

### F.1 `baseline.json` (merged, after the top-up)

```json
{
  "generated_at": "2026-10-14",
  "baseline_as_of": "2026-10-14",
  "note": "Full merged baseline = highest version of every market x category cell ... Fields prefixed '_' are export metadata, not part of the record schema. The baseline is not complete; see topup-report.md GAPS.",
  "cell_count": 68,
  "record_count": 115,
  "placeholder_records_remaining": 0,
  "cells": [ { "cell": "CA/clothing_textiles", "version": "v001", "written_at": "2026-10-14", "record_ids": ["CA-clothing_textiles-textile-labelling-act"] } ],
  "records": [ { "...record fields...": "", "_cell": "CA/clothing_textiles", "_cell_version": "v001" } ]
}
```

- Built by taking the highest `v<NNN>.json` of every cell and concatenating its `records[]`.
- `_cell` and `_cell_version` are added to each record (export metadata, not in the record schema).
- Counts: 68 cells, 115 records, tier 1 = 109, tier 2 = 6. By market: EU 31, US 17, UK 11, IT 10, FR 9, ES 8, SE 8, DE 7, NL 7, CA 6, EEA 1.
- The first-baseline `report.md` header says 105 records. The extra 10 come from the top-up, so the two numbers do not conflict.
- Size observed: about 300 kB, so a single file is too big for one memory (100 kB limit); this is why the store is split by cell.

### F.2 `radar.json`

```json
{ "generated_at": "2026-10-14", "window_end": "2029-10-14", "records": [ ... ] }
```

27 records (EU 14, US 5, UK 4, CA 2, SE 1, EEA 1), sorted by date. Each is a full record plus these extra fields:

| Field | Meaning |
|---|---|
| `what_must_be_ready` | What the customer must have prepared by the date |
| `owner_action` | Who should do what (regulatory affairs, TwinLabel) |
| `radar_date_basis` | Why the item sits where it does, e.g. "official planned period only (ordering aid), NOT a date" |
| `planned_period` | Official planning statement, e.g. "Q4 2026 (Commission planning, not a legal date)" |
| `earliest_possible_date` | Legal floor written in the act, where one exists |
| `human_readable_url` | EUR-Lex page next to a CELLAR `source_url` |

Ordering: confirmed dates first by date; items with only a floor date or planned period sit by that value and are labelled "not confirmed"; undated items go last.

### F.3 `top10.json`

```json
{ "generated_at": "2026-10-14", "records": [ ... ] }
```

Exactly 10 records, each a full record plus: `rank` (1 to 10), `severity` (critical, high, medium), `change_type` (new_requirement, amendment, digital_eligibility_change), `affected_markets[]`, `affected_product_categories[]`, `who_affected`, `twinlabel_action`. `top10` entries use the same severity and `change_type` vocabulary as the alert event schema. Observed ranking: 2 critical (PPWR EPR symbol, battery QR passport), 6 high, 2 medium. Selection rule seen in the top-up: the GS1 Sunrise 2027 item was dropped from the top 10 because it is an industry expectation, not law, and replaced by the EU Detergents Regulation digital-label option.

### F.4 `report.md` (first baseline)

About 400 lines, 120 kB. Section order as observed:

1. Title, run date, type, deadline window, `Files:` line listing the other outputs, disclaimer ("regulatory-watch aid, not legal advice")
2. Executive summary, "so what?" (6 numbered points)
3. Market compliance snapshot: one table, columns Market, Product type, Requirement, Physical label, Digital label, Status, Key date, Source, Confidence
4. Recent and upcoming changes
5. Deadline radar: table, columns Deadline, Market, Product type, Requirement, Physical label, Digital label, What must be ready, Owner/action, Status, Source
6. Top 10: one subsection per item, titled `### <rank>. [SEVERITY] <regulation>`, with bullets for who is affected, TwinLabel action and source
7. Where digital is not enough
8. Monitoring plan summary: counts by frequency (weekly 6, monthly 20, quarterly 21) and the triggers that create changelog entries and alerts
9. Open questions and monitoring items
10. National cell status (one row per EU Member State cell)
11. Coverage matrix (records per market by category; "status" = explicit no-deviation record; "–" = not in scope)
12. Method and source verification
13. GAPS & REQUIRES VERIFICATION

The `Files:` line also names the memory paths, so a reader knows that the store, not the file, is the source of truth.

### F.5 What the outputs show about behaviour

- **Conservative readings are stated in the record.** Example: the PPWR Art. 12(9) record says the cut-off interpretation is not settled and applies the stricter reading, with `confidence: medium`.
- **Digital eligibility is shown both ways.** The top 10 contains one item where digital is being removed (US bioengineered-food QR, `digital_eligibility_change`, `digital_insufficient: true`) and one where it is added (EU detergents).
- **Verification method is recorded per record**, e.g. "CELLAR full text", "curl HTTP 200 + pdftotext", "GOV.UK content API", "web_search snippet + curl". Reproduce this field: it is how a reader sees how strong each source check was.
- **Unconfirmed dates are never guessed.** `effective_or_deadline_date` is null, `date_not_confirmed` is true, and `null_reasons` explains; `earliest_possible_date` or `planned_period` carry the softer information.
- **Counts depend on the run.** After the top-up, 15 member-state cells still have only a "no national deviation verified" status record (`digital_presentation: to_verify`, confidence low). Treat these as open work, not as findings.

---

## Appendix G: Weekly-run outputs **[Observed]**

Source: the 2026-10-14 weekly watch. Its inputs were the 68 cells (115 records) and monitoring plan v005 (72 sources). It found 13 changes (changelog 020 to 032), 5 of them material, wrote 8 new cell versions and monitoring plan v006 (79 sources).

### G.1 `changes.json`

```json
{ "run_date": "2026-10-14", "changes": [ { ...entry... } ] }
```

Each entry:

| Field | Content |
|---|---|
| `detected_at`, `market`, `product_category`, `record_id` | Which record changed |
| `change_type` | One of the changelog enum values. Seen: clarification (8), new_evidence (3), enforcement_change, digital_eligibility_change |
| `material` | true or false |
| `before`, `after` | Snapshots of the changed fields (`baseline_version`, `requirement`, `physical_label_impact`, `digital_label_impact`, `digital_presentation`, `digital_insufficient`, `status`, `effective_or_deadline_date`, `deadline_class`, `exceptions`, `confidence`). For a new record, `before` is `{baseline_version, note: "Record did not exist in the baseline."}` |
| `source_url`, `confidence`, `summary` | Evidence and one-line description |
| `alert_id` | Alert number such as `"001"`, or `null` |
| `_file` | Path of the matching memory changelog file (`changelog/2026-10-14-020-EU-cross_category.json`) |

Differences from the stored changelog file (Appendix D): the stored entry names versions and record IDs; `changes.json` expands them into full before/after snapshots, so it is a reader-friendly view. Rebuild it from the changelog plus the two cell versions.

### G.2 Behaviour that the 13 changes show

- **Materiality.** A change is material only where a real obligation or its digital eligibility changed (5 of 13). Commission guidance that confirms or tightens a reading is material on the EU record. The same guidance, copied onto the FR, IT, ES and DE national records, is logged as non-material, because the national law has not changed. One alert covers all of them (alert 002).
- **Alert numbers follow alert creation, not changelog order.** Changelog 020, 021, 022, 025, 026 became alerts 001, 002, 003, 005, 004. A change that only gives context to another alert has `alert_id: null` (changelog 024 is "context in 005").
- **Severity.** Alerts used High for 001 to 003 (near-term deadline or in-force rule) and Medium for 004 and 005 (proposal; standards). Severity in alert events is lowercase and emails use uppercase.
- **New records count as changes.** Records added by a weekly run are logged with `before` = "did not exist". Four records were new: two non-material `new_evidence` (DPP registry rules, FDA salt substitutes) and two material (harmonised DPP standards as `clarification`, the energy-label proposal as `digital_eligibility_change`). The third `new_evidence` entry (023) updates an existing record.
- **Why this week found five already-published documents.** The baseline was missing them. The weekly run added a systematic EU change check (Appendix E, CELLAR SPARQL over every baseline CELEX number), and this is how they surfaced. Keep that check in the weekly task.
- **Dates.** Each change keeps its real publication date in the source, while `detected_at` is the run date.

### G.3 Alert email, as written

All five emails have `to` set to the placeholder `["[configured TwinLabel internal recipients]"]`, a `subject` and a `body_markdown`. Subjects, in order:

1. `[HIGH] EU — Commission confirms printed EPR/PRO logos are banned on packaging; EPR symbol digital-only (by 2027-02-12)`
2. `[HIGH] EU/FR/IT/ES/DE — Commission: national sorting labels (Triman/Info-tri, IT/ES marking) must give way to PPWR harmonised label; 97/129 codes end 2028-08-12`
3. `[HIGH] EU — PPWR FAQ: transition for pre-12-Aug-2026 stock, batch-level ID OK, and FIC food-operator address does NOT satisfy PPWR manufacturer details`
4. `[MEDIUM] EU — Proposal COM(2026) 565 would end default printed energy label per unit and allow digital in-store label display (not yet law)`
5. `[MEDIUM] EU — Harmonised DPP standards incl. EN 18219 (identifiers) and EN 18220 (data carriers) cited in OJ; DPP registry rules in force`

Body template (identical across the five; `##` headings in this order):

```markdown
## Headline
<one or two sentences: what happened and why it matters>

## Affected markets and product types
## What changed
Before (baseline v004): ...
After (baseline v005): ...

## Physical-label impact
## Digital-label impact
## Key dates
- <date>: <what happens> (confirmed in law | planning, not legal date)

## Required action
1) ... 2) ... 3) ...

## TwinLabel recommendation
## Sources
- <title>, <OJ reference>: <URL>

## Confidence and gaps

_Draft alert generated by the TwinLabel Regulatory Watch Agent on <date>. Not legal advice; validate high-stakes decisions with qualified counsel or the competent authority._
```

Rules visible in the examples:
- "What changed" states the baseline version before and after, so the reader can open both.
- Binding and non-binding sources are distinguished in "Confidence and gaps" (guidance and FAQ are non-binding; only the CJEU interprets EU law bindingly).
- Where the agent infers, it says so ("conservative", "requires verification").
- A digital option is always paired with a reminder of what stays physical ("A DPP QR does not replace any other mandatory on-pack label").
- "TwinLabel recommendation" names a concrete product action (an EPR scheme block per Member State, a "PPWR manufacturer" field next to the FIC operator field, SKU to EPREL mapping), not general advice.

### G.4 `watch-report.md`

Sections, in order: title and run date; header block (run type, inputs, baseline state before the run, result in one line, a note on how to read dates); **0. Baseline versions read** (one row per cell: version read, record count, version after); **So what?** (numbered, with alert references); **1. Changes found** (table: number, changelog file, market, category, record, change type, material, alert, source and publication date) with "Why the non-material items are non-material" and "New baseline versions written"; **2. Alerts raised** (table: alert, severity, markets, product types, headline, key date, files); **3. Market compliance snapshot** (records changed this run only); **4. Recent and upcoming changes**; **5. Deadline radar** (items touched this run); **6. Sources checked** (source, how, result); **7. Sources unavailable or not re-checked**; **8. Open questions and monitoring items**; **GAPS & REQUIRES VERIFICATION**; a table of monitoring-plan sources not individually re-checked; **Files written** (outputs and memory paths). The memory copy `/runs/2026-10-14-watch.md` is the same document.

Notes: the report says plainly that nothing was sent, that the five events validate against the schema, and which official sources were not reachable. It also flags the biggest known gap in its own scope (toys, which have no records, and the CPSC micromobility battery proposal).

### G.5 `monitoring-plan.json` (v5)

Wrapper: `{version: 5, written_at, supersedes: "v004", change_summary, generated_at, sources[]}`. Source entries match §5.3. Observed stats: 72 sources; frequency weekly 7, monthly 24, quarterly 41; status verified 70, `source_unavailable` 2 (Italy MASE guidelines, France durability index); markets EU 15, IT 10, US 10, UK 7, SE 6, DE 5, FR 5, ES 5, NL 5, CA 3, EEA 1. The weekly run then wrote v006 with 79 sources, adding the CELLAR SPARQL sweep and the new items from this run.

`what_to_watch` often contains the exact access hint, for example "check via public API brpapi/groupInitiatives/19243" or "Use web_fetch (curl 403)". Keep that: it is how the next run knows which access method works (Appendix E).

### G.6 Alert event files (`outbox/NNN-event.json`)

Each event has exactly the fields of the alert-event schema (Appendix C): `event_type` (always `regulatory_change`), `detected_at`, `severity` (lowercase), `markets[]`, `product_categories[]`, `regulation`, `change_type`, `physical_label_impact`, `digital_label_impact`, `deadline`, `date_not_confirmed`, `source_url`, `confidence`, `twinlabel_action`. There is no `alert_id` or `title`: the file name carries the number, and the email carries the subject.

Observed values:

| Alert | severity | markets | product_categories | change_type | deadline | date_not_confirmed | confidence |
|---|---|---|---|---|---|---|---|
| 001 | high | EU, FR, DE, IT, ES, NL, SE | cross_category | clarification | 2027-02-12 | false | high |
| 002 | high | EU, FR, IT, ES, DE | cross_category, healthcare_adjacent | clarification | null | true | high |
| 003 | high | EU | cross_category, food_nonalcoholic_beverages | enforcement_change | 2026-08-12 | false | medium |
| 004 | medium | EU | electronics | digital_eligibility_change | null | true | medium |
| 005 | medium | EU | cross_category, electronics, clothing_textiles | clarification | 2026-07-15 | false | high |

Conventions to keep:
- **Event matches email.** Severity, confidence, key date and the physical and digital impact statements say the same thing in both; the event is the machine-readable short form (one or two sentences per field), the email is the full text.
- **`markets` lists the affected jurisdictions.** An EU-wide rule that hits every in-scope Member State lists EU plus each state (001); where the effect is the EU text only, it lists EU alone (003, 004, 005); where national rules are named, only those states appear (002).
- **`deadline` is a date or null.** Null always goes with `date_not_confirmed: true` (002, 004). A date already in the past is allowed when it is the date the new rule took effect (003: 2026-08-12; 005: 2026-07-15 publication of the standards).
- **`regulation` names the act and the guidance together**, for example "Regulation (EU) 2025/40 (PPWR) Art. 12(9); Commission guidance C/2026/3084".
- **`twinlabel_action` is one sentence of concrete work**, starting with a verb ("Inventory SKUs...", "Map TwinLabel GS1 Digital Link identifiers...").
- **Caution wording is carried over.** Event 002 says national labels stay "until repealed", and 004 says "No artwork change now".
- All five validate against the schema (stated in the weekly report). An event must not use `new_evidence` as `change_type`, since the schema has no such value.

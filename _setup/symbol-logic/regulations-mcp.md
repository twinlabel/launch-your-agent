# Regulations MCP and the rule layer

Defines the contract between the rules service (`services/rules`) and the TwinLabel Regulatory Watch, and the **rule layer** that must exist before the engine can assess anything beyond presence checks.

> Status: DRAFT. Rule content, severities and article mappings below are proposals for regulatory review. Nothing here is a legal determination.

## Decisions

| Topic | Decision |
|---|---|
| Rule-layer storage | **Separate Blob container `rule-layer`**, not a folder in `memory`. |
| MCP server | **New Azure-hosted server only.** It is the single source of truth for assessments. The existing TwinLabel MCP is not used for assessment and does not get the new tools. |
| Retention | **10 years** for pinned baseline and rule-layer versions. Audit records that reference them are retained at least as long. Confirm with counsel. |
| Regulatory reviewer | **TBD (work in progress).** See "Reviewer gate" and "Dev self-review mode" below. |
| Current phase | **Development only, no external users.** The relaxed gate in "Dev self-review mode" applies to the dev environment only. |

### Reviewer gate

Until a named regulatory reviewer is registered, **no rule can reach `approved` under the `regulatory_reviewer` class**. In production, all seed rules stay `draft`, the server serves no rules for assessment, and the engine produces only presence checks of the FIC particulars plus `needs_review` findings, with everything else in `coverage.not_covered`. Do not work around this by self-approving under the real class, by setting `review.state` in code, or by treating `proposed` severities as reviewed. The only sanctioned exception is dev self-review mode below.

### Dev self-review mode

Lets the engine, annotator and golden tests be built against rules that load, without pretending legal review has happened.

**Environment switch.** The server reads `ENVIRONMENT` (`dev` or `prod`) from its deployment configuration, not from the request. The dev and prod deployments are separate. Production must not be able to enable dev mode through a request parameter, a flag in a rule file or an environment variable that CI or a client can change.

**Reviewer classes.** The reviewer registry (`reviewers.json`, admin-only storage) has a `reviewer_class` per entry:

| Class | Who | May approve | Served in |
|---|---|---|---|
| `regulatory_reviewer` | A qualified person with EU food-law expertise, not the rule's author | Any rule | dev and prod |
| `dev_unreviewed` | The developer, for testing | Any rule, including their own | **dev only** |

```json
{
  "reviewer_id": "rv-dev-01",
  "reviewer_class": "dev_unreviewed",
  "active_from": "2026-12-01",
  "active_to": null
}
```

**Rule fields.** An approved rule records the class that approved it:

```json
"review": {
  "state": "approved",
  "review_class": "dev_unreviewed",
  "reviewer_id": "rv-dev-01",
  "reviewed_at": "2026-12-01",
  "verified_against": "EUR-Lex 32011R1169 Art. 21, checked by developer, not legal review"
}
```

**Serving rules.**

1. `ENVIRONMENT=prod`: serve only rules with `review_class: regulatory_reviewer`. A `dev_unreviewed` rule is dropped entirely, even when `include_drafts` is requested. It is never listed, counted or returned.
2. `ENVIRONMENT=dev`: serve both classes, and mark every rule and response with `review_class`.
3. Every finding from a `dev_unreviewed` rule carries `review_class: dev_unreviewed`. The annotator, UI, JSON, CSV and evidence pack show the banner **"Unreviewed rules — development only"**. The evidence pack's coverage block lists the count of rules by review class.
4. Severity stays `severity_basis: proposed` for `dev_unreviewed` rules. Only a `regulatory_reviewer` may set `reviewed`.
5. The dev server's response includes `"environment": "dev"` and `"unreviewed_rules_served": true|false`, so a client can't mistake it for a production answer.

**CI rules.**

- Self-approval (author equals reviewer) is allowed **only** when `review_class` is `dev_unreviewed`, and **only** for files under `dev/`. It fails for `regulatory_reviewer` and for any `dev_unreviewed` file outside `dev/`.
- The CI check runs with `--production` for any change outside `dev/` and on `main`. A failure blocks the merge.
- A rule file with `review_class: dev_unreviewed` cannot be published to any container or version that the prod server reads. Enforce with a separate path or version prefix (for example `rule-layer/dev/...`), not only by convention.
- CI fails if a `dev_unreviewed` approval appears in a release marked for production.
- When a `regulatory_reviewer` is named, a rule is promoted by a new version in which that reviewer re-approves the same content. Dev approvals are never converted in place.

**Verification expectations.** Before approving a rule under `dev_unreviewed`, the developer checks the article reference and parameters against the EUR-Lex text and records what was checked in `verified_against`. Parameters not found in the source, must be omitted from `params` or marked `test_only: true`. This is a verification of sourcing, not legal review.

**Exit criteria (before any external user).** All of the following, or the dev mode stays off:

1. A named `regulatory_reviewer` and a deputy are registered.
2. All rules used for assessment are re-approved under `regulatory_reviewer` and published to the production path.
3. Counsel has confirmed the 10-year retention, and the `rule-layer` immutability policy is then locked.
4. The UI banner and the `environment` field are checked in an end-to-end test against the production deployment.
5. This dev mode's configuration is removed from the production deployment template.

When a reviewer is named, in production:

- Register reviewers in a small reviewer registry (pseudonymous `reviewer_id`, role, scope, active from/to). The mapping from ID to a real person is kept outside the rule layer.
- The rule author and the approving reviewer must be different people.
- Name a deputy. Set a review SLA for parent records the Watch flags as changed.

### Access and retention

- Container `rule-layer`: versions are immutable (Blob immutability policy), retained 10 years.
- Write access: CI pipeline and approved reviewers only. The MCP server has read-only access to both `memory` and `rule-layer`. The Watch job has Contributor on `memory` and `outputs` only, and **no access to `rule-layer`**. Do not grant it account-scope roles.
- CI/OIDC identity: Reader on `memory`, `rule-layer` and the `admin` container (container scope), so it can read the reviewer registry but not change it. The credential is a federated credential bound to one repository and one GitHub environment (`rule-gate`).
- App-to-app access to the rules service: the Entra app `regulations-mcp-dev` defines the app role `Rules.Read`. Only that role grants access. A user-delegated token without the role gets 403. Callers authenticate with client credentials and receive the role through an app role assignment. Container Apps Easy Auth validates the token signature, audience and issuer, and the server then checks the `roles` claim.
- The reviewer registry lives in the separate admin storage account, admin-only write. While the project has one developer, that person holds the admin role. Revisit when a second person joins.
- Record every role change (who, what, before, after) in the audit log. Role changes to live identities need explicit approval.
- Baseline versions pinned by an assessment must also be retained 10 years. Confirm that the Watch's own retention does not delete them, and snapshot pinned baseline versions into an immutable location if it does.
- Rule-layer and baseline versions contain no personal data. Reviewer IDs are pseudonymous. Customer artwork has its own, separate retention.

## Why a rule layer

The current baseline (blob container `memory`, written by the Container Apps Job) holds one record per requirement area, for example `EU-food_nonalcoholic_beverages-fic-mandatory-particulars` covering FIC Art. 9, 12-15, 17-35 and 44 in one record. Each record has regulation, source URL, effective date (field `effective_or_deadline_date`, with `date_not_confirmed` and `deadline_class`), status, confidence and verification date. It does **not** have severity, required action, applicable element types, per-article rule IDs or machine-checkable parameters (the x-height limit, for example, is free text).

The data contract and engine need those. They must live in the baseline, reviewed by a human, and not in application code or prompts.

## Architecture

```text
Regulatory Watch (Container Apps Job)
   └── writes baseline records ──► Blob container: memory (versioned)
Rule layer (human-authored, reviewed, versioned,
            written by CI / approved reviewers) ──► Blob container: rule-layer (immutable)
        │
        ▼
Regulations MCP server (new, Azure Container Apps, read-only)
   reads both containers, never writes
        │
        ▼
services/rules (deterministic engine)
```

- The MCP server is read-only and has no model calls. It is the only server the engine calls.
- Each assessment **pins** `baseline_version` and `rule_layer_version`. Both are stored in the audit record and returned on every response.
- If the server, Blob or either version is unreachable: return `assessment_unavailable` and queue a retry. Never fall back to model-generated rules.

## Rule layer schema

One file per market and baseline category, in container `rule-layer`: `EU/food_nonalcoholic_beverages/vNNN.json`. Each rule points to exactly one parent baseline record.

### Category mapping

The app contract uses `product_category: prepacked_food`. The baseline uses its own category keys. Map explicitly in one table, and do not rename either side:

| App `product_category` | Baseline category | Note |
|---|---|---|
| `prepacked_food` | `food_nonalcoholic_beverages` | Covers prepacked food and soft drinks |

Product types whose rules sit in other baseline categories (alcoholic beverages in `alcoholic_beverages_spirits`, supplements possibly in `healthcare_adjacent`) are **not covered** by this mapping. They must appear in `coverage.not_covered` and produce `needs_review`, never a silent pass.

```json
{
  "rule_id": "EU_FIC_ART21_ALLERGEN_EMPHASIS",
  "parent_record_id": "EU-food_nonalcoholic_beverages-fic-mandatory-particulars",
  "market": "EU",
  "member_states": [],
  "product_category": "prepacked_food",
  "product_types": ["solid_food", "beverage", "supplement"],
  "requirement": "Allergens listed in Annex II must be emphasised in the ingredients list.",
  "applies_to": ["ingredients_list", "allergen_declaration"],
  "check": {
    "type": "presence_and_style",
    "evaluator": "allergen_emphasis",
    "params": {}
  },
  "severity": "blocking",
  "severity_basis": "proposed",
  "required_action": "emphasize_allergens",
  "citation": {
    "regulation": "Regulation (EU) No 1169/2011",
    "article": "Article 21",
    "source_url": "https://eur-lex.europa.eu/..."
  },
  "effective_date": "2014-12-13",
  "conditions": [],
  "exemptions": [],
  "review": {
    "state": "draft",
    "reviewer_id": null,
    "reviewed_at": null,
    "verified_against": null
  },
  "confidence": "medium",
  "supersedes": null
}
```

Field rules:

- `check.evaluator` names an evaluator registered in `services/rules/engine.py`. A rule whose evaluator is not registered becomes `needs_review`, never skipped.
- `check.params` carries machine-checkable parameters, for example `{"min_x_height_mm": 1.2, "min_x_height_small_pack_mm": 0.9, "small_pack_area_cm2": 80}`. Parameter values must come from the cited source, not from engineering. All three values are in Art. 13(2)-(3) of Regulation (EU) No 1169/2011 as published (checked 2026-12-01, see `fic-seed-verification.md`). That check covers the 2011 text only. Amendments are not checked, so a reviewer must confirm against the consolidated text before production approval.
- `effective_date` on a rule may only narrow the parent's date. It never overrides it.
- `severity` is one of `blocking`, `major`, `minor`, `informational`. `severity_basis` is `proposed` until a reviewer sets it to `reviewed`.
- `review.state`: `draft`, `in_review`, `approved`, `retired`. **Only `approved` rules are served for assessment.** Draft rules may be served only to the review UI, flagged as draft.
- `review.verified_against` records the exact source text or version the reviewer checked, with date.
- `confidence` is `high`, `medium` or `low`. Anything below `high` produces a `needs_review` finding, not a pass or fail.
- `member_states` empty means EU-wide. National rules get their own rules with `member_states` set and their own citations.
- `exemptions` and `conditions` are structured entries with `type`, `articles`, `description` and `evaluable`. In v002 every entry has `evaluable: false`: the engine does not evaluate them. `get_label_requirements` passes them through unchanged in the served rule, so the checker can see which exemptions or open conditions could apply. Making an entry evaluable, for example `{"type": "pack_area_below_cm2", "value": 10, "evaluable": true}`, needs an engine change and tests. Free text goes in `requirement`.
- `default_result` is optional. v002 sets it to `needs_review` on `EU_FIC_NET_QUANTITY`, `EU_FIC_DATE_MARKING`, `EU_FIC_STORAGE` and `EU_FIC_ORIGIN`. It is passed through and not evaluated yet. **Intended meaning, to confirm with the engine owner:** it applies only when the element is absent or cannot be decided, where an unread exemption could apply. When the element is present the rule still passes, so a present net quantity must not become `needs_review`.

## Applicability filtering

The server returns only rules that satisfy all of:

1. Parent record `status` is `in_force` **and** its `effective_or_deadline_date` is on or before the assessment date. A null date, or `date_not_confirmed: true`, sends the record to `forthcoming`. Records that are `upcoming`, `proposed`, `under_consultation` or `uncertain` are also returned separately as `forthcoming` and used only for `informational` findings.
2. `market` matches, and `member_states` is empty or intersects the request.
3. `product_types` includes the requested type, or the request type is `unknown` (then return all and flag the finding `needs_review`).
4. `review.state` is `approved`.

Superseded or repealed parents are never returned for assessment.

## MCP tools

Mirror the tool names of the existing TwinLabel MCP so clients can move across later. The new server is the only one assessments use. Do not add these tools to the existing TwinLabel MCP.

| Tool | Purpose |
|---|---|
| `baseline_status` | Baseline and rule-layer versions, sync time, counts, latest run, known gaps |
| `search_requirements` | Free-text and filter search over baseline records (existing behaviour) |
| `get_record` | Full parent record with history (existing behaviour) |
| `get_label_requirements` | **New.** Returns applicable approved rules for a request, plus forthcoming records and the coverage block |
| `get_rule` | **New.** One rule with its review metadata and parent record |

### `get_label_requirements` request

```json
{
  "market": "EU",
  "member_states": ["SE"],
  "product_category": "prepacked_food",
  "product_type": "unknown",
  "packaging_type": "unknown",
  "assessment_date": "2026-12-01",
  "pin": {
    "baseline_version": null,
    "rule_layer_version": null
  },
  "label_elements": []
}
```

If `pin` values are null, the server resolves the current versions and returns them. The caller stores them and passes them on re-runs.

`label_elements` is a list of summaries (`element_id`, `element_type`, `language`), used only to narrow `applies_to`. No artwork or full text is sent.

### Response

```json
{
  "baseline_version": "2026-11-25",
  "rule_layer_version": "v001",
  "retrieved_at": "2026-12-01T00:05:00Z",
  "rules": [ { "...": "rule objects as above, approved only" } ],
  "forthcoming": [
    {
      "record_id": "EU-cross_category-ppwr-harmonised-material-label",
      "status": "upcoming",
      "effective_or_deadline_date": null,
      "date_not_confirmed": true,
      "confidence": "high",
      "source_url": "https://eur-lex.europa.eu/..."
    }
  ],
  "coverage": {
    "covered_rule_groups": ["mandatory_particulars", "allergens"],
    "not_covered": ["nutrition_declaration", "nutrition_and_health_claims", "member_state_rules:SE"],
    "unverified_sources": ["..."],
    "baseline_gaps": ["..."]
  }
}
```

`coverage` is copied into every evidence pack. If a rule group has no approved rules, it appears in `not_covered`. The tool never implies coverage it does not have.

## Mapping to the finding contract

| Finding field | Source |
|---|---|
| `rule_id` | rule `rule_id` |
| `severity` | rule `severity` (reviewed values only for blocking findings; `proposed` shown as such) |
| `required_action` | rule `required_action` |
| `citation.*`, `effective_date` | rule `citation`, `effective_date` |
| `rule_source_version` | `baseline_version` + `rule_layer_version` |
| `confidence` | min of rule `confidence`, extraction and semantic confidence |
| `status` | engine result, then forced to `needs_review` when confidence is below `high` or the evaluator is missing |

## Authoring and review workflow

1. Draft rule via pull request. Start from the parent record's `source_url` and article list.
2. Engineer fills structure and parameters. A registered regulatory reviewer, different from the author, verifies the text against the official source and sets `severity`, `severity_basis: reviewed`, `review.state: approved`, `verified_against`. This step is blocked until a reviewer is named (see "Reviewer gate").
3. CI validates schema, that `parent_record_id` exists, that `check.evaluator` is registered, that every approved rule has a registered reviewer who is not the author, and a verification date.
4. CI publishes a new `rule_layer_version` to the `rule-layer` container. Versions are immutable and retained 10 years so earlier assessments can be reproduced.
5. When the Watch changes a parent record, rules pointing to it are flagged `in_review` until a reviewer re-confirms them.

## Seed rules (v002, all draft)

`EU/food_nonalcoholic_beverages/v002.json` supersedes v001 and is not deployed. It applies the corrections in `fic-seed-verification.md`. Every rule is `draft` with `severity_basis: proposed`, and `verified_against` is set to the OJ L 304 (22.11.2011) as-published text read on 2026-12-01 by the developer. That is a sourcing check, not legal review, and the consolidated text and amendments are not checked. A reviewer must verify each rule against the consolidated text before approval. Lot number is not in the baseline FIC record's article list and probably needs a separate parent record and source.

| `rule_id` | Requirement area | Article | Evaluator | Severity (proposed) | Open items in the data |
|---|---|---|---|---|---|
| `EU_FIC_LEGIBILITY` | Minimum x-height, small-pack variant | Art. 13(2)-(3) | `min_x_height` | major | Annex IV x-height measurement must be defined in the evaluator |
| `EU_FIC_LANGUAGE` | Language easily understood | Art. 15 | `language_present` | major | Member-state language rules need their own rules |
| `EU_FIC_NAME` | Name of the food | Art. 17 | `element_present` | blocking | Annex VI particulars not read |
| `EU_FIC_INGREDIENTS` | List of ingredients | Art. 18(1) | `element_present` | blocking | Exemptions: Art. 19(1), 16(2), 16(4) |
| `EU_FIC_ALLERGEN_EMPHASIS` | Allergen emphasis | Art. 21 | `allergen_emphasis` | blocking | Needs consolidated Annex II list |
| `EU_FIC_NET_QUANTITY` | Net quantity | Art. 23(1) | `element_present` | blocking | Annex IX unread, `default_result: needs_review` |
| `EU_FIC_DATE_MARKING` | Durability date or use-by | Art. 24(1)-(2) | `element_present_conditional` | blocking | Annex X 1(d) read in part, `default_result: needs_review` |
| `EU_FIC_STORAGE` | Storage and use conditions | Art. 25(1)-(2) | `element_present_conditional` | major | Needs a product data source, `default_result: needs_review` |
| `EU_FIC_ORIGIN` | Country of origin where required | Art. 26(2)-(3) | `element_present_conditional` | major | Implementing acts not verified, `default_result: needs_review` |
| `EU_FIC_OPERATOR` | Responsible operator name and address | Art. 9(1)(h), 8(1) | `element_present` | blocking | Exemption: Art. 16(2) small packs |
| `EU_FIC_NUTRITION_PRESENT` | Nutrition declaration present | Art. 9(1)(l), 29-35 | `nutrition_table_present` | blocking | Exemptions: Art. 29(1), 16(4), 16(2), 16(3) with Annex V (partly read) |
| `EU_FIC_NUTRITION_FORMAT` | Required nutrients, units, per-100 basis | Art. 30(1), 32(1)-(2), 34(1)-(2) | `nutrition_table_format` | major | Same exemptions plus Art. 30(4)-(5) |
| `EU_FIC_SAME_FIELD_OF_VISION` (new) | Name and net quantity in the same field of vision | Art. 13(5)-(6) | `same_field_of_vision` (stub) | major | Geometry not defined: the stub always returns `needs_review` with reason "field-of-vision geometry not defined" |

`supplement` is not in any rule's `product_types`, because supplements are `not_covered` and are excluded from the nutrition section by Art. 29(1).

Group rules not in the baseline yet and needing their own parent records before authoring: nutrition and health claims, lot number, alcohol strength, packaging identification and environmental-claims rules (PPWR and green-claims records exist in the baseline's cross-category cell), and every member-state rule.

## Open decisions

- Named regulatory reviewer and deputy (TBD). Blocks every production approval. Does not block development, see "Dev self-review mode".
- App-to-app authentication for the rules service (app role with client credentials, instead of the user-delegated `access_as_user` scope). Needed before issue 7.
- Review SLA when the Watch flags a changed parent record.
- Whether pinned baseline versions need an immutable snapshot, depending on the Watch's own retention.
- Where rule files are authored (repository) before CI publishes them to the `rule-layer` container.
- Counsel confirmation of the 10-year retention period.
- Engine support for evaluable exemptions and `default_result`, so the data in v002 has an effect. Until then, only the passed-through fields tell the checker about open conditions.
- Definition of "field of vision" for `EU_FIC_SAME_FIELD_OF_VISION`.
- Consolidated-text check of Articles 9, 21 and 26, and Annexes II, V, IX, X, XI, XIII, plus the implementing acts for Art. 26.

## Tests

- Schema validation for every rule file and every MCP response.
- Applicability filtering: `upcoming` and `proposed` parents never appear in `rules`; `draft` rules never appear in `rules`.
- Missing evaluator produces `needs_review`, not a skip.
- MCP unavailable, Blob unavailable, or pinned version missing produces `assessment_unavailable`.
- Coverage block lists every group without approved rules.
- Re-running with pinned versions reproduces identical findings.
- With no registered reviewer, no rule is served, the engine returns presence checks plus `needs_review`, and `coverage.not_covered` lists every other group.
- A rule approved by its own author fails CI, unless the approval is `review_class: dev_unreviewed` under `dev/`.
- `ENVIRONMENT=prod` drops `dev_unreviewed` rules even with `include_drafts`.
- A user-delegated token without `Rules.Read` is rejected with 403. A client-credentials token with `Rules.Read` is accepted.
- `ENVIRONMENT=prod` never serves a `dev_unreviewed` rule, and the setting cannot be changed from a request.
- `ENVIRONMENT=dev` marks every response with `environment` and `unreviewed_rules_served`, and every finding from a `dev_unreviewed` rule carries the banner text.
- A `dev_unreviewed` rule file cannot be published to a path the prod server reads.
- Parameters not found in the source are absent from `params` or marked `test_only: true`. The 80 cm² value is sourced to Art. 13(3) and carries no `test_only` flag.
- `exemptions`, `conditions` and `default_result` pass through to the served rule unchanged and are not evaluated. A rule without `default_result` does not gain one.
- A rule using the stub `same_field_of_vision` validates, is served once approved, and returns `needs_review`. It does not raise `evaluator_unregistered`.
- The parent date check uses `effective_or_deadline_date`. Null or `date_not_confirmed: true` goes to `forthcoming`.
- Product types outside the category mapping (alcohol, supplements) appear in `coverage.not_covered`.
- The MCP server's identity cannot write to either container.

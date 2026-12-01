# TwinLabel regulatory baseline — memory store layout

This store is the agent's persistent regulatory baseline. **All writes are additive.** Never delete or overwrite a file that already exists here; write a new version instead.

## Layout

```
/README.md                                   this file (do not modify)
/schema/record.schema.json                   one regulatory record (do not modify)
/schema/alert-event.schema.json              one outbox JSON event (do not modify)
/schema/monitoring-source.schema.json        one monitoring-plan entry (do not modify)
/baseline/<MARKET>/<category>/v<NNN>.json    versioned records for one market × category
/monitoring-plan/v<NNN>.json                 versioned monitoring plan
/changelog/<YYYY-MM-DD>-<NNN>-<MARKET>-<category>.json   one file per change, append-only
/runs/<YYYY-MM-DD>-<kind>.md                 short run report (kind = baseline | watch)
```

- `<MARKET>`: EU, EEA, SE, DE, FR, IT, ES, NL, UK, US, CA (other markets: ISO 3166 alpha-2).
- `<category>`: food_nonalcoholic_beverages, alcoholic_beverages_spirits, cosmetics_personal_care, clothing_textiles, electronics, healthcare_adjacent, toys, cross_category (horizontal rules such as PPWR or GPSR that apply across categories).
- A `v<NNN>.json` file is `{"version": N, "written_at": "YYYY-MM-DD", "supersedes": "v<N-1>" | null, "change_summary": "...", "records": [ <record>, ... ]}`. The current state of a market × category is its highest version number.
- A changelog file is `{"detected_at", "market", "product_category", "record_id", "change_type", "material": true|false, "before", "after", "source_url", "confidence"}`. `change_type` is one of: new_requirement, amendment, clarification, deadline_change, enforcement_change, removed_or_replaced, digital_eligibility_change, scope_change, new_evidence.

## Rules

1. Only write a new version of a market × category when there is a verified change or new evidence. Unchanged cells are left alone.
2. Every record validates against `/schema/record.schema.json`.
3. Uncertain dates: `null` + `date_not_confirmed: true` + a reason in `null_reasons`. Never estimate.
4. If a source cannot be fetched: keep its URL, set `source_status: "source_unavailable"`, and keep confidence at medium or lower.
5. The baseline is never complete. Gaps belong in the run report.

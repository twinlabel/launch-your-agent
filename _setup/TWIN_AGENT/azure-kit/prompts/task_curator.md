Curate the TwinLabel regulatory source list as of run date {RUN_DATE}.

Objective: build a list of trustworthy official sources for every in-scope market × category cell. Where a source fails, or a cell has fewer than two trusted sources, identify, test and add sources.

Scope: markets EU, EEA, SE, DE, FR, IT, ES, NL, UK, US, CA; categories food_nonalcoholic_beverages, alcoholic_beverages_spirits, cosmetics_personal_care, clothing_textiles, electronics, healthcare_adjacent, and cross_category. Toys are out of scope.

Steps, in order:
1. Read the current memory store: `monitoring-plan/` (highest version), `baseline_index`, and the latest weekly run report (`list_outputs` with prefix `outputs/weekly/`, then `read_output`).
2. Compute coverage: for every in-scope cell, mark each cell that has fewer than two sources, or no Tier 1 or Tier 2 source.
3. Re-test every existing source that the latest weekly report lists as unavailable. Replace any that fail, using the replacement rules.
4. Search (`web_search`) for and test (`fetch_url`) official sources for every under-covered cell. Test each candidate before adding it.
5. Assign `trust_tier`, `trust_rank`, `last_tested_date`, `test_result` and `quality_note` to every entry in the new active set, and sort ranks within each cell.
6. Write `monitoring-plan/vNNN.json` with `memory_write` (the full active set, next free version), `curator/{RUN_DATE}/tests.json` and `curator/{RUN_DATE}/report.md` with `write_output`.
7. Validate the monitoring plan with `validate_json` (location memory) against `schema/monitoring-source.schema.json` before finishing.

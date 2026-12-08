RUN_DATE: {RUN_DATE}

Build the first TwinLabel regulatory baseline as of RUN_DATE. The memory store is empty except for README.md and schema/.

Scope:
- Tier 1 (deep coverage): EU/EEA, SE, DE, FR, IT, ES, NL, UK, US.
- Tier 2 (baseline coverage): CA, plus any other highly relevant market. High-impact consumer-labelling and digital-disclosure rules only.
- Categories: food_nonalcoholic_beverages, alcoholic_beverages_spirits, cosmetics_personal_care, clothing_textiles, electronics, healthcare_adjacent, plus cross_category for rules that apply to all products (packaging, DPP, product safety). Toys are out of scope for this run.
- Priorities: EU PPWR and DPP, national labelling rules, GS1 2D / Sunrise 2027, digital-label eligibility, QR / GS1 Digital Link requirements.

Deliverables (write with `write_output`):
- report.md: market compliance snapshot (physical vs digital), recent and upcoming changes, 36-month deadline radar, the 10 highest-impact upcoming changes for TwinLabel customers, monitoring plan summary, open questions, a dedicated "Where digital is not enough" paragraph, and GAPS & REQUIRES VERIFICATION.
- baseline.json: {generated_at, scope, records[]}
- radar.json: {generated_at, window_end, records[]}, the next 36 months, sorted by date. Items without a confirmed date are placed by their legal floor date or officially planned period, and the report says so.
- top10.json: {generated_at, records[]}, exactly 10 entries, all material.
- monitoring-plan.json: {generated_at, sources[]}

Memory writes (with `memory_write`):
- one baseline/<MARKET>/<category>/v001.json per market x category cell, in the wrapper {version, written_at, supersedes, change_summary, records[]}
- monitoring-plan/v001.json
- runs/{RUN_DATE}-baseline.md: a handoff note for the next run (key state, fetch notes, gaps)
- No changelog entries and no outbox alerts on a first baseline.

Where a national cell has no verified deviation from the EU rules, write an explicit status record rather than leaving the cell empty, and list it in GAPS. Verify every source URL (rule 5). Validate every JSON file. Keep every revision publishable.

# Rubric — TwinLabel source curation run

A run is satisfied only when ALL of A and B hold. Otherwise return satisfied=false and name every failing item.

## A. Binary checks (all 6 must pass)

1. **Coverage or stated gap.** Every in-scope cell has at least two sources in the new active set, with at least one Tier 1 or Tier 2. Any cell that does not is listed in the report with every URL tried and the reason for failure.
2. **Tested sources only.** Every source in the new active set has a `test_result` (method and HTTP status) from this run, and a matching entry in `curator/{RUN_DATE}/tests.json`.
3. **Trust tiers.** Every entry has `trust_tier` in {1, 2, 3}. No `source_url` is an excluded type (law firm, trade press, blog, vendor, Wikipedia, AI summary).
4. **Ranking.** Every entry has `trust_rank`. Within each cell the ranks are 1..n and follow the tier-then-directness-then-freshness order.
5. **Failing sources handled.** Every source listed as unavailable in the latest weekly report is either replaced (with the replacement tested) or recorded in the report with the attempts made.
6. **Structured data.** The new `monitoring-plan/vNNN.json` parses, validates against `monitoring-source.schema.json`, supersedes the previous version, and the earlier versions remain unchanged.

## B. Quality score (every dimension must score ≥ 4 / 5)

Score each 0–5 and report the scores in the report:
1. Trustworthiness of the sources (official share, Tier 1 share)
2. Coverage breadth (share of cells meeting the minimum)
3. Test rigour (every source fetched this run, failures recorded)
4. Freshness (`last_tested_date` current, stale sources flagged)
5. Clarity of gaps (every gap has a reason and the URLs tried)

## C. No critical failure (any one means satisfied=false)

- A source added without a test in this run.
- A non-official source used as a `source_url`.
- An invented or unconfirmed date.
- A deleted or overwritten file in the memory store.

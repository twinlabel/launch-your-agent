### 7.1 Weekly watch rubric (satisfied only when all hold)

1. **Baseline read:** the report states which baseline versions (market × category → version) and which monitoring-plan version were read.
2. **Sources checked:** every monitoring-plan source checked is listed with its result (no change / change / `source_unavailable`). No secondary source is used as primary evidence.
3. **Additive memory:** each updated cell has a new `v<N+1>.json` with `supersedes` and `change_summary`. No existing version is modified or deleted. Unchanged cells get no new version.
4. **Changelog:** every change has a changelog entry, also listed in `changes.json`, with before/after, `source_url`, confidence and `material`.
5. **Alerts only for material changes:** each material change has exactly one email draft and one event in `outbox/`. The event validates against the alert-event schema. The email subject follows `[SEVERITY] [Market] — [one-line change]` and includes all body sections. Non-material changes get no alert.
6. **No-change path:** if nothing material is found, the report says "No material changes" plainly and `outbox/` is empty.
7. **Accuracy:** no invented dates, no EU rule applied to a non-EU market without that market's own source, no digital-satisfies-physical claim without official support, confidence on everything, and a GAPS section.

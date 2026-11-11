RUN_DATE: {RUN_DATE}

Fill specific gaps in the existing baseline without rebuilding it. First call `baseline_index`, read the latest run report in runs/, and read the cells you will change.

Gaps (replace this list with the gaps from the latest run report's GAPS section):
1. National cells that hold only a "no national deviation verified" status record. For each, find concrete national obligations: language, national implementation or deviation of EU rules, national EPR / marking / sorting-label rules, and digital-label permissions or prohibitions. Read the national legislation itself.
2. Any source previously marked source_unavailable: try official alternatives (for example Gazzetta Ufficiale or Normattiva for Italy).
3. US state law with labelling impact (California SB 343, Proposition 65 including online and digital warnings, state packaging EPR laws), with authority_type "state".
4. US MoCRA labelling: required label elements, electronic contact information, and the status of the FDA fragrance-allergen rule (null and date_not_confirmed if not final).

Memory writes:
- A new version v<N+1> for every touched cell, with "supersedes" and "change_summary".
- A changelog entry for every touched cell: change_type "new_evidence" and material false (true only for a genuinely new or changed obligation). File name: changelog/{RUN_DATE}-<NNN>-<MARKET>-<category>.json
- runs/{RUN_DATE}-topup.md
- A new monitoring-plan version if sources were added.

Outputs (with `write_output`): topup-records.json, baseline.json (the full merged baseline: the highest version of every cell, each record with _cell and _cell_version added), topup-report.md (what was added per gap, proposed radar or top-10 changes with justification, unavailable sources, GAPS). No outbox alerts. The report must state that the baseline is not complete.

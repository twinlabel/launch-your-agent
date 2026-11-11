# Run report — 2026-10-14 — topup (revision round)

Addendum to runs/2026-10-14-topup.md (kept unmodified).

- Grader finding: DE/healthcare_adjacent v003 cited MPDG § 8 but its source_url was the EC DG SANTE language table (EU compilation, not national primary source).
- Fix: baseline/DE/healthcare_adjacent/v004.json — source_url now the Bundesgesetzblatt Teil I 2020 Nr. 23 (MPEUAnpG, Art. 1 = MPDG) PDF hosted by BMG:
  https://www.bundesgesundheitsministerium.de/fileadmin/Dateien/3_Downloads/Gesetze_und_Verordnungen/GuV/M/Anpassung_des_Medizinprodukterechts.pdf
  (curl HTTP 200; § 8 read verbatim; publication 2020-05-22; source_type official_journal; confidence high). Changelog 2026-10-14-019 (new_evidence, material false). monitoring-plan/v005 (+1 source, 72 total).
- Fetch tip: when gesetze-im-internet.de is down (503 all day 2026-10-14), BMG hosts official BGBl PDFs of its laws under /fileadmin/Dateien/3_Downloads/Gesetze_und_Verordnungen/GuV/<letter>/ — same likely for BMEL (KosmetikV, NemV) — try for DE cosmetics/textiles statute upgrades next run.
- Outputs regenerated: topup-records.json (27), baseline.json (68 cells / 115 records), topup-report.md (revision section).

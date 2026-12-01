# Symbol library

How we build and maintain the versioned symbol registry used by `services/symbols`. Schema: `docs/data-contracts.md` (Symbol registry record). Matching rules: `.github/instructions/symbols.instructions.md`.

## Principles

1. **No verified asset, no reproduction.** If a symbol is not in the registry with a verified asset and licence status, the tool may only flag it for review or insert a marked placeholder. It never redraws or generates a symbol.
2. **Provenance on every entry.** Each asset records its owner, official source URL, retrieval date, source version, licence terms and a SHA-256 hash.
3. **Recognition is not reproduction.** Permission to store an asset so the tool can recognise it is separate from permission to place it on a label draft. Record both.
4. **Authorization is separate from the asset.** Many marks require a licensee number or certificate. Verification status lives in `license_verification`, not in the asset record.
5. **No scraping.** Never source assets from image search or third-party aggregators. Official owner sources only.
6. **Keep it small first.** Start with symbols that actually appear on EU food labels. Grow from golden-test failures and customer demand.

## Source categories

Check each owner's current official source and terms before adding an entry. This list is a starting point, not a legal determination of what applies to a product.

| Category | Examples | Typical source | Typical condition |
|---|---|---|---|
| Legally defined EU marks | EU organic logo, PDO / PGI / TSG logos, CE mark, estimated-quantity sign (℮) | Regulation text and official EU sites | Usage rules set by the regulation |
| Certification schemes | FSC, MSC, Fairtrade, Rainforest Alliance, Vegan Society, V-Label | Owner brand portal or press kit | Licence and licensee number required |
| Packaging and recycling marks | Green Dot, resin identification codes, national sorting marks (for example France's Triman) | Producer-responsibility organisation or national authority | Varies by country; EU packaging rules are changing, so re-check |
| Nutrition and front-of-pack schemes | Nutri-Score | Scheme owner | Registration or licence process |
| Other trademarks and logos | Brand and retailer marks | Customer-supplied | Customer confirms rights |

## Seed list (first pass)

Fill in as assets are sourced. Do not mark an entry `verified` until the owner source and licence terms are recorded.

> **Research pass 1, 2026-11-30.** Official owner, EUR-Lex and EU sources only. No assets downloaded, no owner contacted, nothing verified. Status moves only from `todo` to `researched`. "Recognition permitted" and "Reproduction permitted" record what the official sources *say*: `stated: …` means the source says so; `not stated — ask owner` means it is silent. Full detail and all citation URLs are in `seed-registry.json`. Footnotes [n] are below the table.

| Symbol | Category | Owner | Official source URL | Recognition permitted | Reproduction permitted | Licence verification method | Status | Notes/citations |
|---|---|---|---|---|---|---|---|---|
| EU organic logo | legal mark | European Union (Commission, DG AGRI) | https://agriculture.ec.europa.eu/farming/organic-farming/organic-logo_en | not stated — ask owner | stated: certified operators only (95% organic rule); EC reuse licence excludes logos | Control body code AB-CDE-999 + operator certificate in TRACES NT (public search, no documented API) | researched | Reg. (EU) 2018/848 Arts 30, 32, 33 + Annex V. Pantone 376, minimum 9×13.5 mm (6 mm small packs). Code and place of farming in same visual field [1][2][3] |
| PDO / PGI / TSG logos | legal mark | European Union (Commission, DG AGRI; EUIPO role under 2024/1143) | https://agriculture.ec.europa.eu/farming/geographical-indications-and-quality-schemes/geographical-indications-and-quality-schemes-explained_en | not stated — ask owner | stated: compliant products only, after registration is published; info and education use allowed if not misleading | Registry lookup of name: **eAmbrosia public JSON API** (machine-readable). Operator entitlement: manual, no public list | researched | Reg. (EU) 2024/1143 Art. 37 (GI) and Art. 70 (TSG). Impl. Reg. (EU) 2025/26 Annex XVII: 15 mm minimum (10 mm small), all EU languages [4][5][6] |
| CE mark | legal mark | European Union (Commission, DG GROW) | https://single-market-economy.ec.europa.eu/single-market/ce-marking_en | not stated — ask owner (low risk) | stated: official artwork published for manufacturers. Only for products under CE legislation; **forbidden on others, so not for food labels** | n/a (manufacturer self-declaration) | researched | Reg. (EC) 765/2008 Art. 30 + Annex II, 5 mm minimum. Treat CE on a food label as a misuse flag [7] |
| Estimated-quantity sign (℮) | legal mark | No owner (EU metrology law; packer's self-guarantee) | https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?from=EN&uri=CELEX%3A31976L0211 | n/a (no owner) | stated: any packer or importer meeting Dir. 76/211/EEC; no licence | n/a | researched | Dir. 76/211/EEC Annex I 3.3: at least 3 mm, same field of vision as nominal quantity, prescribed form (71/316/EEC Annex II §3 → 2009/34/EC). Voluntary [8][9] |
| FSC | certification | Forest Stewardship Council (FSC International, Bonn) | https://fsc.org/en/businesses/fsc-certifications-and-licences/promotional | not stated — ask owner | stated: licence holders only (certificate holders on-product; promotional licence holders for promotion) | Registry lookup: FSC Search / Public Dashboard. **FSC Certification Status API** (JSON, key restricted to FSC stakeholders) | researched | FSC-STD-50-001 V3-0. Licence code FSC C###### required on pack. Artwork via Trademark Portal [10][11][12] |
| MSC | certification | Marine Stewardship Council (licensing by MSCI) | https://www.msc.org/for-business/use-the-blue-msc-label/guidelines | not stated — ask owner | stated: licence holders only, supplied files, prior approval; "do not … create the MSC label yourself" | Registry lookup: **MSC Data Validation API** (checks logo licence code or barcode; licence agreement, £200/yr). Track a Fishery / Find a Supplier | researched | CoC code MSC-C-xxxxx + MSC claim required. Pantone 286. Minimum 10×26.1 mm (horizontal). Claims being revised for new EU law [13][14] |
| Fairtrade | certification | Fairtrade International (sublicenses to NFOs; FLOCERT certifies) | https://www.fairtrade.net/en/for-business/how-to-get-involved/licensee-resources/mark-use-guidelines-.html | not stated — ask owner | stated: licensees only, prior written approval of every use | Registry lookup: FLOCERT Customer Search by FLO ID (public, incomplete, no API found) + approval evidence | researched | Mark, Mark with arrow, FSI Mark, Max Havelaar versions. On-pack claim compulsory. FLO ID compulsory in some markets [15][16] |
| Rainforest Alliance | certification | Rainforest Alliance | https://www.rainforest-alliance.org/business/marketing-sustainability/using-our-logo-and-seal/ | not stated — ask owner | stated: licensees only (LA 2020) with Claims Platform approval (2-year validity); agencies may apply on behalf of a licensee | Registry lookup: List of Certificate Holders (public Power BI, no API found) | researched | Labeling & Claims Policy v1.2 (binding 14 Oct 2026). 90% rule for single-ingredient products. Legacy frog / UTZ seals being phased out [17][18] |
| Green Dot | packaging | DSD (Der Grüne Punkt) owns it worldwide. PRO Europe s.r.l. is general licensor for Europe ex-DE; national PROs sign contracts | https://www.pro-e.org/the-green-dot-trademark | not stated — ask owner | stated: only under an effective trademark contract with the national scheme | PRO membership / trademark-contract evidence (no public registry) | researched | It is a financing symbol, not a recyclability claim. **PPWR 2025/40 Art. 12(9): EPR identification by QR / digital marking only by 12 Feb 2027** [19][20] |
| Resin identification codes | packaging | No trademark owner: EU Decision 97/129/EC; ASTM International (D7611/D7611M-21); ISO 1043-1 | https://eur-lex.europa.eu/eli/dec/1997/129/oj/eng | n/a | not stated by an owner; no licence regime found (ASTM figure is in a paid standard) | n/a | researched | 97/129/EC numbering: plastics 1–19, paper 20–39, metals 40–49, wood 50–59, textiles 60–69, glass 70–79, composites 80–99. RIC is not a recycling claim. PPWR harmonised label will supersede [21][22] |
| Triman / Info-tri | packaging | French State (Ministère de la Transition écologique) for Triman; Citeo / Adelphe (éco-organismes) for Info-tri files | https://www.citeo.com/telecharger-info-tri-et-fichiers-graphiques/ | not stated — ask owner | stated: Info-tri files for éco-organisme members only; Triman is required by law, no licence stated | PRO membership (Citeo/Adelphe) evidence; no public registry | researched | Code env. L.541-9-3, R.541-12-17 to -22. Triman and Info-tri placed together; small-pack derogations (<20 cm², <10 cm²). Minimum 10 mm / 6 mm compact [23][24] |
| Nutri-Score | nutrition | Santé publique France (collective trademarks) + national Regulators (BE, CH, DE, LU, NL); international Steering Committee | https://www.santepubliquefrance.fr/nutrition-et-activite-physique/nutri-score | not stated — ask owner | stated: registered operators only; **software and app editors have a right of use to assist operators after an exceptional-use request by email (CoU Art. 4.1)** | Registration with Regulator or SpF. SpF publishes a PDF list of committed companies (France). No API | researched | Conditions of Use v. 17 Mar 2025. Classifying Logos A–E vs Neutral Logo. Updated algorithm from 16 Mar 2025 [25][26] |
| Vegan Society trademark | certification | The Vegan Society (UK charity) | https://www.vegansociety.com/about-us/further-information/brand-guidelines | not stated — ask owner | stated: only for products registered with The Vegan Society | Registry lookup: Trademark search web tool (more than 70k products; no API found) | researched | One solid colour (any). Minimum 12 mm / 70 px. ® vs ™ depends on territory [27][28] |
| V-Label | certification | V-Label GmbH (Winterthur) and V Label Italia srl; issued by local licensors (for example ProVeg) | https://www.v-label.com/wp-content/uploads/2024/11/int-v-label-style-guide-v0401-en.pdf | not stated — ask owner | stated: licensees only, licensor-supplied files, layout approval | Licence certificate (customer upload) + manual check; only a selected public product list | researched | Separate Vegan and Vegetarian labels. Pantone 356C + yellow. Minimum 14 mm. Local-language versions from licensors [29][30] |

**Footnotes (all retrieved 2026-11-30)**
[1] https://agriculture.ec.europa.eu/farming/organic-farming/organic-logo_en · [2] https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32018R0848 (Annex V) · [3] https://webgate.ec.europa.eu/tracesnt/directory/publication/organic-operator/index · [4] https://eur-lex.europa.eu/eli/reg/2024/1143/oj/eng · [5] https://eur-lex.europa.eu/eli/reg_impl/2025/26/oj/eng · [6] https://webgate.ec.europa.eu/eambrosia-api/ · [7] https://single-market-economy.ec.europa.eu/single-market/ce-marking_en · [8] https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?from=EN&uri=CELEX%3A31976L0211 · [9] https://www.welmec.org/welmec/documents/guides/6.4/Guide_6.4_2015_Guide_for_packers_and_importers_of_e-marked_prepacked_products.pdf · [10] https://www.us.fsc.org/sites/default/files/2026-08/FSC-STD-50-001%20V3-0%20EN%20Use%20of%20the%20FSC%28R%29%20Trademarks%20by%20Certificate%20Holders%20%284%29.pdf · [11] https://api.fsc.org/api-service-endpoints · [12] https://connect.fsc.org/fsc-public-certificate-search · [13] https://www.msc.org/for-business/use-the-blue-msc-label/guidelines · [14] https://www.msc.org/for-business/msc-data-validation-api · [15] https://www.fairtrade.net/content/dam/fairtrade/fairtrade-international/fairtrade-marks/FM-Guidelines-current_FINAL.pdf · [16] https://www.flocert.net/fairtrade-customer-search/ · [17] https://knowledge.rainforest-alliance.org/docs/labeling-and-claims-policy-v1-2 · [18] https://knowledge.rainforest-alliance.org/docs/list-of-certificate-holders · [19] https://www.pro-e.org/the-green-dot-trademark · [20] https://eur-lex.europa.eu/eli/reg/2025/40/oj/eng (Art. 12) · [21] https://eur-lex.europa.eu/eli/dec/1997/129/oj/eng · [22] https://www.astm.org/d7611_d7611m-21.html · [23] https://www.ecologie.gouv.fr/sites/default/files/documents/FAQ%20Triman%20et%20frises.pdf · [24] https://www.citeo.com/telecharger-info-tri-et-fichiers-graphiques/ · [25] https://www.santepubliquefrance.fr/sites/default/files/rdd/document/march2025CoU_EN.pdf · [26] https://www.santepubliquefrance.fr/sites/default/files/rdd/document/Entreprises-et-marques-engagees-en-faveur-de-nutri-score-France-20260224_0.pdf · [27] https://www.vegansociety.com/sites/default/files/uploads/downloads/The_Vegan_Trademark_Usage_Guidelines.pdf · [28] https://www.vegansociety.com/resources/lifestyle/shopping/trademark-search · [29] https://www.v-label.com/de/news-de/geschichte-und-transparenz-des-v-labels/ · [30] https://www.v-label.com/general-information/licensed-products/

## Sourcing checklist (per symbol)

- [ ] Identify the owner and their official brand or press page.
- [ ] Read the usage guidelines. Copy the usage rules into `usage_rules`.
- [ ] Ask the owner in writing for permission to store the asset for automated recognition, and separately to reproduce it in label drafts (template below).
- [ ] Download the official asset, preserving every variant: colour, monochrome, language versions, orientation.
- [ ] Compute SHA-256 for each file and store it in `asset_hash`.
- [ ] Store the asset in a customer-independent Blob container, with the permission email or licence file stored alongside it.
- [ ] Generate the visual embedding and add the aliases used in text (for example "FSC", "Forest Stewardship Council").
- [ ] Set `effective_from`, `effective_to` and `source_version`.
- [ ] Set `license_verification.method` and `status`. Default is `unverified`.
- [ ] Second person reviews the entry before it is marked usable.

> Research pass 1 progress: step 1 (owner + official page) and step 2 (usage rules summarised in `seed-registry.json` → `usage_rules`) are done for all 14 entries. Step 3: drafts are in `permission-requests/`, **not sent**. Steps 4–10 not started.

## Authorization verification

How the tool decides whether a label is entitled to show a mark:

- **Registry lookup** where the owner publishes one (certificate or licensee databases).
- **Certificate upload** supplied by the customer, stored and hashed, with expiry date captured.
- **Manual** verification by a regulatory reviewer, recorded with reviewer ID and date.

Expired or unknown status must produce `needs_review` or `potentially_misused` per the decision table in `symbols.instructions.md`. Never assume validity.

## Maintenance

- Every entry has a review date. Default: re-check owner source and licence terms every 6 months, and sooner when an owner announces a redesign.
- Symbols that change keep old versions with `effective_to` set, so older labels can still be assessed against the version in force.
- When an owner revokes permission, set `effective_to`, stop using the asset for reproduction, and log the change in the audit trail.
- Track unmatched candidates from real assessments. Review them monthly and decide whether to add them.
- Registry changes are made through pull requests with a reviewer, never directly in the database.

## Permission request template

> Subject: Request for permission to use [symbol name] in a label-compliance tool
>
> Hello,
>
> We are building a software tool that helps food businesses check prepacked-food labels against EU requirements. We would like to include the official [symbol name] in a reference library so the tool can:
>
> 1. **Recognise** the symbol when it appears on an uploaded label, and
> 2. **Reproduce** it unchanged in draft label artwork, only for customers who hold a valid licence, with a placeholder otherwise.
>
> Could you confirm whether you permit each use, what conditions apply, and where we can verify a customer's licence or certificate status? We would also appreciate the current official artwork and usage guidelines.
>
> Thank you,
> [Name, company, contact details]

## Open questions

- Which owners have a machine-readable registry for licence checks?
- Who inside the company approves permission terms and signs off on new entries?
- Which national packaging marks are in scope for the member states we support first?
- How long do we retain permission emails and licence files?

### Research findings on the open questions (pass 1, 2026-11-30)

**Which owners have a machine-readable registry for licence checks?**

| Owner | Registry | Machine-readable? |
|---|---|---|
| EU (GIs) | eAmbrosia, https://webgate.ec.europa.eu/eambrosia-api/api/geographical-indications | **Yes.** Public JSON API, no key, date-range filters. It checks that a *name* is registered, not that an operator is entitled. |
| MSC | Data Validation API, https://www.msc.org/for-business/msc-data-validation-api | **Yes, licensed.** Checks fishery, CoC company or product by barcode or logo licence code. Needs a licence agreement; £200/yr for non-ELA holders, unlimited calls. |
| FSC | Certification Status API, https://api.fsc.org/api-service-endpoints | **Yes, gated.** JSON by licence code FSC-C######. Subscription key only for FSC stakeholders (certificate holders, certification bodies, members, promotional licence holders and so on). |
| EU (organic) | TRACES NT organic operator certificates, https://webgate.ec.europa.eu/tracesnt/directory/publication/organic-operator/index | **Partial.** Public structured search with PDF / signed-PDF export. No documented public API (do not call its internal endpoints; ask DG AGRI). |
| Fairtrade | FLOCERT Customer Search, https://www.flocert.net/fairtrade-customer-search/ | No API found. Public but incomplete; the full list is on the Intact Platform (customers only). |
| Rainforest Alliance | List of Certificate Holders (Power BI) | No API found. |
| Vegan Society | Trademark search | No API found (web search only). |
| V-Label | Selected licensed-products list | No. Licence certificate upload + manual check. |
| Nutri-Score | SpF PDF list of committed companies (France) | No (PDF). The score can be recomputed from the published algorithm. |
| Green Dot, Triman / Info-tri | none public | No. Rely on customer evidence of PRO / éco-organisme membership. |
| CE, ℮, resin codes | n/a | No registries (self-declaration or no owner). |

**Which national packaging marks are in scope first?** Finding: France's Triman + Info-tri is the only *mandatory* national sorting mark among the seeds (Code env. L.541-9-3). Other national marks (for example Italy's environmental labelling, Spain's sorting info, the Nordic deposit marks) were not researched in this pass. PPWR (Reg. (EU) 2025/40) Art. 12 brings a harmonised EU material-composition label from 12 Aug 2028 or 24 months after the implementing act, whichever is later. The implementing act was due 12 Aug 2026 and was still described as in preparation on the Commission's PPWR page on 2026-11-30. Art. 12(9) moves EPR identification (the Green Dot) to QR / digital marking by 12 Feb 2027. Recommendation: model these marks with `effective_to` from the start.

**Who approves permission terms / retention of permission emails?** Internal decisions, not answerable from public sources. Note that several owners attach validity periods: Rainforest Alliance approvals last 2 years; FSC, MSC, Fairtrade and V-Label approvals are per artwork and tied to a live licence. Keep each permission file at least as long as any label draft that relied on it can still be assessed.

**Cross-cutting findings**
- None of the 14 official sources addresses *recognition* (storing artwork for automated detection). Every owner with an owner needs the recognition question asked explicitly.
- The Commission's reuse policy (CC BY 4.0) **excludes logos and trade marks** (https://commission.europa.eu/legal-notice_en), so even EU marks are not free-to-reuse assets.
- MSC says it is revising claims "to ensure alignment with requirements of a new European Union (EU) law". This is likely the Empowering Consumers Directive (EU) 2024/825 on sustainability labels (not researched in this pass; verify). Claim text is part of what TwinLabel checks, so track this.
- Schema note: the real `Symbol registry record` schema (`docs/data-contracts.md`) was not found in any repo the GitHub connector can reach. `seed-registry.json` is a draft shape.

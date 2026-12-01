# FIC seed rule verification record (2026-12-01)

Checks the 12 draft seed rules in `regulations-mcp.md` against Regulation (EU) No 1169/2011.

**Source read:** Official Journal L 304, 22.11.2011, pp. 18 ff. (HTML saved from EUR-Lex by the project owner, file `L_2011304EN.01001801.xml.html`). This is the **as-published** text. It is **not** the consolidated version, so later amendments are not reflected.

**Method:** text extracted to plain text and read article by article. Quotes below are from that text. This is a sourcing check by a non-lawyer, not legal review. It supports `review_class: dev_unreviewed` only.

**Not checked (do before any production approval):**
- Amendments since 2011 to Articles 9, 21, 26 and Annexes II, V, IX, X, XI, XIII. Check the consolidated text and the amending acts.
- Implementing acts for Article 26(8), including Implementing Regulation (EU) 2018/775 (primary ingredient origin) and the meat-origin act under Article 26(2)(b). Confirm numbers and scope on EUR-Lex.
- Annex IX (net quantity exemptions), Annex X exemptions in full, Annex VII (ingredient technical rules), Annex II (allergen list). Only partly read or not read.
- National measures (Art. 38, 39, 44) and member-state language rules under Art. 15(2).

## Summary

| Rule | Result | Notes |
|---|---|---|
| `EU_FIC_LEGIBILITY` | Verified | Art. 13(2)-(3); 80 cm² threshold confirmed. |
| `EU_FIC_LANGUAGE` | Verified | Art. 15(1)-(3). |
| `EU_FIC_NAME` | Verified | Art. 17(1), including fallback names. |
| `EU_FIC_INGREDIENTS` | Verified, add exemptions | Art. 18(1); exemptions in Art. 19(1), Art. 16(2), 16(4). |
| `EU_FIC_ALLERGEN_EMPHASIS` | Verified, add conditions | Art. 21(1)(a)-(b) and the "contains" rule. |
| `EU_FIC_NET_QUANTITY` | Verified, Annex IX unread | Art. 23(1); exemptions in Annex IX not read. |
| `EU_FIC_DATE_MARKING` | Verified in part | Art. 24(1)-(2); Annex X read in part. |
| `EU_FIC_STORAGE` | Verified | Art. 25(1)-(2). |
| `EU_FIC_ORIGIN` | Verified, implementation depends on acts | Art. 26(2)-(3); not checkable from the Regulation alone. |
| `EU_FIC_OPERATOR` | **Citation fix** | Art. 9(1)(h) with Art. 8(1), not "Art. 8-9". |
| `EU_FIC_NUTRITION_PRESENT` | **Fix applicability** | Remove `supplement`; add Art. 29, 16(2), 16(4), Annex V exemptions. |
| `EU_FIC_NUTRITION_FORMAT` | Verified | Art. 30(1), 32(1)-(2), 34(1)-(2). |
| *(new)* `EU_FIC_SAME_FIELD_OF_VISION` | Proposed | Art. 13(5). |

## Per-rule record

### EU_FIC_LEGIBILITY — Art. 13(2)-(3), Annex IV
- 13(2): mandatory particulars listed in Art. 9(1) must be printed "in characters using a font size where the x-height, as defined in Annex IV, is equal to or greater than 1,2 mm."
- 13(3): "In case of packaging or containers the largest surface of which has an area of less than 80 cm2, the x-height ... shall be equal to or greater than 0,9 mm."
- Params are supported: `min_x_height_mm: 1.2`, `min_x_height_small_pack_mm: 0.9`, `small_pack_area_cm2: 80`. Remove `test_only` from the 80 cm² value.
- Applies "without prejudice to specific Union provisions applicable to particular foods."
- Annex IV defines x-height by a diagram (ascender, cap, mean, baseline, descender line). The evaluator must define how it measures x-height from the render.

### EU_FIC_LANGUAGE — Art. 15
- 15(1): mandatory food information "shall appear in a language easily understood by the consumers of the Member States where a food is marketed."
- 15(2): Member States may require "one or more languages from among the official languages of the Union" within their own territory.
- 15(3): several languages are allowed.
- 15(1) is "without prejudice to Article 9(3)" (pictograms or symbols). Member-state-specific rules need their own rules with `member_states` set. Without them, the finding is `needs_review`.

### EU_FIC_NAME — Art. 17(1), Annex VI
- 17(1): "The name of the food shall be its legal name. In the absence of such a name, ... its customary name, or, if there is no customary name or the customary name is not used, a descriptive name."
- 17(4): the name "shall not be replaced with a name protected as intellectual property, brand name or fancy name."
- Annex VI contains product-specific particulars that must accompany the name. Not read.

### EU_FIC_INGREDIENTS — Art. 18(1), Art. 19(1), Art. 16
- 18(1): "headed or preceded by a suitable heading which consists of or includes the word 'ingredients'," listing all ingredients "in descending order of weight."
- 18(3): engineered nanomaterials must be followed by "nano" in brackets.
- Add `exemptions`:
  - Art. 19(1)(a)-(e): fresh fruit and vegetables not peeled or cut, carbonated water, single-product fermentation vinegars, cheese/butter/fermented milk/cream with only listed additions, single-ingredient foods whose name identifies the ingredient.
  - Art. 16(2): packaging whose largest surface is under 10 cm². The list can be provided by other means.
  - Art. 16(4): beverages above 1.2 % alcohol by volume.

### EU_FIC_ALLERGEN_EMPHASIS — Art. 21(1), Art. 9(1)(c), Annex II
- 21(1)(a): indicated in the list of ingredients "with a clear reference to the name of the substance or product as listed in Annex II."
- 21(1)(b): "emphasised through a typeset that clearly distinguishes it from the rest of the list of ingredients, for example by means of the font, style or background colour."
- Without a list of ingredients: "the word 'contains' followed by the name of the substance or product as listed in Annex II."
- Not required "where the name of the food clearly refers to the substance or product concerned."
- Where several ingredients come from one Annex II source, labelling must make it clear for each.
- Needs the current Annex II list. Use the consolidated version, since it has been amended.

### EU_FIC_NET_QUANTITY — Art. 23(1), (3), Annex IX
- 23(1): "using litres, centilitres, millilitres, kilograms or grams, as appropriate": volume for liquids, mass for other products.
- 23(3): exemptions are in Annex IX. Not read. Until it is, the rule has a `needs_review` condition for "foods sold by number or similar".
- Art. 13(5) also applies: net quantity must appear in the same field of vision as name (see new rule).

### EU_FIC_DATE_MARKING — Art. 24, Annex X
- 24(1): for microbiologically highly perishable foods, "the date of minimum durability shall be replaced by the 'use by' date."
- 24(2): the date is expressed under Annex X.
- Annex X 1(a): "Best before …" when the date includes the day, "Best before end …" otherwise. 1(c): day, month, year in that order, uncoded. Month and year are sufficient for 3 to 18 months, year only above 18 months, day and month for under 3 months.
- Annex X 1(d) lists exemptions (read only the start). Read it fully before writing the evaluator condition.

### EU_FIC_STORAGE — Art. 25
- 25(1): "In cases where foods require special storage conditions and/or conditions of use, those conditions shall be indicated."
- 25(2): after opening, "the storage conditions and/or time limit for consumption shall be indicated, where appropriate."
- Evaluator is conditional and cannot decide "requires special storage" from the label alone. Default `needs_review` unless a product data source states it.

### EU_FIC_ORIGIN — Art. 26
- 26(2)(a): mandatory "where failure to indicate this might mislead the consumer as to the true country of origin."
- 26(2)(b): meat in the CN codes of Annex XI, "subject to the adoption of implementing acts referred to in paragraph 8."
- 26(3): where origin is given and differs from the primary ingredient's, the primary ingredient's origin must also be given or marked as different, also subject to implementing acts.
- The Regulation alone does not give a checkable rule. Keep `needs_review` by default. Add evaluators only after the implementing acts are verified.

### EU_FIC_OPERATOR — Art. 9(1)(h), Art. 8(1)
- 9(1)(h): "the name or business name and address of the food business operator referred to in Article 8(1)."
- 8(1): the responsible operator is "the operator under whose name or business name the food is marketed or, if that operator is not established in the Union, the importer into the Union market."
- **Change the seed citation** from "Art. 8-9" to "Art. 9(1)(h), Art. 8(1)".
- Not required on the pack for containers under 10 cm² (Art. 16(2) lists only 9(1)(a), (c), (e), (f)).

### EU_FIC_NUTRITION_PRESENT — Art. 9(1)(l), Art. 29, Art. 16, Annex V
- 9(1)(l): "a nutrition declaration."
- **Not applicable to:** foods within Directive 2002/46/EC (food supplements) and Directive 2009/54/EC (natural mineral waters) (Art. 29(1)); beverages above 1.2 % alcohol (Art. 16(4)); packaging under 10 cm² (Art. 16(2) does not list (l)); foods in Annex V (Art. 16(3)), for example unprocessed single-ingredient products, waters, herbs and spices, salt, table-top sweeteners, coffee.
- **Remove `supplement` from `product_types`.** The `supplement` type is already `not_covered`, and the Regulation excludes it from this Section.
- Annex V was read only in part. Read the full list before writing the exemption condition.

### EU_FIC_NUTRITION_FORMAT — Art. 30, 32, 34, Annex XV
- 30(1): "energy value; and ... the amounts of fat, saturates, carbohydrate, sugars, protein and salt."
- 32(1): units per Annex XV. 32(2): expressed "per 100 g or per 100 ml."
- 34(1): Art. 30(1) and (2) particulars "included in the same field of vision." 34(2): "in tabular format with the numbers aligned" if space permits, otherwise linear.
- 30(4)-(5): reduced content (energy only, or energy plus fat, saturates, sugars, salt) allowed for beverages above 1.2 % alcohol and certain non-prepacked cases.
- 34(5): negligible amounts may be replaced by "Contains negligible amounts of …".
- Optional content (30(2), per-portion under Art. 33, reference intake under 32(4)-(5)) should be `informational` only.

### NEW: EU_FIC_SAME_FIELD_OF_VISION — Art. 13(5)-(6)
- 13(5): the particulars in Art. 9(1)(a), (e) and (k) (name, net quantity, alcoholic strength) "shall appear in the same field of vision." 13(6): does not apply in the cases of Art. 16(1) and (2).
- Alcoholic strength is out of scope for this category, so the evaluator checks name and net quantity.
- Proposed severity: `major`. Requires a definition of "field of vision" for the evaluator. Treat as `needs_review` when the geometry is ambiguous.

## Changes to make in the seed file and spec

1. `EU_FIC_OPERATOR`: citation to Art. 9(1)(h) and 8(1).
2. `EU_FIC_NUTRITION_*`: remove `supplement`; add `exemptions` for Art. 29, 16(2), 16(4), Annex V.
3. `EU_FIC_INGREDIENTS`: add `exemptions` for Art. 19(1), 16(2), 16(4).
4. `EU_FIC_LEGIBILITY`: set `small_pack_area_cm2: 80` with source Art. 13(3); drop `test_only`.
5. `EU_FIC_ORIGIN`, `STORAGE`: keep as `needs_review` by default until a product data source or the implementing acts are verified.
6. Add `EU_FIC_SAME_FIELD_OF_VISION`.
7. `verified_against` value for each rule: `OJ L 304, 22.11.2011 as published, Art. <n>, read 2026-12-01 by developer (not legal review; consolidated text and amendments not checked)`.

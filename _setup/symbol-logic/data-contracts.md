# Data contracts

Create shared Pydantic v2 / TypeScript Zod schemas in `packages/shared-schemas`. Enums below are the source of truth. Example JSON is illustrative; do not copy `|`-separated values literally.

## Coordinates

`bbox` is `[x0, y0, x1, y1]` in **PDF points (1/72 in) on the page render, origin top-left**. Store the page render DPI alongside it. Never discard coordinates: every extracted item keeps a page and spatial location.

## Upload request

```json
{
  "file_name": "label-front.pdf",
  "content_type": "application/pdf",
  "target_market": "EU",
  "member_states": ["SE"],
  "product_category": "prepacked_food",
  "product_type": "unknown",
  "packaging_type": "unknown",
  "languages_requested": ["en"],
  "source_of_truth": {
    "product_id": null,
    "recipe_version": null,
    "nutrition_version": null
  }
}
```

- `member_states` lists the countries where the product will be sold. National provisions and language requirements vary by member state. If the MCP has no rules for a listed member state, emit a `needs_review` finding rather than skipping it.
- `product_type` enum: `solid_food`, `beverage`, `supplement`, `unknown`.
- `packaging_type` enum: `flexible_film`, `carton`, `glass_jar`, `can`, `unknown`.

## Label element

```json
{
  "element_id": "uuid",
  "assessment_id": "uuid",
  "page": 1,
  "element_type": "ingredients_list",
  "bbox": [101.0, 120.0, 620.0, 840.0],
  "polygon": [],
  "text": "Water, sugar, citric acid",
  "normalized_text": "Water, sugar, citric acid",
  "language": "en",
  "font_size_pt": 8.0,
  "color": "#000000",
  "extraction_confidence": 0.97,
  "semantic_confidence": 0.94,
  "source": "ocr",
  "model_versions": {
    "layout": "prebuilt-layout",
    "classifier": "semantic-classifier-v1"
  },
  "linked_elements": [],
  "regulatory_refs": [],
  "status": "pending_assessment"
}
```

`status` enum: `pending_assessment`, `assessed`, `needs_review`.

### Element types (exact enum values)

```text
brand_identity
product_identity
ingredients_list
allergen_declaration
nutrition_declaration
net_quantity
durability_date
storage_conditions
responsible_food_business
origin_statement
usage_instructions
lot_number
alcohol_strength
legal_text
chemical_hazard
recycling_packaging
certification_claim
marketing_claim
barcode
qr_code
logo
unknown
```

## Icon / symbol candidate record

```json
{
  "symbol_id": "uuid",
  "crop_asset_url": "blob-url",
  "candidate_class": "recycling_symbol",
  "matched_symbol_id": null,
  "visual_similarity": 0.91,
  "ocr_nearby_text": "PET",
  "identified_as": "PET recycling symbol",
  "source_authority": "official_standard_owner",
  "source_url": "https://example.org/official-source",
  "source_version": "2026-11-30",
  "authorization_status": "unverified",
  "confidence": 0.88,
  "review_required": true
}
```

`authorization_status` enum: `verified`, `unverified`, `expired`, `unknown`, `not_applicable`.

## Compliance finding

```json
{
  "finding_id": "uuid",
  "element_id": "uuid",
  "rule_id": "EU_FIC_1169_ART21",
  "severity": "blocking",
  "status": "needs_review",
  "requirement": "Allergens must be emphasized in the ingredients list",
  "observed": "Allergens are present but not visually emphasized",
  "required_action": "emphasize_allergens",
  "citation": {
    "regulation": "Regulation (EU) No 1169/2011",
    "article": "Article 21",
    "source_url": "https://eur-lex.europa.eu/...",
    "effective_date": "2014-12-13",
    "retrieved_at": "2026-11-30T19:44:00Z"
  },
  "rule_source_version": "2026-11-30",
  "confidence": 0.93,
  "review_status": "pending",
  "reviewer_id": null
}
```

Enums:

- `severity`: `blocking`, `major`, `minor`, `informational`
- `status`: `assessed_ok`, `missing`, `incorrect`, `needs_review`, `not_applicable`, `non_compliant`, `approved_compliant`
  - `assessed_ok` is the machine result for "present and passes evaluated rules". It is not final compliance.
  - `non_compliant` is used **only** when the MCP explicitly returns that outcome.
  - `approved_compliant` is set only by a human `regulatory_reviewer`.
- `review_status`: `pending`, `approved`, `rejected`, `escalated`

## Annotation colors

Color is a function of (`status`, `severity`), evaluated top to bottom, first match wins:

| Color | Condition | Meaning |
|---|---|---|
| Red | status `missing` or `non_compliant`, or severity `blocking` with status `incorrect` | Mandatory item missing, invalid or prohibited |
| Yellow | status `incorrect` | Present but needs correction |
| Blue | status `needs_review` | Needs evidence, authorization or jurisdiction-specific confirmation |
| Green | status `assessed_ok` or `approved_compliant` | Present and passes evaluated rules |
| Grey | status `not_applicable` | Not required for this product/market |
| Purple | severity `informational` | Optional improvement or recommendation |

Every annotation has a numbered badge; the legend is part of every export.

## Symbol registry record

```json
{
  "symbol_id": "uuid",
  "canonical_name": "FSC label",
  "aliases": ["Forest Stewardship Council", "FSC"],
  "category": "certification_claim",
  "owner": "FSC",
  "jurisdictions": ["global"],
  "official_source_url": "https://example.org/official-source",
  "asset_url": "blob-url",
  "asset_hash": "sha256",
  "visual_embedding": [],
  "usage_rules": [],
  "license_required": true,
  "license_verification": {
    "method": "manual",
    "status": "unverified"
  },
  "effective_from": "2026-01-01",
  "effective_to": null,
  "source_version": "2026-11-30"
}
```

`license_verification.method`: `manual`, `registry_api`, `certificate_upload`. `status`: `verified`, `unverified`, `expired`, `unknown`.

## Storage model (Cosmos DB)

- Store each label element, finding and symbol candidate as its **own document**, with `assessment_id` as the partition key. Do not embed the whole Label Graph in one document (2 MB item limit).
- Raw extraction output, MCP responses and prompts go to Blob Storage; Cosmos stores references and hashes.

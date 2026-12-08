# Milestone 1 and MVP definition of done

Two different targets. **Milestone 1** is what to build now. The **MVP** is the later full definition.

## Milestone 1 — build only this

Work through the issues in order. Each is one PR with acceptance criteria. Do not start the next until the current one has tests passing.

1. **Infra (Bicep).** Resource group, Container Apps environment, Blob, Cosmos, Service Bus, Key Vault, Document Intelligence, Azure OpenAI, App Insights, all in EU regions. Accept: `what-if` clean, no secrets in templates.
2. **Shared schemas.** Pydantic + Zod for everything in `docs/data-contracts.md`. Accept: round-trip tests, enum parity between Python and TypeScript.
3. **Upload API + ingestion.** Validate type, size, page count, resolution, checksum. Store original in Blob, create `assessment` (status `uploaded`), enqueue `extract_label`. Async when over 10 pages or over the size limit. Accept: invalid files rejected with clear errors.
4. **Layout extraction.** Document Intelligence `prebuilt-layout`, OCR fallback, raw output stored in Blob, normalized to `LabelElement` with page and bbox. Accept: coordinates retained for every element.
5. **Label Graph persistence.** Cosmos documents per element, partition key `assessment_id`. Accept: read/write tests against a mocked Cosmos.
6. **Semantic classification.** Azure OpenAI structured output into the element-type enum, `needs_review` below `SEMANTIC_MIN_CONFIDENCE`. Accept: prompt asks to classify and normalize, never to judge compliance.
7. **MCP client + rule-engine skeleton.** Pinned MCP contract (`docs/regulations-mcp.md`), response caching, evaluator registry, unmapped rules become `needs_review`. Accept: MCP-down returns `assessment_unavailable`.
8. **Annotated output.** SVG overlay and annotated PDF with numbered badges and legend. Accept: colors follow `docs/data-contracts.md`.
9. **Review UI.** Finding list, annotated viewer, side panel with crop, text, citation, source URL, confidence, review buttons. Accept: every finding opens its citation.
10. **Golden tests and evidence pack.** Three EU food labels (synthetic or licensed, no real customer artwork). Evidence pack ZIP with findings JSON/CSV, Label Graph JSON, citations, audit trail and the coverage statement.

Do not build the redesign service until annotated output and the review workflow are stable.

## MVP definition of done (later)

A user can:

1. Upload a PDF or image of a prepacked-food label.
2. Select EU (and member states) as the target market.
3. Receive a processed Label Graph.
4. See an annotated original label with color-coded findings.
5. Open any finding and see its citation and source.
6. See unknown or unverified certification icons flagged for review.
7. Approve or reject proposed changes.
8. Generate a revised label draft (`Draft — requires regulatory review`).
9. Download annotated original, revised draft, JSON, CSV/XLSX and evidence pack.
10. See an immutable audit trail.

## Testing

- **Unit:** file validation, OCR normalization, element classification, ingredient/allergen parsing, nutrition table parsing, symbol thresholds, rule engine, citation completeness, export generation.
- **Integration (CI, mocked):** Document Intelligence, Azure OpenAI, AI Search, Blob, Cosmos, Regulations MCP (fixture-based).
- **Golden labels (target 10; 3 in Milestone 1):** fully compliant label, missing nutrition declaration, missing allergen emphasis, missing operator details, missing net quantity, unsupported health claim, unknown certification logo, expired certification, multilingual label, low-resolution scan. Add product-type variants (beverage, supplement) once the MCP supports them.
- Each golden test asserts: element classifications, findings, severity, citations, review flags, and annotation coordinates within tolerance.

## Web UI screens

1. Upload: drag-and-drop, market, member state and category selectors, validation, progress.
2. Assessment workspace: annotated viewer, filterable finding list, element inspector, citation panel, confidence indicators, review actions.
3. Data completion: missing nutrition values, operator details, ingredient/allergen confirmation, source-of-truth import.
4. Redesign preview (Phase 2): side-by-side, change list, accept/reject.
5. Evidence and export: findings export, annotated PDF, audit trail, source pack.

## Exports

Annotated PDF, SVG overlay, PNG previews, CSV/XLSX findings, JSON Label Graph, evidence pack (PDF or ZIP) including the coverage statement.

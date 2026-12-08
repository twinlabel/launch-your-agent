# Architecture

Use Azure-native managed services, **EU regions only**, with EU-scoped Azure OpenAI deployments (no global routing). Verify service names and lifecycle status against current Azure documentation before building (for example Azure AI Vision custom models and the agent service offering).

## Decisions

Where options exist, use these defaults unless the repo already decides otherwise:

- Ingress: **Azure Container Apps ingress** (no API Management in the MVP).
- Async jobs: **Azure Service Bus** (dead-letter queues and sessions are needed for retries).
- Orchestration agents: optional; deterministic services make all compliance decisions.

## Flow

```text
Web app / API
   │
   ▼
Container Apps ingress
   │
   ▼
Ingestion service (Container Apps)
   ├── Blob Storage: original upload, page renders, crops, exports
   ├── Service Bus: async processing
   │
   ▼
Extraction pipeline (Container Apps)
   ├── Document Intelligence: prebuilt-layout (+ barcode add-on)
   ├── Vision / custom model: icon and graphic detection
   ├── Azure OpenAI: semantic classification and normalization only
   ├── Cosmos DB: Label Graph, findings, review state
   │
   ▼
Regulations and symbol services
   ├── Regulations MCP: the only legal-rules source
   ├── AI Search: citation/source retrieval for display, and symbol hybrid retrieval
   ├── Blob Storage: source PDFs, symbol assets, licences
   ├── Cosmos DB: symbol registry, certification registry, provenance
   │
   ▼
Compliance services
   ├── Rule engine (deterministic Python)
   ├── Azure OpenAI: human-readable explanations after a rule result exists
   │
   ▼
Review and export
   ├── Web UI: annotation, review, approval
   ├── Blob Storage: exports and immutable audit artifacts
   ├── Key Vault, Monitor / Application Insights, Entra ID
```

## Service rules

| Concern | Service | Rule |
|---|---|---|
| File storage | Blob Storage | Original upload, renders, crops, SVG/PDF, exports, audit artifacts. Customer-scoped containers. |
| Audit immutability | Blob immutability (WORM) policies | Define retention period; document how it interacts with GDPR deletion requests before go-live. |
| Extraction | Document Intelligence | `prebuilt-layout` for text, tables, reading order, boxes. Use OCR when no usable text layer. Try the barcode add-on before building custom barcode/QR detection. |
| Icon detection | Vision or custom model | Detect and crop logos, marks, recycling symbols, pictograms, CE marks, QR codes, barcodes, nutrition graphics. |
| Icon matching | AI Search + embeddings | Hybrid retrieval plus exact template match for high-risk symbols. |
| Semantic extraction | Azure OpenAI | Structured output with strict JSON schema. Never legal conclusions. |
| Legal rules | Regulations MCP | Structured rules, citations, effective dates, severity, required actions. |
| State | Cosmos DB | One document per element/finding, partition key `assessment_id`. |
| Jobs | Service Bus | Queues for OCR, extraction, rule evaluation, rendering, export. |
| Secrets / identity | Key Vault, Entra ID | Managed identities for resource access. |
| Observability | Monitor + App Insights | Trace every stage, model call, rule result and user action. |

## Confidence calibration

LLM-reported confidence is not calibrated. Thresholds in `.env` are starting defaults. Calibrate them against the golden set and log the calibration run and result in the repo.

## Security and privacy

- Authenticate with Microsoft Entra ID. Roles: `brand_user`, `regulatory_reviewer`, `admin`.
- Encrypt at rest and in transit. Redact secrets and artwork from logs.
- Do not send full customer artwork to third-party services without an approved data-processing configuration.
- Immutable audit record per assessment: input hash, file metadata, model versions and prompts, raw MCP response, rule results, reviewer decisions, export artifacts.

## Repository structure

Create if missing:

```text
/
├── .github/
│   ├── copilot-instructions.md
│   └── instructions/
├── apps/web/{src,tests}/
├── services/{api,ingestion,extraction,rules,symbols,redesign,export}/
├── packages/{shared-schemas,label-graph,compliance-rules,ui-components}/
├── infra/{bicep,environments}/
├── docs/{architecture,data-contracts,regulations-mcp,symbol-library,review-workflow,milestone-1}.md
├── tests/{unit,integration,golden}/
└── README.md
```

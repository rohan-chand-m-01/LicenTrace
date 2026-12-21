<table align="center" bgcolor="#0f1117"><tr><td align="center"><img src="https://i.ibb.co/KpC313gJ/White%2DLicen%2DTrace%2DSparkle%2DLogo.png?v=20261023" alt="LicenTrace logo" width="360" /></td></tr></table>

<h1 align="center">LicenTrace</h1>

<p align="center"><strong>The "Hugging Face" for Indian Regulatory AI 🇮🇳 ( IMP : DPDP )</strong></p>

<p align="center">
  <a href="https://github.com/VenkateshReddy007/LicenTrace/actions/workflows/ci.yml"><img src="https://github.com/VenkateshReddy007/LicenTrace/actions/workflows/ci.yml/badge.svg" alt="Build status" /></a>
  <a href="https://github.com/VenkateshReddy007/LicenTrace/blob/main/LICENSE"><img src="https://img.shields.io/github/license/VenkateshReddy007/LicenTrace" alt="License" /></a>
  <a href="https://github.com/VenkateshReddy007/LicenTrace/stargazers"><img src="https://img.shields.io/github/stars/VenkateshReddy007/LicenTrace" alt="Stars" /></a>
  <a href="https://github.com/VenkateshReddy007/LicenTrace/network/members"><img src="https://img.shields.io/github/forks/VenkateshReddy007/LicenTrace" alt="Forks" /></a>
  <a href="https://github.com/VenkateshReddy007/LicenTrace"><img src="https://img.shields.io/github/languages/top/VenkateshReddy007/LicenTrace" alt="Top language" /></a>
</p>

LicenTrace is an open source, local first compliance workspace for Indian businesses. It brings regulatory sources, versioned rule packs, deterministic checks, obligation relationships, payroll workflows, document extraction, and human review into one application.

The system follows one boundary: Gemma can explain and draft, while the deterministic engine evaluates legal values from cited rule packs. Every generated assessment remains a draft for human review. LicenTrace is not tax or legal advice.

## Product screenshots

<p align="center"><img src="docs/screenshots/landing_page.png" alt="LicenTrace landing page" width="100%" /></p>
<p align="center"><img src="docs/screenshots/dashboard.png" alt="LicenTrace compliance workspace dashboard" width="100%" /></p>


## Problem statement

Indian businesses operate across GST, tax deduction at source, provident fund, employee state insurance, professional tax, food safety, privacy, and labour requirements. Rules and filing duties are spread across authorities, change over time, and apply differently by business profile and state.

Teams often reconcile notices, spreadsheets, filing calendars, and advice by hand. A missed update can affect multiple obligations. Sending invoices or payroll files to a hosted model can also expose sensitive business data.

## Solution approach

1. Monitor configured official and local regulatory sources and record changes for review.
2. Store rules in versioned packs with source citations, effective dates, and integrity checks.
3. Evaluate supported rules with a deterministic engine. The model does not choose rates, thresholds, sections, or due dates.
4. Use Gemma through local Ollama for grounded summaries, document assistance, and rule drafts. Remote providers remain opt in.
5. Connect obligations in a graph so a business event or rule change can surface related duties.
6. Route uncertain or generated work to a human review queue and record agent actions in the audit ledger.

## Architecture

The diagram below shows the request path and the separate responsibilities of Gemma and the deterministic rule engine. It is a text based Mermaid diagram, so GitHub can render it directly and keep every system boundary readable.

```mermaid
flowchart TB
  USER["Finance and compliance teams"] ==> WEB["Next.js workspace"]
  WEB ==> API["FastAPI application"]

  API ==> INTAKE["Local document intake and source monitoring"]
  INTAKE ==> EVIDENCE["Cited source records and versioned Rule Packs"]
  EVIDENCE ==> KNOWLEDGE["Local retrieval, regulation corpus, and obligation graph"]

  KNOWLEDGE ==> GEMMA["Gemma 4 through local Ollama<br/>Explains evidence and drafts suggestions"]
  EVIDENCE ==> RULES["Deterministic Rail B<br/>Calculates outcomes from cited rules"]
  GEMMA ==> COMPARE["DRCA compares the two rails"]
  RULES ==> COMPARE
  COMPARE ==> CASCADE["COCE traces related obligations"]
  CASCADE ==> REVIEW["Human review queue<br/>AI work stays a draft"]
  REVIEW ==> AUDIT["CAAL append only audit ledger"]

  API ==> STORE["PostgreSQL records"]
  API ==> EVENTS["Redis and WebSocket events"]
  EVENTS ==> WEB
  OPTIONAL["Remote model fallback<br/>operator opt in only"] ==> GEMMA

  classDef gemma fill:#6d5dfc,color:#ffffff,stroke:#4538c9
  classDef rules fill:#e8f7f1,color:#123c2e,stroke:#16a36a
  classDef review fill:#fff4df,color:#563700,stroke:#e5a100
  class GEMMA gemma
  class RULES rules
  class REVIEW review
```

### Gemma role and guardrails

Gemma 4 is the local language and vision assistant. The API retrieves relevant source passages and business context, then Gemma explains them, summarizes changes, helps read documents, and drafts proposed rule updates. It does not set tax rates, contribution percentages, filing dates, thresholds, or legal references.

The deterministic Rail B engine calculates supported outcomes from cited, versioned Rule Packs. DRCA compares the assistant output with that result. COCE traces affected duties, and generated work stays in the human review queue until a reviewer approves it. The default Ollama path keeps business documents on the operator's machine. A remote model can be used only after an operator explicitly enables that fallback.

### Main components

1. Web application: Next.js 14, React, TypeScript, and Tailwind CSS.
2. API: FastAPI with asynchronous SQLAlchemy and PostgreSQL.
3. Deterministic rail: GST, PF, ESI, PT, and TDS evaluators validate structured inputs against rule packs.
4. Knowledge layer: obligation graph, regulation corpus, retrieval, citations, and content addressed rule registry.
5. Agent workflow: source monitoring, change analysis, obligation cascades, dual rail comparison, human review, and audit recording.
6. Local model: Ollama serves Gemma 4 for assistance that benefits from language or vision understanding.
7. Local support services: Redis, ChromaDB, and mock regulatory portals support events, retrieval, and offline development.

## Gemma 4 in LicenTrace

Gemma 4 is the primary language model for assisted tasks. Ollama serves it locally by default. The application can use it for the following work while keeping rule evaluation in deterministic code.

1. Regulatory summaries: explain source text and retrieved passages in plain language with references supplied by the application.
2. Compliance assistance: answer questions using business context, the regulation corpus, and the obligation graph.
3. Document reading: use multimodal input for local OCR assistance when native PDF extraction is insufficient.
4. Rule drafting: turn cited source material into a proposed rule pack change for validation and review.
5. Structured output: draft fields and summaries that the API validates before showing them to a reviewer.
6. Change explanation: describe what changed, which obligations may be related, and what evidence supports the explanation.
7. Developer support: help generate candidate tests and repair suggestions for a rule draft, which still require deterministic validation.
8. Local deployment choices: select a Gemma 4 size that fits available memory and latency needs through environment configuration.

Gemma does not determine tax rates, contribution percentages, filing dates, monetary thresholds, or legal section references. The deterministic engine and cited rule packs own those values. Business documents stay local under the default provider policy. An operator must explicitly enable any remote fallback.

Gemma 4 provides open weight models across small, dense, mixture of experts, and unified variants, with text and image input and expanded audio support on selected variants. Review the [Google Gemma documentation](https://ai.google.dev/gemma/docs/core) and the [Ollama Gemma library](https://ollama.com/library/gemma4) for current capabilities and runtime details.

## Why 2026

1. Regulatory data is increasingly digital, but operators still need traceable interpretation across changing notices and business obligations.
2. Local multimodal models make it practical to add document assistance while keeping source files on the operator's computer.
3. Gemma 4 supports reasoning and multimodal use across hardware sizes, so teams can choose a local model that fits their machine.
4. India has a broad base of small businesses with recurring tax and workforce compliance needs. The Ministry of MSME dashboard reported about 98.9 million combined Udyam and Udyam Assist registrations on 19 October 2026. This is a registration count, not a count of software buyers.

## Market context

Grand View Research estimates India's tax management software market at USD 618.3 million for 2026 and projects USD 1,370.1 million by 2033, with a 12 percent compound annual growth rate. This is a third party market estimate for the wider tax management software category, not a LicenTrace revenue forecast or serviceable market calculation. See the [India tax management software market estimate](https://www.grandviewresearch.com/horizon/outlook/tax%2Dmanagement%2Dsoftware%2Dmarket/india) and the [Ministry of MSME dashboard](https://dashboard.msme.gov.in/).

## Intended users

1. Small and medium businesses that manage recurring tax and workforce obligations.
2. Chartered accountants and company secretaries who review evidence and client compliance status.
3. Payroll and finance teams that prepare records and track filing readiness.
4. Compliance software teams that need local rule validation and source monitoring.
5. Researchers and developers building open regulatory technology for India.

## Core capabilities

1. Compliance dashboard, source status, and regulatory change feed.
2. GST invoice and payroll CSV extraction with validation feedback.
3. GST readiness and payroll obligation views.
4. Obligation graph with related duties and change context.
5. Rule pack registry, validation workspace, and source citations.
6. AI assistant grounded in local context, with configured provider status.
7. Human review queue and append only audit trail.
8. Synthetic fixture generation with Great Generator for local development.
9. Local mock portals for offline scenarios.

## Data protection and review

1. Local Gemma through Ollama is the default provider.
2. Remote model fallback is disabled unless an operator enables it.
3. Payroll and business documents are blocked from remote fallback by the default data policy.
4. Compliance calculations run through deterministic rules, not model generated values.
5. AI assisted assessments and rule changes are drafts for human review.
6. Rule packs preserve source citations and content identity.
7. Audit records are designed for append only review.
8. Every user must verify outcomes with a qualified professional. Not tax advice. Verify with a Chartered Accountant.

### DPDP workflows with local Gemma

LicenTrace supports privacy workflows related to India's Digital Personal Data Protection Act. Gemma 4 through Ollama can help the assistant explain supplied privacy source material locally; responses remain drafts and require a reviewed, cited Rule Pack for legal conclusions. The DPDP services provide deterministic personal data redaction, encrypted token storage, consent recording, and a simulated breach workflow that produces a draft notification template. Gemma does not itself resolve legal compliance, determine statutory deadlines, or replace qualified legal review. Business data is not sent to a remote model unless an operator explicitly enables a permitted fallback.

## Quick start

The [hosted dashboard](https://licentrace01.vercel.app/dashboard) includes a read-only preview with fictional businesses. The full workspace uses the FastAPI service and database on your computer.

### Requirements

1. Python 3.11 or newer.
2. Node.js 24 for the web application.
3. Docker Desktop with Docker Compose.
4. Ollama for local Gemma 4 assistance.

### Configure

```powershell
cp .env.example .env
ollama pull gemma4
```

Review `.env` and set local service URLs or credentials only when required. Keep `.env` private. The sample file contains defaults and non secret placeholders.

### Start services

Start PostgreSQL, Redis, and the API from the repository root:

```powershell
docker compose up -d --build api
```

In a second terminal, start the web application:

```powershell
cd apps/web
npm ci --legacy-peer-deps
npm run dev
```

Open [the local dashboard](http://localhost:3000/dashboard). The API automatically loads sample businesses into an empty database. Check [API health](http://localhost:8001/v1/health) if the dashboard cannot connect.

To use the hosted dashboard with your local API, add `https://licentrace01.vercel.app` to the `WEB_ORIGINS` JSON array in `.env`. Run `docker compose up -d api` to apply the change, then select **Connect local API** on the hosted dashboard. Your browser may prompt for permission to connect to local services. Only add origins you trust with your local workspace.

### Generate synthetic fixtures

LicenTrace integrates [Great Generator](https://github.com/GreatDataLabs/great%2Dgenerator) to create realistic descriptive fields for local development records. A fixed seed makes the fixture set repeatable. The default generator runs locally without an advisor or model call.

Great Generator supplies synthetic names and other descriptive fields. LicenTrace code creates and validates compliance identifiers, invoice scenarios, and payroll calculations. Generated records are marked synthetic and include a manifest with the seed, row counts, files, and generator version. The Admin page and local API also let you review the manifest and regenerate fixtures.

```powershell
make synthetic
```

Generated records are fictional local development data. Great Generator does not turn production records into anonymous data. Keep real business records out of synthetic generation. The command line and local API both support seed and record count options. See the [synthetic data guide](docs/synthetic_data.md) for usage, API controls, and output files.

## API entry points

1. `GET /health` returns API health.
2. `GET /v1/health` returns the versioned health response.
3. `GET /compliance/businesses` lists business compliance status.
4. `GET /obligations` lists obligations.
5. `POST /assistant/chat` runs the grounded assistant flow.
6. `GET /audit` reads audit entries.
7. `GET` and `POST /hitl` read or update human review work.
8. `GET /gst/filing%2Dstatus` reads GST readiness.
9. `POST /payroll/compute` computes configured payroll obligations for a business.
10. `GET /knowledge/graph` returns obligation graph data.
11. `POST /v1/documents` extracts and validates a supported document locally.
12. `POST /admin/demo/trigger%2Dchange` starts a local change scenario.
13. `GET /admin/scraping%2Dhealth` reports configured source health.
14. `WS /ws/retrigger` streams change events.

## Repository guide

1. `apps/web` contains the Next.js user interface.
2. The mock portal applications contain local regulatory portal fixtures.
3. `services/api` contains the FastAPI application and routes.
4. `services/agents` contains the monitoring, assessment, review, payroll, and audit agents.
5. `services/knowledge` contains rule evaluation, retrieval, and the obligation graph.
6. `rulepacks` contains versioned compliance rules and their active pointer.
7. `data/seed` contains local seed inputs.
8. `scripts` contains setup, validation, and synthetic data utilities.
9. `packages/sdk_py` contains the Python client.
10. `packages/mcp` contains the Model Context Protocol server.

## Contributors

<table>
  <tr><th>Builder</th><th>Assumed project role</th></tr>
  <tr><td><img src="https://github.com/rohan%2Dchand%2Dm%2D01.png?size=160" alt="Rohan Chand profile photo" width="88" /><br /><a href="https://github.com/rohan&#45;chand&#45;m&#45;01">Rohan Chand</a></td><td>Backend services, AI integration, and agent workflows</td></tr>
  <tr><td><img src="https://github.com/VenkateshReddy007.png?size=160" alt="Venkatesh Reddy K profile photo" width="88" /><br /><a href="https://github.com/VenkateshReddy007">Venkatesh Reddy K</a></td><td>Product direction, frontend experience, and compliance workflows</td></tr>
</table>

Contributions are welcome. Please open an issue to discuss substantial changes, include tests for rule behavior, cite official sources for legal values, and keep generated assessments in draft until review.

## License and notice

LicenTrace is distributed under the Apache License 2.0. See [LICENSE](LICENSE).

This software supports compliance operations and is not a substitute for professional tax or legal advice. Verify every assessment with a qualified Chartered Accountant or Company Secretary.

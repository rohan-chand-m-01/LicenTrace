# Judging Map — LicenTrace

> This document maps each judging criterion directly to file paths,
> screens, and demo steps in the repository.

---

## Criterion 1: Usability

**"Can a non-technical user operate the system?"**

| What | Where |
|------|-------|
| 90-second hero demo (Simulate → Self-Repair → Approve → Hot-Swap) | `apps/web/app/(dashboard)/compliance-feed/page.tsx` · route `/compliance-feed` or `/changes` |
| 1-click "Simulate CBIC Notification (Demo Mode)" button | `compliance-feed/page.tsx` → `simulateNotification()` |
| Live pipeline stepper (7 steps, SSE-driven) | `compliance-feed/page.tsx` → `PIPELINE_STEPS` constant |
| Verdict card: ELIGIBLE / BLOCKED / NEEDS INFO with INR breakdown | `check/page.tsx` |
| Multilingual plain-language cards (EN / हिंदी / ಕನ್ನಡ / తెలుగు) | `studio/page.tsx`, `services/agents/coce/plain_language.py` |
| Persistent disclaimer "Not tax advice. Verify with a CA." | Every route footer · `apps/web/app/(dashboard)/layout.tsx` |
| Global Command Palette (Cmd+K) | `apps/web/components/compliance/CommandPalette.tsx` |
| Privacy badge: Local-Only / Cloud Fallback Active | `apps/web/components/compliance/PrivacyBadge.tsx` |
| Version Time Machine side-by-side | `check/page.tsx` → `compareMode` state |
| GSTR-2B Reconciliation with mismatch grouping | `check/page.tsx` → tab "GSTR-2B Reconciliation" |

---

## Criterion 2: Creativity

**"Novel ideas and unexpected but effective approaches"**

| What | Where |
|------|-------|
| Zero-LLM deterministic compliance engine (Phase 2 AST evaluator) | `services/knowledge/rule_engine/evaluator.py` |
| JSON AST expression system (no eval, no free-text Python) | `services/knowledge/rulepack_schema.py` → `ASTNode` discriminated union |
| Hash-chained CAAL audit ledger (blockchain-inspired, no blockchain) | `services/agents/caal/ledger_writer.py` → `verify_audit_chain()` |
| Ed25519-signed, content-addressed Rule Pack objects | `services/knowledge/rulepack_schema.py` → `sign_rulepack()`, `verify_rulepack()` |
| Self-repair loop: Gemma 4 drafts → Validator rejects → Gemma fixes | `services/agents/irda/rule_synthesis_agent.py` → `MAX_REPAIR_CYCLES = 3` |
| Rule Synthesis Agent with CitationVerifier (≥0.90 similarity) | `services/agents/irda/citation_verifier.py` |
| Zero-restart hot-reload via atomic `ActiveRuleSet` swap | `services/api/websocket/retrigger_ws.py` → `_swap_active()` |
| Version Time Machine: same invoice, different Rule Pack outcome | `apps/web/app/(dashboard)/check/page.tsx` → `compareMode` |
| MCP Server for AI IDEs | `packages/mcp/server.py` |
| IndiaComplianceBench: 87 engine-verified deterministic test cases | `data/benchmarks/india_compliance_bench.json` |

---

## Criterion 3: Scalability

**"Can it handle real-world load?"**

| What | Where |
|------|-------|
| 100 batch deterministic checks — zero LLM calls (proven by test) | `tests/test_zero_llm_on_check.py` |
| Engine throughput: ~5,000 checks/sec (measured in `make bench`) | `licentrace_cli.py` → `bench` command · `data/benchmarks/` |
| Content-hash response cache (same text → 0 tokens) | `services/knowledge/llm_router.py` → `_ResponseCache` |
| Circuit breaker for local Ollama failures | `services/knowledge/llm_router.py` → `CircuitBreaker` |
| Immutable object store (packs never rewritten) | `services/knowledge/registry.py` → `_write_object()` |
| Atomic file writes (write-to-tmp → fsync → os.replace) | `services/knowledge/registry.py` → `_atomic_write()` |
| Offline-first: deterministic engine works with no network | `packages/sdk_py/licentrace/client.py` → `EmbeddedClient` |
| APScheduler portal polling (30-second interval, portal stagger) | `services/scheduler/polling_jobs.py` |
| PostgreSQL + Redis for production persistence | `docker-compose.yml` |

---

## Criterion 4: Adaptability

**"Works across domains, geographies, and use cases"**

| What | Where |
|------|-------|
| 10 Rule Packs covering 5 domains (GST, TDS, PF, ESIC, PT) | `scripts/seed_rulepacks.py` → `ALL_PACKS` |
| Karnataka-specific jurisdiction (`IN-KA`) | `scripts/seed_rulepacks.py` → `_ka_pt_pack()` |
| IT Act 1961 ↔ IT Act 2025 section aliases (effective 1 Apr 2026) | `scripts/seed_rulepacks.py` → `SectionAlias` in TDS packs |
| Fallback data policy (`public_only` / `redacted_documents`) | `services/knowledge/llm_router.py` → `DataPolicy` |
| PII redaction (PAN, GSTIN, Aadhaar, phone, IFSC, email) | `services/agents/dpdp/vault_manager.py` → `redact_pii()` |
| Four LLM providers: Ollama (Gemma 4), llama.cpp, Gemini, OpenRouter | `services/knowledge/llm_provider.py` |
| MockProvider for CI and offline demos (instant, zero network) | `services/knowledge/llm_provider.py` → `MockProvider` |
| EmbeddedClient SDK (zero server) | `packages/sdk_py/licentrace/client.py` → `EmbeddedClient` |
| Local mock portals deployable to Vercel | `apps/mock-portals/` |
| Contributor Studio for community rule contributions | `apps/web/app/(dashboard)/studio/page.tsx` |

---

## 90-Second Demo Script

```
0:00  Open /changes → click "Simulate CBIC Notification (Demo Mode)"
0:05  Watch live pipeline stepper: Fetch → OCR → Extract → Draft → Validate
0:25  See validation diagnostic appear → click "Ask Gemma to Fix (Self-Repair)"
0:40  All checks turn green → click "Approve & Activate"
0:45  Toast: "gst_itc@1.3.0 activated at HH:MM:SS IST"
0:47  Top bar version pill morphs: gst_itc@1.2.0 → gst_itc@1.3.0
0:50  Navigate to /check → load synthetic invoice → run check
0:55  Click "Compare Side-by-Side" → see ELIGIBLE (v1.2.0) vs BLOCKED (v1.3.0)
1:05  Click "Rollback to 1.2.0" → instant rollback, toast confirms
1:10  Run 'python licentrace_cli.py bench' in terminal → 100% pass, ~5000/sec
1:20  Show /bench dashboard → leaderboard, throughput chart
1:30  Done. Total: zero restarts, zero LLM calls on compliance path.
```

---

## Key Files Quick Reference

```
licentrace_cli.py                    CLI entry point
packages/sdk_py/licentrace/          Python SDK (Embedded + Remote)
packages/mcp/server.py               MCP server for AI IDEs
services/knowledge/rule_engine/      Deterministic engine (Phase 2)
services/knowledge/rulepack_schema.py Rule Pack schema (Pydantic v2)
services/knowledge/registry.py       Content-addressed Rule Pack registry
services/agents/irda/                Ingestion pipeline agents
services/agents/caal/                Hash-chained audit ledger
tests/test_zero_llm_on_check.py      Zero-LLM-cost proof (100 checks)
data/benchmarks/india_compliance_bench.json  87-case benchmark
docs/schema/rulepack.schema.json     Draft 2020-12 JSON Schema
apps/web/app/(dashboard)/changes/    Regulatory Change Center
apps/web/app/(dashboard)/check/      Compliance Check Workspace
apps/web/app/(dashboard)/registry/   Rule Pack Registry Browser
```

*Not tax advice. Verify with a Chartered Accountant.*

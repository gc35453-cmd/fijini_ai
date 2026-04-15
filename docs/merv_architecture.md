# Merv — Architecture, Vision & Status

> **Status**: ARCHIVED (v0.1 implemented, evolution paused)
> **Last updated**: 2026-03-28
> **Resume trigger**: hardware upgrade (GPU) or Evidence Store becomes priority

---

## Table of Contents

1. [What is Merv](#what-is-merv)
2. [Current implementation (v0.1)](#current-implementation-v01)
3. [Final vision](#final-vision)
4. [Gap analysis](#gap-analysis)
5. [Roadmap](#roadmap)
6. [Hardware evaluation](#hardware-evaluation)
7. [Decisions already made](#decisions-already-made)
8. [Open decisions](#open-decisions)
9. [How to resume this work](#how-to-resume-this-work)

---

## What is Merv

Merv is a **local, self-hosted cognitive layer** for Avenora.ai. It is not a chatbot, not a ChatGPT clone, and not a replacement for the quantitative core (XGBoost models, Kelly sizing, CLV tracking).

The thesis: the quant core calculates `model_prob`, EV, CLV, and picks. Merv adds **context, evidence, explainability, auditing, and decision support** on top — with zero paid external dependencies.

Today, Merv v0.1 exists only as a local alternative to the Gemini-based ContextAgent provider. The final vision is much broader.

---

## Current implementation (v0.1)

### What exists

A drop-in local LLM provider for the ContextAgent (Round 2 of the multi-agent debate system), activated via `CONTEXT_PROVIDER=local`.

### Files

| File | Purpose |
|---|---|
| `backend/agents/merv_local_provider.py` | Local LLM provider using `llama-cpp-python` + GGUF |
| `backend/agents/context_provider.py` | `ContextProvider` Protocol (interface contract) |
| `backend/agents/context_utils.py` | Shared helpers: `clamp()`, `resolve_fixture_metadata()` |
| `backend/agents/context_agent.py` | Dispatcher: selects Gemini or Merv based on config |
| `requirements-merv.txt` | Optional dependency: `llama-cpp-python>=0.3.0` |
| `tests/test_merv_local_provider_unit.py` | 32 unit tests (all mocked, no model file needed) |

### Architecture

```
DebateOrchestrator
    └── ContextAgent (dispatcher)
            ├── GeminiContextProvider (default)
            │     └── Gemini 2.5 Flash + Google Search Grounding
            └── MervLocalProvider (opt-in, CONTEXT_PROVIDER=local)
                  └── llama-cpp-python + GGUF model
```

### Key design properties

- **Ultra-lazy import**: `llama_cpp` is imported inside `_load_model()` only, never at module level. If `CONTEXT_PROVIDER=gemini` (default), the dependency is never touched.
- **Singleton**: `get_merv_local_provider()` returns a process-level singleton. The GGUF model loads once and stays in memory.
- **GBNF grammar**: JSON output is constrained by a formal grammar, guaranteeing parseable structure without stop-sequence hacks.
- **Graceful degradation**: returns `None` if model file missing, dependency not installed, or inference fails. The debate continues without context.
- **Own prompt**: no references to Google Search or web tools. Explicitly states the model reasons over provided data only and should abstain (`probability_adjustment=0.0`) when evidence is insufficient.
- **Traceability**: `tools_used=["local_llm"]`, `sources=["fixture_metadata", "agent_analyses", "escalation_context"]`.
- **Backward compatibility**: `ContextAgent(client=mock)` always routes to Gemini. Existing tests unchanged.

### What v0.1 can do

- Replace Gemini as the Round 2 context provider in the debate system
- Produce a `ContextInsight` with `probability_adjustment` (clamped ±0.5, effective ±0.05 after `CONTEXT_ADJ_HARD_CAP`)
- Run in batch pipeline or respond to `/agents/predict/` endpoint

### What v0.1 cannot do

- Access the internet or any external data source
- Add information the quantitative agents don't already have
- Explain picks, audit papertrade, generate reports, or do research
- Fine-tune or adapt to domain-specific knowledge

### Configuration

```bash
# .env
CONTEXT_PROVIDER=local
MERV_MODEL_PATH=/path/to/model.gguf
MERV_N_CTX=2048
MERV_TEMPERATURE=0.1
MERV_SEED=              # optional, for reproducibility
```

### Test verification

```bash
# Merv-specific tests (mocked, no model needed)
.venv/bin/python -m pytest tests/test_merv_local_provider_unit.py -q

# Regression (Gemini path unchanged)
.venv/bin/python -m pytest tests/test_agents_context_unit.py -q

# Full agent suite
.venv/bin/python -m pytest tests/test_agents_*.py -q
```

---

## Final vision

The final vision of Merv is a **private, self-hosted cognitive layer** over Avenora.ai, specialized in football, betting, EV, CLV, tactics, context, and auditing.

### Capabilities (target)

| Capability | Description |
|---|---|
| **Context pre-match** | Injuries, suspensions, weather, manager changes, motivation — sourced from free APIs/RSS, stored in Evidence Store, injected into the debate |
| **Pick explanation** | Human-readable rationale for why a bet was picked or rejected, for the frontend Picks Terminal |
| **Papertrade audit** | Periodic analysis of paper bet performance: which markets/leagues are working, which are drifting |
| **CLV/model research** | On-demand analysis of CLV trends, calibration drift, feature importance shifts |
| **Operational diagnostics** | Pipeline health checks, data quality alerts, anomaly investigation |
| **Reports** | Daily/weekly summaries of pipeline activity, P&L, CLV, model performance |
| **Domain tuning** | Fine-tuned model that understands Avenora's specific terminology, schemas, and domain |

### Architectural principle

```
Quant Core (XGBoost, Kelly, CLV)
    = calculates model_prob, EV, edge, picks
    = source of truth for all quantitative decisions

Merv (local LLM + Evidence Store)
    = adds context, evidence, explainability
    = never overrides quant decisions
    = reads from the same DB, enriches outputs
```

### Strategic constraint

**Zero paid external dependencies.** Gemini Flash free tier (1,500 req/day) is acceptable as a bridge, but the goal is full local operation.

---

## Gap analysis

| Dimension | v0.1 (today) | Final vision | Gap |
|---|---|---|---|
| Data sources | Agent analyses + fixture metadata only | Evidence Store (injuries, weather, news, curated facts) | No external data ingestion |
| Web access | None | Free APIs, RSS feeds, scraping | No fetchers exist |
| Storage | None (stateless per-request) | SQLite evidence tables with TTL | No persistence layer |
| Retrieval | None | RAG over evidence + historical analysis | No embedding model, no vector store |
| Explanation | JSON adjustment only | Human-readable pick rationale | No explanation pipeline |
| Auditing | None | Periodic papertrade/CLV/drift analysis | No audit workflows |
| Reports | None | Daily/weekly batch reports | No report templates |
| Domain tuning | Generic instruction-tuned model | LoRA fine-tuned on football/betting domain | No training data, no GPU |
| Integration points | ContextAgent only (Round 2 debate) | Context + Picks Terminal + Admin + CLI | Single integration point |
| Model quality | Generic 3B/7B | Domain-specialized | No fine-tuning capability |

### Critical gap

The biggest functional gap is **not the LLM** — it's the **Evidence Store**. A mediocre 3B model reasoning over good curated data (injuries, suspensions, weather) is more valuable than a brilliant 14B reasoning over the same agent analyses that XGBoost already processed. The Evidence Store is what transforms Merv from "second pass over same data" to "new information source."

---

## Roadmap

### v0.1 — Local Context Provider [DONE]

- Drop-in Gemini replacement for ContextAgent
- `llama-cpp-python` + GGUF + GBNF grammar
- Graceful degradation, singleton, lazy import
- 32 unit tests passing

### v0.2 — Measure & Harden

- Log context adjustment distribution (mean, std, % abstentions)
- Track latency per fixture (prompt construction + inference)
- Compare Gemini vs local adjustment quality on same fixtures
- A/B logging: run both providers, log both, use Gemini for consensus
- **Deliverable**: data to decide if local adds signal or noise

### v0.3 — Evidence Store

- New SQLite tables: `evidence_facts` (structured), `evidence_raw` (source cache)
- Schema: `(fact_id, fixture_id, fact_type, content, source_url, captured_at, expires_at)`
- Fact types: `injury`, `suspension`, `weather`, `manager_change`, `transfer`, `motivation`
- Fetchers (cronjobs, no LLM in the loop):
  - Injuries/suspensions: free API or RSS scraping
  - Weather: OpenWeatherMap free tier (60 calls/min)
  - Team news: curated RSS feeds
- Evidence injection into ContextAgent prompt (both Gemini and local)
- **This is the highest-value phase** — new data > better model

### v1.0 — Scout (Curated Async Fetchers)

- Structured fetcher framework: `BaseFetcher` → `InjuryFetcher`, `WeatherFetcher`, etc.
- Async execution via `asyncio.gather` with timeout per source
- Deduplication and TTL-based expiry in evidence tables
- Pre-pipeline enrichment: run scout before compute-signals step
- Manual trigger: `POST /merv/scout/{fixture_id}`

### v1.1 — Partial Gemini Replacement

- ContextAgent uses Evidence Store + local LLM instead of Gemini web search
- Only viable if Evidence Store has good coverage (injury/suspension data for 11 leagues)
- Gemini stays as fallback for fixtures without evidence
- **Decision gate**: only proceed if v0.2 metrics show local + evidence >= Gemini quality

### v1.5 — Analyst (Batch Reports)

- Daily pipeline summary: picks made, CLV trend, calibration status
- Weekly market analysis: which leagues/markets are performing
- On-demand: "explain this bet", "why was this rejected"
- **Batch only** — generate reports post-pipeline, store as markdown/JSON
- Not a copilot, not interactive, not real-time

### v2.0 — Ops & Reports

- Pipeline health dashboard data generation
- Anomaly summaries: data quality issues, ingestion failures, unexpected patterns
- 90% Jinja2 templates + SQLite queries, 10% LLM summary
- Output: markdown files, JSON for frontend consumption

### v2.5 — Domain Tuning (LoRA)

- Fine-tune base model on Avenora-specific data:
  - Pick explanations (model_prob + features → rationale)
  - Audit summaries (paper_bets performance → analysis)
  - Domain terminology (EV, CLV, devig, Kelly, Brier)
- Training data: generated from historical picks + synthetic examples
- **Requires GPU** — Google Colab T4 (free) or RunPod A40 ($0.20/hr)
- QLoRA on 3B: ~2-3 hours on T4 with 5K examples
- Merge adapter back into GGUF for local inference

---

## Hardware evaluation

### Current development machine

**HP ProBook x360 435 G8**: Ryzen 7 Pro 5850U (8C/16T Zen 3), 16GB DDR4 3200, no dedicated GPU, WSL2.

### Inference benchmarks (estimated, llama.cpp on Zen 3 8C)

| Model | RAM | tok/s | 150-token response | Verdict |
|---|---|---|---|---|
| Qwen2.5-1.5B Q4_K_M | ~1.2GB | 25-35 | 4-6s | Fast but too weak |
| **Qwen2.5-3B Q4_K_M** | **~2.2GB** | **12-18** | **8-12s** | **Sweet spot** |
| Qwen2.5-7B Q4_K_M | ~4.5GB | 6-10 | 15-25s | Batch viable, interactive slow |
| Qwen2.5-14B Q4_K_M | ~9GB | 2-4 | 40-75s | Too slow, RAM tight |

### RAM budget

```
Total:                      16 GB
WSL2 overhead:              -2 GB
Backend (FastAPI + SQLite):  -0.7 GB
Available for model:        ~13 GB
Recommended model (3B Q4):  -2.2 GB
Remaining headroom:         ~10.8 GB  (comfortable)
```

### What works on this hardware

| Capability | Status | Notes |
|---|---|---|
| v0.1 Provider (3B) | Works | 8-12s per fixture, acceptable |
| v0.2 Metrics | Works | Just logging |
| v0.3 Evidence Store | Works | SQLite + HTTP fetchers, no GPU needed |
| v1.0 Scout | Works | Async fetchers, 8 cores handle concurrency |
| v1.1 Gemini replacement | Marginal | 3B + evidence might match Gemini quality |
| v1.5 Analyst batch | Works | 3-5 min for daily report with 3B |
| v2.0 Ops batch | Works | Mostly templates |
| v2.5 LoRA | **Not viable locally** | Requires GPU (Colab T4 free, or cloud) |

### Hardware for full vision (no compromises)

| Component | Minimum | Notes |
|---|---|---|
| CPU | 6C/12T modern (Ryzen 5 5600+) | Already met by current hardware |
| RAM | 32GB | For 7B comfortable + services |
| GPU | RTX 3060 12GB | 7B at ~30 tok/s, interactive viable |
| For LoRA | RTX 3090 24GB or cloud | QLoRA on 7B |

---

## Decisions already made

| Decision | Date | Rationale |
|---|---|---|
| Merv v0.1 merged as opt-in provider | 2026-03-28 | Zero blast radius, graceful degradation, zero cost when disabled |
| Gemini stays as default provider | 2026-03-28 | Web search grounding provides genuinely new information that local LLM cannot |
| Gemini Flash free tier is acceptable | 2026-03-28 | 1,500 req/day free, satisfies "zero paid dependencies" constraint |
| Provider pattern (Protocol + dispatcher) | 2026-03-28 | Clean abstraction, future providers slot in without touching orchestrator |
| `llama-cpp-python` not in base `requirements.txt` | 2026-03-28 | Optional dependency, isolated in `requirements-merv.txt` |
| Recommended model: Qwen2.5-3B-Instruct Q4_K_M | 2026-03-28 | Best throughput/quality ratio for Zen 3 mobile without GPU |
| Evolution paused pending hardware/priority | 2026-03-28 | Current hardware limits ROI of further investment; Evidence Store is the real value unlock but lower priority than paper bet accumulation |
| LoRA always cloud-based | 2026-03-28 | No local GPU, no viable path. Colab T4 (free) or RunPod for training, merge to GGUF for inference |
| Analyst/Ops are batch, never interactive | 2026-03-28 | Latency on current hardware (8-12s for 3B) precludes real-time copilot UX |
| Evidence Store > better model | 2026-03-28 | A 3B with good curated data beats a 14B reasoning over nothing new |

## Open decisions

| Decision | Context | When to decide |
|---|---|---|
| Which free injury/suspension API to use | Transfermarkt-API, API-Football injuries endpoint (already paid), or RSS scraping | When starting v0.3 |
| Evidence Store schema design | `evidence_facts` table structure, TTL policy, deduplication strategy | When starting v0.3 |
| RAG vs direct prompt injection for evidence | RAG adds complexity (embeddings, vector store); direct injection may suffice for <20 facts per fixture | When evidence volume is known |
| When to drop Gemini as primary | Requires v0.2 metrics showing local + evidence >= Gemini quality | After v1.1 validation |
| 3B vs 7B for production | 3B is faster (12-18 vs 6-10 tok/s) but 7B reasons better. Depends on whether context tasks need deeper reasoning | After v0.2 quality comparison |
| Frontend integration points | Where in the UI does Merv output appear? Picks Terminal side panel? Performance Lab? New page? | When starting v1.5+ |
| LoRA training data curation | What constitutes good training examples for football/betting domain tuning? | When starting v2.5 |

---

## How to resume this work

### Prerequisites

1. Read this document end-to-end
2. Read `backend/agents/context_agent.py` (dispatcher logic)
3. Read `backend/agents/merv_local_provider.py` (current implementation)
4. Read `tests/test_merv_local_provider_unit.py` (expected behavior)
5. Run: `.venv/bin/python -m pytest tests/test_merv_local_provider_unit.py tests/test_agents_context_unit.py -q` to confirm everything still passes

### Verify current state

```bash
# Tests pass
.venv/bin/python -m pytest tests/test_merv_local_provider_unit.py -q
.venv/bin/python -m pytest tests/test_agents_context_unit.py -q

# Files exist
ls backend/agents/merv_local_provider.py
ls backend/agents/context_provider.py
ls backend/agents/context_utils.py
ls requirements-merv.txt

# Env vars documented
grep -A5 "MERV" .env.example
```

### Next concrete step

**Start with v0.2** (metrics). This is the lowest-effort, highest-information step:

1. Add a `merv_context_log` SQLite table:
   ```sql
   CREATE TABLE IF NOT EXISTS merv_context_log (
       id INTEGER PRIMARY KEY,
       fixture_id INTEGER,
       provider TEXT,           -- 'gemini' or 'local'
       adjustment REAL,
       confidence REAL,
       latency_ms INTEGER,
       rationale TEXT,
       created_at TEXT DEFAULT (datetime('now'))
   );
   ```

2. Log every `ContextInsight` produced by either provider (in `orchestrator.py`, after the context call)

3. After 50+ logged insights, analyze:
   - Distribution of adjustments (are they meaningful or clustered at 0.0?)
   - Latency (is the local provider within budget?)
   - Abstention rate (how often does the model return 0.0?)
   - Quality comparison if both providers ran on same fixture

4. Use this data to decide whether to invest in v0.3 (Evidence Store) or deprioritize Merv further.

### If hardware changes

If a GPU becomes available (RTX 3060+):
- Jump to 7B model immediately
- v1.5 Analyst becomes interactive (3-5s latency)
- LoRA fine-tuning becomes viable locally
- Re-evaluate the full roadmap from v1.0 onward

### If priorities change

The most impactful next step regardless of hardware is the **Evidence Store (v0.3)**. It doesn't require LLM inference — it's SQLite tables + HTTP fetchers. The evidence improves both Gemini and local providers. If context quality becomes a priority before hardware improves, start there.

### Files to never modify without reading this doc first

- `backend/agents/orchestrator.py` — the `CONTEXT_ADJ_HARD_CAP` lives here
- `backend/agents/context_agent.py` — the dispatcher that routes to providers
- `backend/agents/schemas.py` — `ContextInsight` contract that both providers must satisfy

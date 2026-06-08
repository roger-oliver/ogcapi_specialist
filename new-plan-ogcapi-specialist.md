# OGC API Features Natural Language Specialist — Implementation Plan

## Overview

Build a specialized assistant that interprets natural language text and builds OGC API Features service requests. The assistant outputs standardized URIs that any web application can use to display features on a map.

---

## Analysis: Current State vs. Requirements

Your existing `ogc_agent.py` is **already 80% complete** for what you need.

| Your Requirement | Current Implementation | Gap |
|------------------|------------------------|-----|
| Receive base URL, get landing page | ✅ `get_landing_page` | None |
| List all collections | ✅ `list_collections` (with pagination) | None |
| Inform if queryable | ✅ `get_conformance` + `get_queryables` | Needs explicit "is queryable" flag per collection |
| Return main properties in items | ✅ `get_queryables` + `get_examples` | Need property summary endpoint |
| Filter via key/value (comparison clauses) | ⚠️ Only CQL2 + bbox/datetime | **Missing**: Simple `property=value` query params |
| Filter via CQL2 | ✅ `validate_cql2` + `query_items` | None |
| Return filter capabilities | ✅ Conformance + queryables | Need consolidated "capabilities" response |
| Return real features | ✅ `query_items` + `summarize_items` | None |
| Return URI for web app | ✅ `build_request` | Need standardized output format |
| Standalone local testing | ✅ CLI agent loop | Need API server mode |
| Web app integration | ❌ | **Missing**: REST API, async support |
| Small model support | ✅ Uses qwen2.5:7b | Need benchmarking/guidance |

---

## Target Environment

- **Deployment**: Local GPU (NVIDIA) — can run qwen2.5:7b or larger
- **Web Framework**: Framework-agnostic — build REST API first, then SDKs
- **Priority**: Natural language primary — NLU is the core interface

---

## Architecture: Three-Layer Design

```
┌──────────────────────────────────────────────────────────────────────┐
│                      WEB APPLICATION LAYER                           │
│   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐            │
│   │  Map Viewer  │   │  Chat UI     │   │  Query       │            │
│   │  (Leaflet/   │   │  (Natural    │   │  Builder     │            │
│   │   MapLibre)  │   │   Language)  │   │  (Visual)    │            │
│   └──────┬───────┘   └──────┬───────┘   └──────┬───────┘            │
└──────────┼──────────────────┼──────────────────┼─────────────────────┘
           │                  │                  │
           ▼                  ▼                  ▼
┌──────────────────────────────────────────────────────────────────────┐
│                     API GATEWAY LAYER (FastAPI)                      │
│   ┌────────────────────────────────────────────────────────────┐     │
│   │  /api/v1/ogc/specialist                                     │     │
│   │  ├── POST /interpret    — Natural language → OGC request   │     │
│   │  ├── POST /build-url    — Parameters → validated URL       │     │
│   │  ├── GET  /capabilities — Server capabilities summary      │     │
│   │  ├── GET  /collections  — List all collections             │     │
│   │  ├── GET  /collections/{id}/properties  — Property summary │     │
│   │  ├── GET  /collections/{id}/queryables  — Filterable props │     │
│   │  ├── POST /collections/{id}/query       — Execute query    │     │
│   │  └── GET  /health       — Health check                     │     │
│   └────────────────────────────────────────────────────────────┘     │
└───────────────────────────────────┬──────────────────────────────────┘
                                    │
                                    ▼
┌──────────────────────────────────────────────────────────────────────┐
│                     CORE ENGINE LAYER (Enhanced)                      │
│   ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐  │
│   │  OGC Client      │  │  NLU Processor   │  │  Session Cache   │  │
│   │  (Enhanced)      │  │  (LLM + Tools)   │  │  (Redis/In-mem)  │  │
│   └──────────────────┘  └──────────────────┘  └──────────────────┘  │
└──────────────────────────────────────────────────────────────────────┘
```

---

## Key Technical Decisions

### 1. Simple Filter Implementation (Key/Value)

Add `simple_filters: Dict[str, str]` parameter to `build_request()` and `query_items()` — translates to `?name=Amsterdam&type=lake` query params on the OGC API Features items endpoint.

```python
def build_request(
    self,
    base_url: str,
    collection_id: str,
    simple_filters: Optional[Dict[str, str]] = None,  # NEW
    # ... existing params
):
    if simple_filters:
        for k, v in simple_filters.items():
            params[k] = v
```

### 2. Unified Capabilities Response

Single endpoint returning everything a web app needs to render a map layer picker:

```python
{
    "server": {
        "base_url": "...",
        "title": "...",
        "conformance": [...],
        "cql2_supported": true/false,
        "bbox_supported": true/false,
        "datetime_supported": true/false
    },
    "collections": [
        {
            "id": "lakes",
            "title": "Lakes",
            "description": "...",
            "queryable": true/false,
            "properties": ["name", "type", "area", "geometry"],
            "geometry_type": "Polygon",
            "crs": "EPSG:4326",
            "extent": {"spatial": {...}, "temporal": {...}},
            "links": {"items": "...", "queryables": "..."}
        }
    ]
}
```

### 3. Standardized URI Output Format

For web app consumption, `build_request` returns:

```python
{
    "request_uri": "https://.../collections/lakes/items?name=Amsterdam&limit=50",
    "method": "GET",
    "headers": {"Accept": "application/geo+json"},
    "parameters": {"name": "Amsterdam", "limit": 50},
    "collection": "lakes",
    "estimated_features": 150,
    "supports_pagination": true,
    "explanation": "Text explaining what this query does"
}
```

### 4. NLU System Prompt (Optimized for qwen2.5:7b)

```python
NLU_SYSTEM_PROMPT = """
You are an OGC API Features query interpreter. Convert natural language to structured query parameters.

OUTPUT FORMAT (JSON only):
{
  "intent": "query|discover|explain",
  "collection_id": "string|null",
  "simple_filters": {"property": "value"},
  "cql2_filter": "string|null",
  "bbox": "minx,miny,maxx,maxy|null",
  "datetime": "interval|null",
  "limit": 10,
  "properties": "prop1,prop2|null",
  "explanation": "Human-readable summary of what will be queried"
}
"""
```

---

## Small Model Viability

| Model | Size | VRAM (4-bit) | Tool Use | Recommendation |
|-------|------|--------------|----------|----------------|
| **qwen2.5:3b** | 3B | ~2.5 GB | ✅ Basic | Good for CPU-only fallback |
| **qwen2.5:7b** | 7B | ~5 GB | ✅✅ Excellent | **Current — Best balance** |
| **llama3.2:3b** | 3.2B | ~2.5 GB | ✅ Good | Alternative small model |
| **phi3:3.8b** | 3.8B | ~3 GB | ✅ Strong reasoning | Good alternative |
| **gemma2:2b** | 2B | ~1.5 GB | ⚠️ Limited | Not recommended |

**Recommendation**: Keep **qwen2.5:7b** as primary (you have GPU). Create benchmark suite to validate accuracy before deploying smaller models.

---

## Phased Implementation Roadmap

### Phase 1: Core Engine Enhancements (Week 1)
**Goal**: Extracted, testable engine with all missing features.

| Task | File | Description |
|------|------|-------------|
| 1.1 | `ogc_engine.py` | Extract core logic from `ogc_agent.py` into reusable `OgcApiEngine` class |
| 1.2 | `ogc_engine.py` | Add `simple_filters: Dict[str, str]` to `build_request()` / `query_items()` |
| 1.3 | `ogc_engine.py` | Add `get_capabilities(base_url)` → unified server + collections response |
| 1.4 | `ogc_engine.py` | Add `get_collection_properties(base_url, id)` → property summary with types |
| 1.5 | `ogc_engine.py` | Standardize `build_request()` output format |
| 1.6 | `cli_test.py` | CLI script to test engine without LLM (direct function calls) |

**Deliverable**: `python cli_test.py --url https://demo.pygeoapi.io/master --query "lakes in Netherlands"`

### Phase 2: FastAPI Server (Week 2)
**Goal**: REST API ready for web app consumption.

| Task | File | Description |
|------|------|-------------|
| 2.1 | `api_server.py` | FastAPI app with lifespan management (Ollama connection pool) |
| 2.2 | `api_server.py` | Pydantic models for all request/response schemas |
| 2.3 | `api_server.py` | `POST /interpret` — NL text → structured params (uses LLM) |
| 2.4 | `api_server.py` | `POST /build-url` — Validated params → standardized URI |
| 2.5 | `api_server.py` | `GET /capabilities` — One-call server summary |
| 2.6 | `api_server.py` | `GET /collections` — List with `queryable: true/false` |
| 2.7 | `api_server.py` | `POST /collections/{id}/query` — Execute query, return GeoJSON |
| 2.8 | `api_server.py` | Session management via `session_id` header |
| 2.9 | `docker-compose.yml` | Add `api` service alongside `ollama` |

**Deliverable**: `curl localhost:8000/docs` → Interactive API documentation

### Phase 3: Natural Language Understanding (Week 3)
**Goal**: High-accuracy NL → structured query parsing.

| Task | File | Description |
|------|------|-------------|
| 3.1 | `nlu_processor.py` | Dedicated NLU class with refined system prompt |
| 3.2 | `nlu_processor.py` | Few-shot examples for discovery, filtering, spatial, temporal queries |
| 3.3 | `nlu_processor.py` | Intent classification: `discover`, `query`, `explain` |
| 3.4 | `nlu_processor.py` | Structured output parsing with validation |
| 3.5 | `nlu_processor.py` | Ambiguity handling: ask clarifying questions via API |
| 3.6 | `test_nlu.py` | Benchmark suite: 30 test queries → accuracy metrics |

**NL Patterns to Support**:
- "Show me [collection] where [property] = [value]"
- "Find [collection] near [place] within [distance]"
- "Get [collection] from [date] to [date]"
- "What collections have [property]?"
- "List all features in [collection]"

### Phase 4: Client SDK & Example Apps (Week 4)
**Goal**: Framework-agnostic SDKs for web integration.

| Task | File | Description |
|------|------|-------------|
| 4.1 | `sdk/typescript/` | TypeScript client with typed responses |
| 4.2 | `sdk/python/` | Python client for backend integration |
| 4.3 | `examples/vanilla-js/` | Minimal HTML/JS + Leaflet map demo |
| 4.4 | `examples/react/` | React + MapLibre GL components |
| 4.5 | `examples/vue/` | Vue 3 + Leaflet components |

**Core SDK Interface**:
```typescript
interface OgcSpecialistClient {
  interpret(text: string, baseUrl: string): Promise<InterpretResult>;
  buildUrl(params: BuildUrlParams): Promise<UrlResult>;
  getCapabilities(baseUrl: string): Promise<Capabilities>;
  query(params: QueryParams): Promise<FeatureCollection>;
}
```

### Phase 5: Production Hardening (Week 5-6)
**Goal**: Production-ready reliability and monitoring.

| Task | Description |
|------|-------------|
| 5.1 | Redis session cache (replace in-memory) |
| 5.2 | Request queuing for LLM (prevent overload) |
| 5.3 | Prometheus metrics (`/metrics`) |
| 5.4 | Structured JSON logging |
| 5.5 | Rate limiting per session/IP |
| 5.6 | Health checks (`/health`, `/ready`) |
| 5.7 | Docker multi-stage build optimization |

---

## Quick Start (After Implementation)

```bash
# 1. Start services
docker-compose up -d ollama api

# 2. Pull model (one-time, ~4.4 GB)
docker-compose exec ollama ollama pull qwen2.5:7b

# 3. Test NL interpretation
curl -X POST localhost:8000/api/v1/interpret \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Show me lakes in Netherlands",
    "base_url": "https://demo.pygeoapi.io/master"
  }'

# 4. Use returned URI in any web app
# Response includes: request_uri, method, headers, explanation
```

---

## File Structure (After Phase 2)

```
ogcapi_specialist/
├── ogc_agent.py          # Original CLI agent (unchanged)
├── ogc_engine.py         # Core reusable engine (extracted from ogc_agent.py)
├── api_server.py         # FastAPI server
├── nlu_processor.py      # Natural language → structured query
├── cli_test.py           # CLI for testing engine directly
├── test_nlu.py           # NLU benchmark suite
├── sdk/
│   ├── typescript/       # TypeScript client
│   └── python/           # Python client
├── examples/
│   ├── vanilla-js/       # Minimal Leaflet demo
│   ├── react/            # React + MapLibre demo
│   └── vue/              # Vue 3 + Leaflet demo
├── requirements.txt      # Python dependencies
├── docker-compose.yaml   # Services: ollama, api, agent
├── Dockerfile.agent      # CLI agent image
├── Dockerfile.api        # API server image
└── readme.md            # Documentation
```

---

## Validation Matrix

| Requirement | Phase | Verification |
|-------------|-------|-------------|
| Base URL → landing page | 1 | `cli_test.py --landing https://...` |
| List collections | 1 | `cli_test.py --collections https://...` |
| Queryable flag per collection | 1 | Capabilities response includes `queryable` |
| Property summary | 1 | `cli_test.py --properties https://... lakes` |
| Simple key/value filters | 1 | `cli_test.py --simple-filters "country=Netherlands"` |
| CQL2 filter support | 1 | `cli_test.py --cql2 "name='Amsterdam'"` |
| URI output for web apps | 2 | `POST /build-url` returns `request_uri` |
| NL interpretation | 3 | 30-query benchmark ≥ 85% accuracy |
| Web app integration | 4 | Example app loads features on map |

---

## Progress Tracking ✅

### Phase 1: Core Engine Enhancements ✅ COMPLETED
- [x] 1.1 Extract `OgcApiEngine` class → `ogc_engine.py`
- [x] 1.2 Add `simple_filters` support (key/value query params)
- [x] 1.3 Add `get_capabilities()` unified endpoint
- [x] 1.4 Add `get_collection_properties()` property summary
- [x] 1.5 Standardize URI output format (request_uri, method, headers, params)
- [x] 1.6 Create `cli_test.py` for engine testing
- **Verified**: `python cli_test.py --url https://demo.pygeoapi.io/master --capabilities` → 17 collections, fully working

### Phase 2: FastAPI Server ✅ COMPLETED
- [x] 2.1 FastAPI app setup with lifespan management
- [x] 2.2 Pydantic models (InterpretRequest, BuildUrlRequest, CapabilitiesResponse, etc.)
- [x] 2.3 `POST /interpret` via nlu_processor
- [x] 2.4 `POST /build-url` with validation
- [x] 2.5 `GET /capabilities` unified endpoint
- [x] 2.6 `GET /collections` list
- [x] 2.7 `POST /collections/{id}/query` execute → GeoJSON
- [x] 2.8 Session management via session_id
- [x] 2.9 Docker Compose with `api` service
- **Verified**: 13 routes registered, health check OK, all endpoints tested live

### Phase 3: Natural Language Understanding ✅ COMPLETED
- [x] 3.1 NLU processor class (`nlu_processor.py`)
- [x] 3.2 Few-shot examples (discover, query, explain, spatial, temporal)
- [x] 3.3 Intent classification (query, discover, explain)
- [x] 3.4 Structured output parsing with JSON extraction
- [x] 3.5 Ambiguity handling with engine context enrichment
- [ ] 3.6 Benchmark suite → **Next priority**

### Phase 4: Client SDK & Examples ⏳ PENDING
- [ ] 4.1 TypeScript SDK
- [ ] 4.2 Python SDK
- [ ] 4.3 Vanilla JS + Leaflet example
- [ ] 4.4 React + MapLibre example
- [ ] 4.5 Vue 3 + Leaflet example

### Phase 5: Production Hardening ⏳ PENDING
- [ ] 5.1 Redis caching
- [ ] 5.2 Request queuing
- [ ] 5.3 Prometheus metrics
- [ ] 5.4 Structured JSON logging
- [ ] 5.5 Rate limiting
- [ ] 5.6 Health checks ✅ (built-in)
- [ ] 5.7 Docker optimization

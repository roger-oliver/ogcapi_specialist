# Version 6: Interactive Conversational Agent for OGC API Features

## Overview

Transform the OGC API Features Specialist from a collection of single-shot endpoints into an **interactive conversational agent** that guides users through discovery, query building, and execution — all via natural language.

### Key Objectives

1. **Generic** — Works with ANY OGC API Features service worldwide, not tied to any specific one
2. **Interactive** — Multi-turn conversation that asks for missing information at each step
3. **Auth-aware** — Automatically detects authentication requirements and asks for credentials
4. **Request-transparent** — Always returns the actual HTTP request used

---

## Conversational Flow

```
User: "Show me castles in Gelderland"
  ↓
System: "I'd like to help you query an OGC API Features service. 
         What is the base URL of the service?"
  ↓
User: "https://demo.pygeoapi.io/master"
  ↓
System: [Detects: no auth needed]
         [Fetches landing page, discovers 17 collections]
         "Connected to 'pygeoapi Demo Server'. 
          I found 17 collections. Based on your interest in castles, 
          I recommend 'dutch_castles'. Would you like to query this 
          collection, or see all available collections?"
  ↓
User: "dutch_castles"
  ↓
System: [Fetches queryables for dutch_castles] 
         "The 'dutch_castles' collection has these queryable properties:
          - provincie (string) e.g., Gelderland, Limburg
          - naam (string)
          - plaats (string)
          - typering (string)
          Would you like to filter by specific properties?"
  ↓
User: "Filter by provincie = Gelderland"
  ↓
System: [Executes query against OGC server] 
         "Here are the results: [GeoJSON features]
          
          Request used:
          GET /collections/dutch_castles/items?provincie=Gelderland&limit=10
          
          Found 23 features, showing 10."
```

---

## State Machine

```
IDLE → NEED_BASE_URL → [detect auth] → NEED_AUTH (if required)
                                      → NEED_COLLECTION (if no auth)
NEED_COLLECTION → NEED_PROPERTIES → READY → COMPLETE
                                           → NEED_COLLECTION (new query)
```

| State | Description | System Action |
|-------|-------------|---------------|
| `IDLE` | Initial state | Extract intent, check for URL |
| `NEED_BASE_URL` | Missing server URL | Ask user for base URL |
| `NEED_AUTH` | Server requires auth | Ask for credentials |
| `NEED_COLLECTION` | Need collection selection | Show collections, suggest best match |
| `NEED_PROPERTIES` | Need filter/property selection | Show queryables, interpret filters |
| `READY` | All info gathered | Execute query |
| `COMPLETE` | Results shown | Handle follow-up questions |

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                    CONVERSATIONAL AGENT LAYER                         │
│   ┌────────────────────────────────────────────────────────────┐     │
│   │  ChatAgent (chat_agent.py)                                  │     │
│   │  ├── State Machine: IDLE → NEED_BASE_URL → NEED_COLLECTION │     │
│   │  │                → NEED_PROPERTIES → READY → COMPLETE      │     │
│   │  ├── Auth Detection: probes server, asks for credentials    │     │
│   │  └── NL Understanding: interprets user messages at each step│     │
│   └────────────────────────────────────────────────────────────┘     │
└───────────────────────────────────┬──────────────────────────────────┘
                                    │
                                    ▼
┌──────────────────────────────────────────────────────────────────────┐
│                     API GATEWAY LAYER (FastAPI)                       │
│   ┌────────────────────────────────────────────────────────────┐     │
│   │  POST /api/v1/chat  — Interactive conversational endpoint   │     │
│   └────────────────────────────────────────────────────────────┘     │
└───────────────────────────────────┬──────────────────────────────────┘
                                    │
                                    ▼
┌──────────────────────────────────────────────────────────────────────┐
│                     CORE ENGINE LAYER (Enhanced)                      │
│   ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐  │
│   │ OgcApiEngine     │  │ AuthManager      │  │ OgcNluInterpreter│  │
│   │ (auth-aware)     │  │ (auth_manager.py)│  │ (enhanced)       │  │
│   └──────────────────┘  └──────────────────┘  └──────────────────┘  │
└──────────────────────────────────────────────────────────────────────┘
```

---

## Authentication Detection Flow

```
1. Fetch landing page (/) without auth
2. If 200 → no auth needed, proceed
3. If 401 → extract WWW-Authenticate header:
   a. "Basic" → basic auth needed
   b. "Bearer" → bearer token needed  
   c. Check response body for API key hints → API key needed
4. If 403 → permission denied, ask user for credentials
5. Store detected auth type in session for subsequent calls
```

---

## File Changes

| File | Action | Description |
|------|--------|-------------|
| `docs/new-plan-version6-interactive-chat.md` | **CREATE** | This plan document |
| `auth_manager.py` | **CREATE** | Auth detection, credential management, request signing |
| `chat_agent.py` | **CREATE** | Conversational state machine, interactive flow |
| `ogc_engine.py` | MODIFY | Add `auth_config` to engine, auth-aware `fetch_json()` |
| `api_server.py` | MODIFY | Add `/chat` endpoint, new Pydantic models |
| `nlu_processor.py` | MODIFY | Add collection suggestion prompt |
| `cli_test.py` | MODIFY | Add `--interactive` mode |
| `Dockerfile.api` | MODIFY | Add `COPY auth_manager.py .` and `COPY chat_agent.py .` |

---

## API Endpoints (After V6)

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/api/v1/chat` | **NEW** — Interactive conversational endpoint |
| `GET` | `/api/v1/health` | Health check |
| `GET` | `/api/v1/capabilities` | Server capabilities (still available) |
| `GET` | `/api/v1/collections` | List collections (still available) |
| `POST` | `/api/v1/interpret` | NL → structured query (still available) |
| `POST` | `/api/v1/collections/{id}/ask` | NL → GeoJSON (still available) |
| `POST` | `/api/v1/build-url` | Build URL (still available) |
| `POST` | `/api/v1/collections/{id}/query` | Execute query (still available) |

**Note:** Existing endpoints are preserved for backward compatibility. The new `/chat` endpoint is the recommended entry point for interactive use.

---

## Implementation Order

1. `auth_manager.py` — Standalone auth module
2. `ogc_engine.py` — Integrate auth into HTTP layer
3. `chat_agent.py` — Conversational state machine
4. `nlu_processor.py` — Update prompts
5. `api_server.py` — Add `/chat` endpoint
6. `cli_test.py` — Add interactive mode
7. `Dockerfile.api` — Add new files

---

## Testing

### Local Testing (no Docker)

```bash
# Start the service
uvicorn api_server:app --host 0.0.0.0 --port 8000 --reload

# Test interactive chat
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Show me castles in Gelderland"}'

# Continue conversation with session_id
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "https://demo.pygeoapi.io/master", "session_id": "abc123"}'
```

### Interactive CLI Mode

```bash
python cli_test.py --interactive
```

---

## Progress Tracking

### Version 6: Interactive Conversational Agent
- [ ] 6.1 Create `auth_manager.py` — Auth detection and management
- [ ] 6.2 Modify `ogc_engine.py` — Auth-aware HTTP layer
- [ ] 6.3 Create `chat_agent.py` — Conversational state machine
- [ ] 6.4 Modify `nlu_processor.py` — Add collection suggestion prompt
- [ ] 6.5 Modify `api_server.py` — Add `/chat` endpoint
- [ ] 6.6 Modify `cli_test.py` — Add interactive mode
- [ ] 6.7 Modify `Dockerfile.api` — Add new files
- [ ] 6.8 Test locally with uvicorn

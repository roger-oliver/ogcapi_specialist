# OGC API Features Specialist

An **intelligent NL-to-OGCAPI** bridge. Speak natural language, get GeoJSON features from any OGC API Features service.

```
User: "show me items from dutch_castles where provincie = Gelderland"
  ↓
[OgcNluInterpreter]
  ├── detect_collection() → "dutch_castles"
  └── interpret_for_collection() → {simple_filters: {provincie: "Gelderland"}}
  ↓
GET /collections/dutch_castles/items?provincie=Gelderland&limit=10
  ↓
GeoJSON FeatureCollection + explanation + metadata
```

---

## Architecture (V5)

```
┌──────────────┐     ┌───────────────────┐     ┌─────────────────────┐
│   curl /     │────▶│   FastAPI Server  │────▶│   OgcNluInterpreter │
│   Web App    │     │   (api_server.py) │     │   (nlu_processor.py)│
└──────────────┘     └───────────────────┘     └─────────────────────┘
                           │                           │
                           ▼                           ▼
                    ┌──────────────┐           ┌──────────────┐
                    │ OgcApiEngine │           │   Ollama     │
                    │(ogc_engine.py)│          │  (qwen2.5:7b)│
                    └──────┬───────┘           └──────────────┘
                           │
                           ▼
                    ┌─────────────────────┐
                    │ OGC API Features    │
                    │ Server (remote)     │
                    └─────────────────────┘
```

### Two-Pass NLU Flow

1. **Pass 1 — `detect_collection()`**: Sends the user's text + available collections to the LLM. The LLM identifies which collection the user wants.

2. **Pass 2 — `interpret_for_collection()`**: Fetches the real JSON Schema from the OGC server's `/queryables` endpoint. Builds a prompt with actual property names, types, and examples. The LLM extracts structured query parameters.

---

## Preconditions

### Hardware
| Component | Minimum | Recommended |
|-----------|---------|-------------|
| RAM | 8 GB | 32 GB |
| GPU | NVIDIA with 8 GB VRAM | NVIDIA RTX 3060+ (12 GB) |
| Disk | 10 GB free | 20 GB free |
| CPU | 4 cores | 8 cores |

### Software
| Dependency | Version | Purpose |
|------------|---------|---------|
| Python | 3.11+ | Runtime |
| Docker | 24+ | Containerized deployment |
| Docker Compose | 2.24+ | Multi-service orchestration |
| Ollama | 0.3+ | Local LLM inference |
| NVIDIA Container Toolkit | (optional) | GPU acceleration in Docker |

### Languages & Frameworks
- **Python 3.11+** — backend runtime
- **FastAPI** — REST API framework
- **Pydantic v2** — request/response models
- **Ollama** — local LLM inference (qwen2.5:7b)
- **Docker** — containerized deployment

---

## Installation

### Ubuntu / Debian

```bash
# Python + pip
sudo apt update && sudo apt install -y python3 python3-pip python3-venv

# Docker
sudo apt install -y docker.io docker-compose-v2
sudo systemctl enable --now docker

# NVIDIA Container Toolkit (optional, for GPU)
#   check: https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html
sudo apt-get update && sudo apt-get install -y --no-install-recommends \
   ca-certificates \
   curl \
   gnupg2
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg \
  && curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
    sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | \
    sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update
export NVIDIA_CONTAINER_TOOLKIT_VERSION=1.19.1-1
  sudo apt-get install -y \
      nvidia-container-toolkit=${NVIDIA_CONTAINER_TOOLKIT_VERSION} \
      nvidia-container-toolkit-base=${NVIDIA_CONTAINER_TOOLKIT_VERSION} \
      libnvidia-container-tools=${NVIDIA_CONTAINER_TOOLKIT_VERSION} \
      libnvidia-container1=${NVIDIA_CONTAINER_TOOLKIT_VERSION}
sudo systemctl restart docker.service

# Ollama (bare metal)
curl -fsSL https://ollama.com/install.sh | sh
```

### Arch Linux

```bash
# Python
sudo pacman -S python python-pip

# Docker
sudo pacman -S docker docker-compose
sudo systemctl enable --now docker
sudo usermod -aG docker $USER  # log out and back in

# NVIDIA (optional)
sudo pacman -S nvidia-container-toolkit
sudo systemctl restart docker

# Ollama (bare metal)
sudo pacman -S ollama
sudo systemctl enable --now ollama
```

### Python Dependencies

```bash
pip install ollama requests fastapi uvicorn pydantic httpx
```

---

## Running Locally

### Option 1: Docker Compose (recommended)

```bash
# 1. Start services
docker compose up -d

# 2. Pull the LLM model (first time only)
docker compose exec ollama ollama pull qwen2.5:7b

# 3. Verify
curl http://localhost:8000/api/v1/health
```

### Option 2: Bare Metal (faster for development)

**Terminal 1 — Ollama:**
```bash
ollama serve
```

**Terminal 2 — Pull model:**
```bash
ollama pull qwen2.5:7b
```

**Terminal 3 — API Server:**
```bash
uvicorn api_server:app --host 0.0.0.0 --port 8000 --reload
```

### Verify It's Running

```bash
curl http://localhost:8000/api/v1/health
# {"status":"ok","version":"1.0.0","active_sessions":0}
```

---

## Real Examples

All examples use the public demo server at `https://demo.pygeoapi.io/master`.

### 1. Explore Server Capabilities

```bash
curl -X 'GET' \
  'http://localhost:8000/api/v1/capabilities?base_url=https%3A%2F%2Fdemo.pygeoapi.io%2Fmaster' \
  -H 'accept: application/json'
```
Returns: server title, description, conformance classes, CQL2/bbox/datetime support, and all collections.

### 2. List Collections

```bash
curl -X 'GET' \
  'http://localhost:8000/api/v1/collections?base_url=https%3A%2F%2Fdemo.pygeoapi.io%2Fmaster' \
  -H 'accept: application/json'
```

### 3. Get Queryable Properties for a Collection

```bash
curl -X 'GET' \
  'http://localhost:8000/api/v1/collections/dutch_castles/queryables?base_url=https%3A%2F%2Fdemo.pygeoapi.io%2Fmaster' \
  -H 'accept: application/json'
```
Returns JSON Schema showing all filterable properties: `provincie`, `naam`, `plaats`, `typering`, etc.

### 4. Get Collection Properties (summary)

```bash
curl -X 'GET' \
  'http://localhost:8000/api/v1/collections/dutch_castles/properties?base_url=https%3A%2F%2Fdemo.pygeoapi.io%2Fmaster' \
  -H 'accept: application/json'
```

### 5. Natural Language → Structured Query

```bash
curl -X 'POST' \
  'http://localhost:8000/api/v1/interpret' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -d '{
    "text": "show me items from dutch_castles where provincie = Gelderland",
    "base_url": "https://demo.pygeoapi.io/master"
  }'
```

**Response** (abbreviated):
```json
{
  "intent": "query",
  "collection_id": "dutch_castles",
  "explanation": "Filtering castles in the Gelderland province.",
  "structured_query": {
    "collection_id": "dutch_castles",
    "simple_filters": {"provincie": "Gelderland"},
    "limit": 10
  }
}
```

### 6. NL → GeoJSON (one-step, /ask)

```bash
curl -X 'POST' \
  'http://localhost:8000/api/v1/collections/lakes/ask' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -d '{
    "text": "show me where name = Netherlands",
    "base_url": "https://demo.pygeoapi.io/master"
  }'
```

**Response** includes:
- `features` — GeoJSON FeatureCollection
- `numberMatched` / `numberReturned` — result counts
- `request_url` — the actual OGC API request made
- `query_used` — what params were extracted from NL
- `explanation` — human-readable what was queried
- `queryables_used` — the properties available for this collection
- `server_capabilities` — CQL2/bbox/datetime support

### 7. Ambiguous Query → Clarification

```bash
curl -X 'POST' \
  'http://localhost:8000/api/v1/collections/lakes/ask' \
  -H 'accept: application/json' \
  -H 'Content-Type: application/json' \
  -d '{
    "text": "show me the large ones",
    "base_url": "https://demo.pygeoapi.io/master"
  }'
```

Returns a `needs_clarification` response with `clarifying_question` and `suggested_queries`.

### 8. Error When Ollama Is Down

If Ollama is not running:
```bash
curl -X 'POST' \
  'http://localhost:8000/api/v1/interpret' \
  -H 'Content-Type: application/json' \
  -d '{"text": "show me lakes", "base_url": "https://demo.pygeoapi.io/master"}'
```

Returns **503 Service Unavailable**:
```json
{
  "detail": "Ollama is not running or unreachable (localhost:11434). Start with: ollama serve"
}
```

---

## API Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/api/v1/health` | Health check |
| `GET` | `/api/v1/capabilities?base_url=...` | Server capabilities |
| `GET` | `/api/v1/collections?base_url=...` | List all collections |
| `GET` | `/api/v1/collections/{id}/queryables?base_url=...` | JSON Schema for filtering |
| `GET` | `/api/v1/collections/{id}/properties?base_url=...` | Collection summary properties |
| `POST` | `/api/v1/build-url` | Build query URL without executing |
| `POST` | `/api/v1/collections/{id}/query` | Execute a structured query |
| `POST` | `/api/v1/interpret` | **NL → structured params** (two-pass, auto-detect collection) |
| `POST` | `/api/v1/collections/{id}/ask` | **NL → GeoJSON** (one-pass, known collection) |
| `GET` | `/api/v1/docs` | Interactive Swagger UI |

Interactive API docs at [http://localhost:8000/docs](http://localhost:8000/docs).

---

## What's Next (Roadmap)

This is **just the beginning**. The project will evolve to support:

### Phase 1 — Authentication (In Progress)
- **Basic Authentication** — OGC servers behind HTTP Basic Auth
- **Bearer Token** — token-based authentication (e.g., Keycloak, Auth0)
- **API Key** — key-based authentication passed as header or query param
- Secure credential storage per session

### Phase 2 — Pure Natural Language
The goal: **inform just the OGC API Features URL and speak naturally**. No structured parameters, no collection IDs.

```bash
# Future — just say what you want:
"what are the capabilities?"
# → formatted response as markdown AND json

"what are the queryable collections?"
# → formatted response as markdown AND json

"list all the collections"
# → formatted response as markdown AND json

"what are the other features around the point 5.0 52.0?"
# → spatial query, formatted response

"show me the castles in Gelderland from the dutch_castles collection"
# → auto-detects collection, extracts filter, returns GeoJSON

"what properties can I filter on in the lakes collection?"
# → returns queryables schema in readable format

"how many lakes are there?"
# → returns numberMatched
```

### Phase 3 — Response Formatting
- **Markdown** responses for human readability in terminals
- **JSON** responses for programmatic consumption
- Toggle between formats via `Accept` header or query parameter

### Phase 4 — Advanced Features
- Multi-collection queries
- Spatial operations (buffer, intersection, within)
- Aggregation (count, group by)
- Export to GeoJSON file download
- Web UI (React/Leaflet map)

---

## Project Structure

```
ogcapi_specialist/
├── api_server.py          # FastAPI REST API (10 endpoints)
├── nlu_processor.py       # OgcNluInterpreter (schema-aware NLU)
├── ogc_engine.py          # OgcApiEngine (OGC API Features client)
├── cli_test.py            # CLI test harness
├── requirements.txt       # Python dependencies
├── docker-compose.yaml    # Docker multi-service setup
├── Dockerfile.api         # API server container
├── Dockerfile.ollama      # Ollama container
├── docs/                  # Architecture plans and design docs
└── README.md              # This file
```

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `"Ollama not available"` | Run `ollama serve` and verify with `curl localhost:11434/api/tags` |
| `"Model not pulled"` | Run `ollama pull qwen2.5:7b` (~4.5 GB download) |
| `Address already in use` | Kill existing process: `fuser -k 8000/tcp` |
| GPU not detected in Docker | Install `nvidia-container-toolkit` and restart Docker |
| Server returns 400 on filter | The OGC server may not support your filter syntax. Use `/queryables` to check |
| `CQL2 not supported` | The server doesn't advertise CQL2 conformance. Use `simple_filters` instead |

"""
api_server.py — FastAPI Gateway for OGC API Features Specialist

Provides a REST API that:
  - Interactive conversational agent (/chat) — guided discovery & querying
  - Interprets natural language → structured OGC API queries (/interpret)
  - Builds validated request URIs for web apps (/build-url)
  - Returns unified server capabilities (/capabilities)
  - Lists collections with queryable flags (/collections)
  - Returns property summaries (/collections/{id}/properties)
  - Executes queries and returns GeoJSON (/collections/{id}/query)

Endpoints:
  POST /api/v1/chat                           Interactive conversational agent (V6)
  POST /api/v1/interpret                      Natural language → structured query
  POST /api/v1/build-url                      Parameters → validated URI
  GET  /api/v1/capabilities                   Unified server capabilities
  GET  /api/v1/collections                    List all collections (+ queryable flags)
  GET  /api/v1/collections/{id}/queryables    Filterable properties
  GET  /api/v1/collections/{id}/properties    Property summary w/ examples
  POST /api/v1/collections/{id}/query         Execute query → GeoJSON
  POST /api/v1/collections/{id}/ask           Natural language → execute → GeoJSON
  GET  /api/v1/health                         Health check
  GET  /                                      Root → API info
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ogc_engine import OgcApiEngine, OgcApiError

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ogc.api_server")

# ---------------------------------------------------------------------------
# In-memory session store (per session_id)
# ---------------------------------------------------------------------------

sessions: Dict[str, OgcApiEngine] = {}


def get_engine(session_id: Optional[str] = None) -> tuple[OgcApiEngine, str]:
    """Get or create an engine instance for a session."""
    sid = session_id or str(uuid.uuid4())
    if sid not in sessions:
        sessions[sid] = OgcApiEngine()
        logger.info(f"Created new session: {sid}")
    return sessions[sid], sid


# ---------------------------------------------------------------------------
# Global chat agent instance (persists sessions across requests)
# ---------------------------------------------------------------------------

from chat_agent import ChatAgent
chat_agent = ChatAgent()


# ---------------------------------------------------------------------------
# App lifespan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("OGC API Features Specialist API starting...")
    yield
    logger.info("OGC API Features Specialist API shutting down.")
    sessions.clear()


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="OGC API Features Natural Language Specialist",
    description="Interpret natural language, build validated OGC API Features request URIs, and "
    "return real GeoJSON features for web application consumption.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# Allow CORS for any web app
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class InterpretRequest(BaseModel):
    """Natural language query to interpret into an OGC API Features request."""

    text: str = Field(..., description="Natural language query (e.g., 'Show me lakes in Netherlands')")
    base_url: str = Field(..., description="Base URL of the OGC API Features server")
    session_id: Optional[str] = Field(None, description="Session ID for caching. Omit to create new.")


class InterpretResponse(BaseModel):
    """Interpreted result with structured params and explanation."""

    intent: str = Field(..., description="Detected intent: query, discover, or explain")
    collection_id: Optional[str] = Field(None, description="Target collection")
    explanation: str = Field(..., description="Human-readable explanation")
    structured_query: "BuildUrlRequest" = Field(..., description="Structured query params")
    session_id: str = Field(..., description="Session ID for subsequent calls")


class BuildUrlRequest(BaseModel):
    """Parameters for building an OGC API Features request URL."""

    base_url: str = Field(..., description="Base URL of the OGC API Features server")
    collection_id: str = Field(..., description="Collection ID to query")
    simple_filters: Optional[Dict[str, str]] = Field(
        None, description="Key/value filters (e.g., {'name': 'Amsterdam'})"
    )
    bbox: Optional[str] = Field(None, description='Spatial extent: "minx,miny,maxx,maxy" in CRS84')
    datetime: Optional[str] = Field(None, description='Temporal extent: "2023-01-01/2023-12-31"')
    filter: Optional[str] = Field(None, description="CQL2 filter expression")
    limit: int = Field(10, description="Maximum features to return (max 1000)", ge=1, le=1000)
    properties: Optional[str] = Field(None, description="Comma-separated property names to include")
    sortby: Optional[str] = Field(None, description="Sort by property name (+/- prefix)")
    session_id: Optional[str] = Field(None, description="Session ID for caching")


class BuildUrlResponse(BaseModel):
    """Standardized URI response for web app consumption."""

    request_uri: str = Field(..., description="Full request URL")
    method: str = Field(..., description="HTTP method")
    headers: Dict[str, str] = Field(..., description="HTTP headers")
    parameters: Dict[str, Any] = Field(..., description="Query parameters")
    collection_id: str = Field(..., description="Collection ID")
    base_url: str = Field(..., description="OGC API Features server base URL")
    cql2_supported: bool = Field(..., description="Whether the server supports CQL2")
    supports_pagination: bool = Field(True, description="Whether pagination is supported")
    limit: int = Field(..., description="Requested limit")
    validation: str = Field(..., description="Validation status: OK or FAILED")


class CapabilitiesResponse(BaseModel):
    """Unified server capabilities for web app layer picker."""

    server: Dict[str, Any] = Field(..., description="Server info and supported features")
    collections: List[Dict[str, Any]] = Field(..., description="Collections with properties and links")
    total_collections: int = Field(..., description="Total number of collections")


class CollectionProperty(BaseModel):
    """A single property definition."""

    name: str
    type: str
    title: str
    description: str
    format: Optional[str] = None
    enum: Optional[List[str]] = None
    nullable: bool = True


class CollectionPropertiesResponse(BaseModel):
    """Detailed property summary for a collection."""

    collection_id: str
    total_properties: int
    properties: List[CollectionProperty]
    example_features: List[Dict[str, Any]]


class QueryRequest(BaseModel):
    """Execute a query on a collection and return GeoJSON features."""

    base_url: str = Field(..., description="Base URL of the OGC API Features server")
    collection_id: str = Field(..., description="Collection ID to query")
    simple_filters: Optional[Dict[str, str]] = Field(
        None, description="Key/value filters (e.g., {'name': 'Amsterdam'})"
    )
    bbox: Optional[str] = Field(None, description='Spatial extent: "minx,miny,maxx,maxy"')
    datetime: Optional[str] = Field(None, description='Temporal extent: "2023-01-01/2023-12-31"')
    filter: Optional[str] = Field(None, description="CQL2 filter expression")
    limit: int = Field(10, description="Maximum features to return", ge=1, le=1000)
    properties: Optional[str] = Field(None, description="Comma-separated property names")
    sortby: Optional[str] = Field(None, description="Sort by property name")
    session_id: Optional[str] = Field(None, description="Session ID for caching")


class HealthResponse(BaseModel):
    """Health check response."""

    status: str = "ok"
    version: str = "1.0.0"
    uptime_seconds: float = 0.0
    active_sessions: int = 0


# ---------------------------------------------------------------------------
# /ask endpoint models (Version 3 — Schema-Aware)
# ---------------------------------------------------------------------------


class AskRequest(BaseModel):
    """Natural language query for a specific collection."""

    text: str = Field(..., description="Natural language query (e.g., 'Show me where name = Netherlands')")
    base_url: str = Field(..., description="Base URL of the OGC API Features server")
    session_id: Optional[str] = Field(None, description="Session ID for caching. Omit to create new.")


class QueryUsed(BaseModel):
    """The structured query parameters that were actually executed."""

    simple_filters: Optional[Dict[str, str]] = Field(None, description="Key/value filters used")
    cql2_filter: Optional[str] = Field(None, description="CQL2 filter expression used")
    filter_lang: Optional[str] = Field(None, description="CQL2 language when cql2_filter is used (e.g., 'cql2-text')")
    bbox: Optional[str] = Field(None, description="Bounding box used")
    datetime: Optional[str] = Field(None, description="Datetime interval used")
    limit: int = Field(10, description="Limit used")
    properties: Optional[str] = Field(None, description="Properties selected")
    sortby: Optional[str] = Field(None, description="Sort order used")


class ServerCapabilities(BaseModel):
    """What the OGC API Features server supports."""

    cql2_supported: bool = Field(False, description="Server supports CQL2 filtering")
    bbox_supported: bool = Field(True, description="Server supports bbox filtering")
    datetime_supported: bool = Field(True, description="Server supports datetime filtering")


class AskSuccessResponse(BaseModel):
    """Successful query result with full metadata — the ONE response for map apps."""

    status: str = "success"
    type: str = "FeatureCollection"
    features: List[Dict[str, Any]] = Field(default_factory=list, description="GeoJSON Feature array")
    numberMatched: Optional[int] = Field(None, description="Total matching features on server")
    numberReturned: int = Field(0, description="Features returned in this response")
    hasMore: bool = Field(False, description="More features available via pagination")
    request_url: str = Field("", description="The exact OGC API Features URI that was executed")
    explanation: str = Field("", description="Human-readable explanation of the query")
    query_used: QueryUsed = Field(default_factory=QueryUsed, description="The structured params that were executed")
    queryables_used: List[str] = Field(default_factory=list, description="All queryable property names for this collection")
    server_capabilities: ServerCapabilities = Field(default_factory=ServerCapabilities, description="Server capabilities")
    session_id: str = Field("", description="Session ID for subsequent calls")


class PropertyInfo(BaseModel):
    """A single queryable property shown during clarification."""

    name: str = Field(..., description="Property name")
    type: str = Field("string", description="Property type")
    examples: Optional[List[str]] = Field(None, description="Example values")


class AskClarificationResponse(BaseModel):
    """Response when the NL query is ambiguous and needs refinement."""

    status: str = "needs_clarification"
    clarifying_question: str = Field("", description="Question to help disambiguate the query")
    suggested_queries: List[str] = Field(default_factory=list, description="Example queries the user could try")
    queryables_available: List[PropertyInfo] = Field(default_factory=list, description="Filterable properties the user can use")
    session_id: str = Field("", description="Session ID for subsequent calls")


# ---------------------------------------------------------------------------
# V6: Interactive conversational agent models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    """Interactive conversational request."""

    message: str = Field(..., description="User message (natural language)")
    session_id: Optional[str] = Field(None, description="Session ID for multi-turn conversation. Omit to start new.")


class ChatResponse(BaseModel):
    """Conversational response with state and results."""

    session_id: str = Field(..., description="Session ID for next message")
    response: str = Field(..., description="Human-readable response from the agent")
    state: str = Field(..., description="Current conversation state (idle, need_base_url, need_collection, etc.)")
    collections: Optional[List[Dict[str, Any]]] = Field(None, description="Available collections (when showing)")
    queryables: Optional[List[str]] = Field(None, description="Queryable property names (when showing)")
    features: Optional[List[Dict[str, Any]]] = Field(None, description="GeoJSON features (when returning results)")
    request_used: Optional[str] = Field(None, description="The actual HTTP request made to the OGC server")
    auth_required: bool = Field(False, description="Whether authentication is required by the target server")
    auth_type: Optional[str] = Field(None, description="Detected authentication type (basic, bearer, apikey)")


# ---------------------------------------------------------------------------
# Startup time for health endpoint
# ---------------------------------------------------------------------------

_start_time = time.time()


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


def _get_engine_from_request(session_id: Optional[str] = None) -> tuple[OgcApiEngine, str]:
    """Get engine from session or create new one."""
    engine, sid = get_engine(session_id)
    return engine, sid


def _ensure_session_ready(engine: OgcApiEngine, base_url: str) -> None:
    """Ensure the engine has landing page and conformance for a base URL."""
    if engine.session.base_url != base_url.rstrip("/"):
        engine.session.clear()
        engine.get_landing_page(base_url)
    if not engine.session.conformance:
        try:
            engine.get_conformance(base_url)
        except Exception:
            pass


def _build_property_info(queryables_data: dict) -> List[PropertyInfo]:
    """Build a list of PropertyInfo from queryables JSON Schema data."""
    schema = queryables_data.get("queryables", queryables_data.get("properties", {}))
    props: List[PropertyInfo] = []
    for prop_name, prop_schema in schema.items():
        if isinstance(prop_schema, dict):
            prop_type = prop_schema.get("type", "string")
            examples = None
            enum_vals = prop_schema.get("enum")
            if enum_vals:
                examples = [str(v) for v in enum_vals[:3]]
            props.append(PropertyInfo(name=prop_name, type=prop_type, examples=examples))
    return props


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/", include_in_schema=False)
async def root():
    return {
        "service": "OGC API Features Natural Language Specialist",
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": {
            "POST /api/v1/chat": "Interactive conversational agent (V6)",
            "POST /api/v1/interpret": "Natural language → structured query",
            "POST /api/v1/build-url": "Parameters → validated URI",
            "GET /api/v1/capabilities": "Unified server capabilities",
            "GET /api/v1/collections": "List all collections",
            "GET /api/v1/collections/{id}/queryables": "Filterable properties",
            "GET /api/v1/collections/{id}/properties": "Property summary w/ examples",
            "POST /api/v1/collections/{id}/query": "Execute query → GeoJSON",
            "POST /api/v1/collections/{id}/ask": "Natural language → execute → GeoJSON (schema-aware)",
            "GET /api/v1/health": "Health check",
        },
    }


@app.get("/api/v1/health", response_model=HealthResponse)
async def health():
    return HealthResponse(
        status="ok",
        version="1.0.0",
        uptime_seconds=time.time() - _start_time,
        active_sessions=len(sessions),
    )


@app.get("/api/v1/capabilities", response_model=CapabilitiesResponse)
async def get_capabilities(
    base_url: str,
    session_id: Optional[str] = None,
):
    """Get unified server capabilities: server info + all collections with queryable properties.

    This is the ONE call a web app needs to render a layer picker.
    """
    engine, sid = _get_engine_from_request(session_id)
    try:
        _ensure_session_ready(engine, base_url)
        result = engine.get_capabilities(base_url)
        result["_session_id"] = sid
        return JSONResponse(content=result)
    except OgcApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    except Exception as e:
        logger.exception("get_capabilities error")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/collections")
async def list_collections(
    base_url: str,
    session_id: Optional[str] = None,
):
    """List all collections with queryable flags and links."""
    engine, sid = _get_engine_from_request(session_id)
    try:
        _ensure_session_ready(engine, base_url)
        result = engine.list_collections(base_url)
        result["_session_id"] = sid
        return JSONResponse(content=result)
    except OgcApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    except Exception as e:
        logger.exception("list_collections error")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/collections/{collection_id}/queryables")
async def get_queryables(
    collection_id: str,
    base_url: str,
    session_id: Optional[str] = None,
):
    """Get filterable (queryable) properties for a collection."""
    engine, sid = _get_engine_from_request(session_id)
    try:
        _ensure_session_ready(engine, base_url)
        result = engine.get_queryables(base_url, collection_id)
        return JSONResponse(content=result)
    except OgcApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    except Exception as e:
        logger.exception("get_queryables error")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/collections/{collection_id}/properties", response_model=CollectionPropertiesResponse)
async def get_collection_properties(
    collection_id: str,
    base_url: str,
    session_id: Optional[str] = None,
):
    """Get detailed property summary for a collection, including types and example values."""
    engine, sid = _get_engine_from_request(session_id)
    try:
        _ensure_session_ready(engine, base_url)
        result = engine.get_collection_properties(base_url, collection_id)
        result["_session_id"] = sid
        return JSONResponse(content=result)
    except OgcApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    except Exception as e:
        logger.exception("get_collection_properties error")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/build-url", response_model=BuildUrlResponse)
async def build_url(request: BuildUrlRequest):
    """Build and validate an OGC API Features request URL without executing it.

    Returns a standardized URI that a web application can use directly
    to fetch GeoJSON features for display on a map.
    """
    engine, sid = _get_engine_from_request(request.session_id)
    try:
        _ensure_session_ready(engine, request.base_url)
        result = engine.build_request(
            base_url=request.base_url,
            collection_id=request.collection_id,
            simple_filters=request.simple_filters,
            bbox=request.bbox,
            datetime=request.datetime,
            filter=request.filter,
            limit=request.limit,
            properties=request.properties,
            sortby=request.sortby,
        )
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        result["_session_id"] = sid
        return JSONResponse(content=result)
    except HTTPException:
        raise
    except OgcApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    except Exception as e:
        logger.exception("build_url error")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/collections/{collection_id}/query")
async def query_collection(collection_id: str, request: QueryRequest):
    """Execute a query on a collection and return real GeoJSON features.

    The response is a GeoJSON FeatureCollection that can be loaded directly
    into any map library (Leaflet, MapLibre, OpenLayers, etc.).
    """
    engine, sid = _get_engine_from_request(request.session_id)
    try:
        _ensure_session_ready(engine, request.base_url)
        result = engine.query_items(
            base_url=request.base_url,
            collection_id=collection_id,
            simple_filters=request.simple_filters,
            bbox=request.bbox,
            datetime=request.datetime,
            filter=request.filter,
            limit=request.limit,
            properties=request.properties,
            sortby=request.sortby,
        )
        result["_session_id"] = sid
        return JSONResponse(content=result)
    except OgcApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    except Exception as e:
        logger.exception("query_collection error")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/interpret", response_model=InterpretResponse)
async def interpret(request: InterpretRequest):
    """Interpret natural language text and return structured OGC API Features query parameters.

    Uses a local LLM (via Ollama) to understand natural language and extract
    structured query parameters (collection, filters, bbox, etc.).
    Returns 503 if Ollama is not available.

    Two-pass approach:
      1. Detect which collection the user is referring to
      2. Schema-aware interpretation using that collection's real property names
    """
    try:
        from nlu_processor import OgcNluInterpreter, OllamaNotAvailable

        engine, sid = _get_engine_from_request(request.session_id)
        _ensure_session_ready(engine, request.base_url)

        interpreter = OgcNluInterpreter()
        result = interpreter.interpret(
            text=request.text,
            base_url=request.base_url,
            engine=engine,
        )

        # Build structured query from result
        structured = BuildUrlRequest(
            base_url=request.base_url,
            collection_id=result.get("collection_id") or "",
            simple_filters=result.get("simple_filters"),
            bbox=result.get("bbox"),
            datetime=result.get("datetime"),
            filter=result.get("cql2_filter"),
            limit=result.get("limit", 10),
            properties=result.get("properties"),
            session_id=sid,
        )

        return InterpretResponse(
            intent=result.get("intent", "query"),
            collection_id=result.get("collection_id"),
            explanation=result.get("explanation", ""),
            structured_query=structured,
            session_id=sid,
        )
    except OllamaNotAvailable as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("interpret error")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Version 3: /ask endpoint — Schema-Aware Natural Language → GeoJSON
# ---------------------------------------------------------------------------


@app.post("/api/v1/collections/{collection_id}/ask")
async def ask_collection(collection_id: str, request: AskRequest):
    """Ask a natural language question about a collection and get GeoJSON features.

    This is the ONE endpoint a web app needs for NL-driven map queries.
    It:
      1. Introspects the collection (fetches its queryable properties JSON Schema)
      2. Builds a schema-aware LLM prompt with the real property names and types
      3. Interprets the natural language into structured query parameters
      4. Executes the query against the OGC API Features server
      5. Returns GeoJSON features + full metadata (URI, explanation, capabilities)

    If the query is ambiguous (e.g., "show me large lakes"), it returns
    clarifying questions instead of executing.

    Returns:
        - 200: AskSuccessResponse or AskClarificationResponse
        - 502: Error response if the OGC server is unreachable
    """
    from nlu_processor import OgcNluInterpreter

    engine, sid = _get_engine_from_request(request.session_id)

    try:
        _ensure_session_ready(engine, request.base_url)

        # Step 1: Fetch collection-specific context (info + queryables schema)
        collection_info = engine.get_collection_info(request.base_url, collection_id)
        queryables_data = engine.get_queryables(request.base_url, collection_id)

        # Step 2: Schema-aware interpretation (LLM sees real property names/types)
        interpreter = OgcNluInterpreter()
        nlu_result = interpreter.interpret_for_collection(
            text=request.text,
            collection_id=collection_id,
            collection_info=collection_info,
            queryables_data=queryables_data,
            engine=engine,
        )

        # Step 3: Check if clarification is needed
        if nlu_result.get("needs_clarification", False):
            props = _build_property_info(queryables_data)
            return AskClarificationResponse(
                clarifying_question=nlu_result.get("clarifying_question", ""),
                suggested_queries=nlu_result.get("suggested_queries", []),
                queryables_available=props,
                session_id=sid,
            )

        # Step 4: Execute the query with the interpreted parameters
        query_result = engine.query_items(
            base_url=request.base_url,
            collection_id=collection_id,
            simple_filters=nlu_result.get("simple_filters"),
            bbox=nlu_result.get("bbox"),
            datetime=nlu_result.get("datetime"),
            filter=nlu_result.get("cql2_filter"),
            limit=nlu_result.get("limit", 10),
            properties=nlu_result.get("properties"),
        )

        # Step 5: Build structured representation of what was queried
        query_used = QueryUsed(
            simple_filters=nlu_result.get("simple_filters"),
            cql2_filter=nlu_result.get("cql2_filter"),
            bbox=nlu_result.get("bbox"),
            datetime=nlu_result.get("datetime"),
            limit=nlu_result.get("limit", 10),
            properties=nlu_result.get("properties"),
        )

        # Step 6: Return full metadata response
        return AskSuccessResponse(
            features=query_result.get("features", []),
            numberMatched=query_result.get("numberMatched"),
            numberReturned=query_result.get("numberReturned"),
            hasMore=query_result.get("hasMore", False),
            request_url=query_result.get("request_url", ""),
            explanation=nlu_result.get("explanation", ""),
            query_used=query_used,
            queryables_used=sorted(
                list(engine.session.queryable_names.get(collection_id, set()))
            ),
            server_capabilities=ServerCapabilities(
                cql2_supported=engine.session.cql2_supported,
                bbox_supported=engine.session.bbox_supported,
                datetime_supported=engine.session.datetime_supported,
            ),
            session_id=sid,
        )

    except OgcApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    except Exception as e:
        logger.exception(f"ask_collection error for '{collection_id}'")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# V6: Interactive conversational agent endpoint
# ---------------------------------------------------------------------------


@app.post("/api/v1/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """Interactive conversational endpoint for OGC API Features.

    This is the main entry point for natural language interaction (V6).
    The agent guides users through:

    1. Connecting to a server (base URL + optional authentication)
    2. Discovering collections
    3. Understanding queryable properties
    4. Building and executing queries
    5. Presenting results with the actual request used

    The conversation is stateful — use the returned `session_id` for
    subsequent messages to continue the conversation.

    Example first message:
        {"message": "Show me castles in Gelderland"}

    The agent will ask for the base URL, then guide you through
    collection selection, property filtering, and query execution.
    """
    try:
        result = chat_agent.process_message(
            session_id=request.session_id or str(uuid.uuid4()),
            message=request.message,
        )
        return ChatResponse(**result)
    except Exception as e:
        logger.exception("chat error")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Run with: uvicorn api_server:app --reload --host 0.0.0.0 --port 8000
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api_server:app", host="0.0.0.0", port=8000, reload=True)

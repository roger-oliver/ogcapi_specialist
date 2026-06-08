# Version 5: Consolidate NLU — Remove Fallbacks, Schema-Aware Everywhere

## Problem Summary

The current NLU architecture has **3 structural problems**:

1. **Fallback regex parsers silently produce garbage** — `NluProcessor._fallback_parse()` and `SchemaAwareInterpreter._fallback_extract()` catch all errors and return wrong results (e.g., `simple_filters: null`) instead of raising clear errors
2. **Two duplicate NLU classes** — `NluProcessor` (for `/interpret`) is a weaker copy of `SchemaAwareInterpreter` (for `/ask`). The weaker one has no schema details and no property validation
3. **No collection detection** — `/interpret` expects the LLM to guess the collection from a generic prompt without proper property context

## Solution

1. **Delete `NluProcessor` entirely** — replace with a single `OgcNluInterpreter` (renamed `SchemaAwareInterpreter`)
2. **Add `detect_collection()`** — lightweight first pass to identify which collection the user means
3. **Remove all fallback parsers** — raise `OllamaNotAvailable` instead of silent bad data
4. **Rewrite `/interpret`** to use the new 2-pass flow (detect → schema-aware interpret)

## Files to Modify

| File | Changes |
|------|---------|
| `nlu_processor.py` | Delete `NluProcessor` class, delete `NLU_SYSTEM_PROMPT`, delete `_fallback_parse()`/`_fallback_extract()`, add `OllamaNotAvailable`, rename class, add `detect_collection()` + `interpret()` methods |
| `api_server.py` | Rewrite `/interpret` endpoint, update `/ask` import |

---

## Change Details

### Change 1: `nlu_processor.py` — Delete everything `NluProcessor`

Delete:
- `NLU_SYSTEM_PROMPT` string (lines 46-97)
- Entire `NluProcessor` class (lines 100-421)
- All regex fallback logic

### Change 2: `nlu_processor.py` — Delete fallback in SchemaAwareInterpreter

Delete `_fallback_extract()` static method (lines ~738-759).
In `_parse_and_validate()`, replace `_fallback_extract()` calls with raising exceptions.
In `_call_llm()`, remove the try/except fallback — let exceptions propagate.

### Change 3: `nlu_processor.py` — Add `OllamaNotAvailable` exception

```python
class OllamaNotAvailable(Exception):
    """Raised when Ollama is not installed or not running."""
    def __init__(self, detail: str = "LLM service (Ollama) is not available."):
        self.detail = detail
        super().__init__(self.detail)
```

### Change 4: `nlu_processor.py` — Rename class

`SchemaAwareInterpreter` → `OgcNluInterpreter`

All internal method references self-update automatically.

### Change 5: `nlu_processor.py` — Add `_build_detect_prompt()` method

```python
@staticmethod
def _build_detect_prompt(text: str, collections: List[dict]) -> List[Dict[str, str]]:
    """Build a prompt to detect which collection the user wants to query."""
    lines = ["You are an OGC API Features collection detector."]
    lines.append("Given a user query and available collections, identify the target collection.")
    lines.append("")
    lines.append("Available collections:")
    for coll in collections:
        cid = coll.get("id", "")
        desc = coll.get("description", "")[:80]
        props = coll.get("properties", [])
        lines.append(f"  - {cid}: {desc}  (properties: {', '.join(props[:12])})")
    lines.append("")
    lines.append("Rules:")
    lines.append("- Match the collection name or topic from the user's query")
    lines.append("- If the query asks about server capabilities (list, describe), set intent=discover")
    lines.append("- Otherwise set intent=query and use the detected collection_id")
    lines.append("")
    lines.append("Output ONLY this JSON (no markdown, no extra text):")
    lines.append('{"collection_id": "string or null", "intent": "query|discover|explain", "explanation": "brief reason"}')
    prompt_text = "\n".join(lines)
    return [{"role": "system", "content": prompt_text}, {"role": "user", "content": text}]
```

### Change 6: `nlu_processor.py` — Add `detect_collection()` method

```python
def detect_collection(
    self, text: str, base_url: str, engine: Any
) -> Dict[str, Any]:
    """Pass 1: Detect which collection the user is referring to."""
    caps = engine.get_capabilities(base_url)
    collections = caps.get("collections", [])
    if not collections:
        return {"collection_id": None, "intent": "discover", "explanation": "No collections found on server."}

    messages = self._build_detect_prompt(text, collections)
    raw = self._call_llm(messages)
    json_str = self._extract_json(raw)
    if not json_str:
        raise RuntimeError(f"LLM returned unparseable response: {raw[:200]}")
    result = json.loads(json_str)
    return {
        "collection_id": result.get("collection_id"),
        "intent": result.get("intent", "query"),
        "explanation": result.get("explanation", ""),
    }
```

### Change 7: `nlu_processor.py` — Add `interpret()` method

```python
def interpret(
    self, text: str, base_url: str, engine: Any
) -> Dict[str, Any]:
    """Two-pass NLU: detect collection → schema-aware interpretation.

    Args:
        text: Natural language query.
        base_url: OGC API Features server base URL.
        engine: OgcApiEngine instance.

    Returns:
        dict with keys: intent, collection_id, simple_filters, cql2_filter,
        bbox, datetime, limit, properties, explanation, queryables_used.
    """
    # Pass 1: Detect collection
    detect_result = self.detect_collection(text, base_url, engine)
    collection_id = detect_result.get("collection_id")
    intent = detect_result.get("intent", "query")

    if not collection_id:
        # No specific collection — return discovery/explain result
        return {
            "intent": intent,
            "collection_id": None,
            "simple_filters": None,
            "cql2_filter": None,
            "filter_lang": None,
            "bbox": None,
            "datetime": None,
            "limit": 10,
            "properties": None,
            "explanation": detect_result.get("explanation", ""),
            "queryables_used": [],
        }

    # Fetch collection info and queryables
    collection_info = engine.get_collection_info(base_url, collection_id)
    queryables_data = engine.get_queryables(base_url, collection_id)

    # Pass 2: Schema-aware interpretation
    result = self.interpret_for_collection(
        text=text,
        collection_id=collection_id,
        collection_info=collection_info,
        queryables_data=queryables_data,
        engine=engine,
    )

    # Add collection_id and intent from detection
    result["collection_id"] = collection_id
    result["intent"] = intent

    return result
```

### Change 8: `api_server.py` — Rewrite `/interpret` endpoint

```python
@app.post("/api/v1/interpret", response_model=InterpretResponse)
async def interpret(request: InterpretRequest):
    """Interpret natural language text and return structured OGC API Features query parameters."""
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
        raise HTTPException(status_code=503, detail=str(e))
    except OgcApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    except Exception as e:
        logger.exception("interpret error")
        raise HTTPException(status_code=500, detail=str(e))
```

### Change 9: `api_server.py` — Update `/ask` endpoint import

Change `from nlu_processor import SchemaAwareInterpreter` → `from nlu_processor import OgcNluInterpreter`
And `SchemaAwareInterpreter()` → `OgcNluInterpreter()`

---

## Test Scenarios

1. **No Ollama** → `POST /interpret` returns **503** with clear message
2. **"show me items from dutch_castles where provincie = Limburg"** → detects `dutch_castles`, extracts `simple_filters: {provincie: "Limburg"}`
3. **"list collections"** → returns `intent: discover`, no collection_id
4. **"show me lakes"** → detects `lakes`, no filters
5. **"show me lakes where name = Netherlands"** → detects `lakes`, extracts `simple_filters: {name: "Netherlands"}`

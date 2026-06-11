"""
nlu_processor.py — Natural Language Understanding for OGC API Features

Converts natural language text into structured OGC API Features query parameters
using a local LLM (via Ollama) with schema-aware prompts.

Single entry point: OgcNluInterpreter

Usage::

    from ogc_engine import OgcApiEngine
    from nlu_processor import OgcNluInterpreter

    engine = OgcApiEngine()
    interpreter = OgcNluInterpreter(model="qwen2.5:7b")

    # Auto-detect collection and interpret (two-pass)
    result = interpreter.interpret(
        text="Show me items from dutch_castles where provincie = Limburg",
        base_url="https://demo.pygeoapi.io/master",
        engine=engine,
    )
    # result == {
    #     "intent": "query",
    #     "collection_id": "dutch_castles",
    #     "simple_filters": {"provincie": "Limburg"},
    #     ...
    # }

    # Or if you already know the collection (one-pass, /ask style):
    result = interpreter.interpret_for_collection(
        text="Show me where name = Netherlands",
        collection_id="lakes",
        collection_info={...},
        queryables_data={...},
        engine=engine,
    )
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger("ogc.nlu_processor")


# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------


class OllamaNotAvailable(Exception):
    """Raised when Ollama is not installed or not running."""

    def __init__(
        self,
        detail: str = "LLM service (Ollama) is not available. "
        "Install with: pip install ollama, then start with: ollama serve",
    ):
        self.detail = detail
        self.status_code = 503
        super().__init__(self.detail)


# ---------------------------------------------------------------------------
# Detection prompt — lightweight first-pass to find which collection
# ---------------------------------------------------------------------------

DETECT_COLLECTION_PROMPT = """\
You are an OGC API Features collection detector.
Given a user query and available collections, identify the target collection.

Available collections:
{collection_list}

Rules:
- Match the collection name OR topic from the user's query
- If the query asks about server capabilities (list, describe, what's available), set intent=discover
- If the query asks for general info, set intent=explain
- Otherwise set intent=query and use the detected collection_id

Output ONLY this JSON (no markdown, no extra text):
{{"collection_id": "string or null", "intent": "query|discover|explain", "explanation": "brief reason"}}
"""


# ---------------------------------------------------------------------------
# Collection suggestion prompt — suggest best collection from user intent
# ---------------------------------------------------------------------------

COLLECTION_SUGGEST_PROMPT = """\
Given a user request and a list of OGC API Features collections, \
suggest the most relevant collection ID.

User request: {user_request}

Available collections:
{collection_list}

Rules:
- Match by collection ID, title, or description
- Consider the user's intent (what they want to query)
- Return ONLY the collection ID (no explanation, no extra text)

Collection ID:"""


# ---------------------------------------------------------------------------
# Schema-aware prompt — for a known collection with real property names/types
# ---------------------------------------------------------------------------

SCHEMA_AWARE_PROMPT = """\
You are an OGC API Features filter interpreter for the collection "{collection_id}".

## Collection Description
{description}

## Filterable Properties (from server JSON Schema)
The following properties are available for filtering. Use ONLY these names.
{property_rows}

## Server Capabilities
- CQL2 filter support: {cql2_supported}
- Bounding box (bbox) support: {bbox_supported}
- Datetime support: {datetime_supported}

## Parameter Reference
| Parameter | When to Use | How It Appears in URL |
|--------------|------------------------------------------------|--------------------------------------|
| simple_filters | Simple EQUALITY only: name = 'Netherlands' | ?name=Netherlands&type=lake |
| | Property name IS the query parameter name | Multiple params = AND logic |
| cql2_filter | Non-equality: comparisons (<, >, <=, >=), | ?filter-lang=cql2-text& |
| | LIKE, BETWEEN, IN, IS NULL, spatial, | filter=expression |
| | or any expression with AND/OR/NOT | |
| bbox | Spatial extent: "within 5,50,6,51" | ?bbox=minx,miny,maxx,maxy |
| datetime | Temporal: "from 2020 to 2021" | ?datetime=start/end |
| limit | Count: "show 50", "limit to 20" | ?limit=integer |
| properties | Specific fields: "show only name and area" | ?properties=name,area |

## Rules (strict)
1. Use ONLY property names from the Filterable Properties list above.
2. DECISION RULE for simple_filters vs cql2_filter:
   - If the filter is a simple EQUALITY (property = value) -> use simple_filters
   - If the filter uses ANY operator other than = -> use cql2_filter
   - Examples:
     - "name = Netherlands" -> simple_filters: {{"name": "Netherlands"}}
     - "year_built > 2010"  -> cql2_filter: "year_built>2010"
     - "population BETWEEN 100000 AND 500000" -> cql2_filter: "population BETWEEN 100000 AND 500000"
     - "name LIKE '%dam%'"  -> cql2_filter: "name LIKE '%dam%'"
     - "city = 'X' AND year > 2000" -> cql2_filter: "city='X' AND year>2000"
3. WARNING: simple_filters are applied as direct query parameters.
   cql2_filter expressions are sent via the "filter" parameter with "filter-lang=cql2-text".
   The server interprets them differently!
4. If the user's request is ambiguous (missing filter value, unclear property), set needs_clarification=true.
5. If needs_clarification is true, provide a helpful clarifying_question and suggested_queries.
6. Ignore "show me", "find", "get", "list", "give me" — these are just query verbs.
7. Default limit is 10 if not specified.

## Output Format (valid JSON only)
{{
  "simple_filters": {{ ... }} or null,
  "cql2_filter": "string" or null,
  "filter_lang": "string" or null,
  "bbox": "string" or null,
  "datetime": "string" or null,
  "limit": integer,
  "properties": "string" or null,
  "explanation": "string",
  "needs_clarification": boolean,
  "clarifying_question": "string" or null,
  "suggested_queries": ["string", ...]
}}
"""


# ---------------------------------------------------------------------------
# OgcNluInterpreter — the single NLU interpreter
#
# Two modes:
#   1. interpret()         — auto-detect collection, then schema-aware interpretation
#   2. interpret_for_collection() — schema-aware interpretation for a known collection
# ---------------------------------------------------------------------------


class OgcNluInterpreter:
    """
    Natural Language Understanding for OGC API Features.

    Uses a local LLM (via Ollama) to convert natural language into structured
    query parameters. Works in two modes:

    - **Auto-detect** (``interpret()``): figures out the collection from the user's
      text, then does schema-aware interpretation.
    - **Known collection** (``interpret_for_collection()``): you supply the collection
      ID and its queryables schema; the LLM uses real property names/types.

    Raises ``OllamaNotAvailable`` if Ollama is not installed or not running.
    """

    def __init__(self, model: str = "qwen2.5-coder:7b", timeout: int = 60):
        self.model = model
        self.timeout = timeout

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def interpret(
        self,
        text: str,
        base_url: str,
        engine: Any,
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
        logger.info(f"Interpreting: '{text}' (base_url={base_url})")

        # Pass 1: Detect collection from user text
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

        # Fetch collection info and queryables schema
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

    def interpret_for_collection(
        self,
        text: str,
        collection_id: str,
        collection_info: dict,
        queryables_data: dict,
        engine: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Interpret natural language text for a *known* collection.

        Args:
            text: Natural language query (e.g., "Show me where name = Netherlands").
            collection_id: The collection ID (pre-known from the URL path).
            collection_info: Collection metadata (title, description, extent).
            queryables_data: Queryable properties JSON Schema from /queryables.
            engine: Optional OgcApiEngine for server capabilities context.

        Returns:
            dict with keys:
                simple_filters, cql2_filter, bbox, datetime,
                limit, properties, explanation,
                needs_clarification, clarifying_question, suggested_queries.
        """
        logger.info(f"[SchemaAware] Interpreting for '{collection_id}': '{text}'")

        # Build schema-aware prompt with real property names and types
        prompt = self._build_schema_prompt(
            text, collection_id, collection_info, queryables_data, engine
        )

        # Call LLM (raises OllamaNotAvailable if unavailable)
        raw_response = self._call_llm(prompt)

        # Parse and validate against actual queryables
        result = self._parse_and_validate(raw_response, queryables_data)

        logger.info(
            f"[SchemaAware] Result: "
            f"filters={result.get('simple_filters')}, "
            f"limit={result.get('limit')}, "
            f"needs_clarification={result.get('needs_clarification')}"
        )
        return result

    # ------------------------------------------------------------------
    # Collection detection (Pass 1)
    # ------------------------------------------------------------------

    def detect_collection(
        self, text: str, base_url: str, engine: Any
    ) -> Dict[str, Any]:
        """Detect which collection the user is referring to.

        Returns:
            dict with keys: collection_id, intent, explanation.
        """
        caps = engine.get_capabilities(base_url)
        collections = caps.get("collections", [])
        if not collections:
            return {
                "collection_id": None,
                "intent": "discover",
                "explanation": "No collections found on server.",
            }

        # Build a compact list of collections with their properties
        collection_lines = []
        for coll in collections:
            cid = coll.get("id", "")
            desc = coll.get("description", "")[:80]
            props = coll.get("properties", [])
            prop_str = ", ".join(props[:12])
            collection_lines.append(
                f"  - {cid}: {desc}  (properties: {prop_str})"
            )

        prompt_text = DETECT_COLLECTION_PROMPT.format(
            collection_list="\n".join(collection_lines)
        )

        messages = [
            {"role": "system", "content": prompt_text},
            {"role": "user", "content": text},
        ]

        raw = self._call_llm(messages)
        json_str = self._extract_json(raw)
        if not json_str:
            raise RuntimeError(
                f"LLM returned unparseable response during collection detection: "
                f"{raw[:200]}"
            )

        result = json.loads(json_str)
        logger.info(
            f"Detected collection: {result.get('collection_id')} "
            f"(intent={result.get('intent')})"
        )
        return {
            "collection_id": result.get("collection_id"),
            "intent": result.get("intent", "query"),
            "explanation": result.get("explanation", ""),
        }

    # ------------------------------------------------------------------
    # Prompt building (Pass 2 — schema-aware)
    # ------------------------------------------------------------------

    def _build_schema_prompt(
        self,
        text: str,
        collection_id: str,
        collection_info: dict,
        queryables_data: dict,
        engine: Optional[Any] = None,
    ) -> List[Dict[str, str]]:
        """Build a prompt with the collection's actual schema as context."""

        # Extract property info from queryables JSON Schema
        schema = queryables_data.get("queryables", queryables_data.get("properties", {}))
        property_rows: List[str] = []
        for prop_name, prop_schema in schema.items():
            if isinstance(prop_schema, dict):
                prop_type = prop_schema.get("type", "string")
                examples = self._get_examples(prop_name, prop_schema)
                example_str = f"  e.g., {examples}" if examples else ""
                property_rows.append(f"  - {prop_name}: {prop_type}{example_str}")

        # Server capabilities from engine
        cql2 = engine.session.cql2_supported if engine else False
        bbox = engine.session.bbox_supported if engine else True
        dt = engine.session.datetime_supported if engine else True

        # Collection description
        desc = (
            collection_info.get("description", "")
            or collection_info.get("title", "")
            or collection_id
        )

        # Build the prompt
        prompt_text = SCHEMA_AWARE_PROMPT.format(
            collection_id=collection_id,
            description=desc[:200],
            property_rows="\n".join(property_rows),
            cql2_supported=cql2,
            bbox_supported=bbox,
            datetime_supported=dt,
        )

        return [
            {"role": "system", "content": prompt_text},
            {"role": "user", "content": text},
        ]

    # ------------------------------------------------------------------
    # LLM call (raises on error, NO fallback)
    # ------------------------------------------------------------------

    def _call_llm(self, messages: List[Dict[str, str]]) -> str:
        """Call Ollama and return raw text response.

        Raises:
            OllamaNotAvailable: if Ollama is not installed or not running.
        """
        try:
            import ollama
        except ImportError:
            raise OllamaNotAvailable(
                "Ollama Python package not installed. "
                "Install with: pip install ollama"
            )

        try:
            response = ollama.chat(
                model=self.model,
                messages=messages,
                options={
                    "temperature": 0.1,
                    "num_predict": 512,
                },
            )
            return response.message.content.strip()
        except Exception as e:
            err_str = str(e).lower()
            if "not found" in err_str or "pull" in err_str:
                raise OllamaNotAvailable(
                    f"LLM model '{self.model}' not pulled. "
                    f"Run: ollama pull {self.model}"
                )
            raise OllamaNotAvailable(
                f"Ollama is not running or unreachable (localhost:11434). "
                f"Start with: ollama serve. Error: {e}"
            )

    # ------------------------------------------------------------------
    # Response parsing and validation
    # ------------------------------------------------------------------

    def _parse_and_validate(self, raw: str, queryables_data: dict) -> Dict[str, Any]:
        """Parse LLM response, extract JSON, and validate against queryables.

        Raises:
            RuntimeError: if the LLM response cannot be parsed as valid JSON.
        """
        # Extract JSON from response
        json_str = self._extract_json(raw)
        if not json_str:
            raise RuntimeError(
                f"LLM response did not contain valid JSON: {raw[:200]}"
            )

        try:
            result = json.loads(json_str)
        except json.JSONDecodeError:
            raise RuntimeError(
                f"LLM response contained invalid JSON: {raw[:200]}"
            )

        # Normalize and set defaults
        result = self._normalize(result)

        # Auto-set filter_lang when cql2_filter is present
        if result.get("cql2_filter") and not result.get("filter_lang"):
            result["filter_lang"] = "cql2-text"

        # Validate simple_filters against actual queryables
        schema = queryables_data.get("queryables", queryables_data.get("properties", {}))
        if result.get("simple_filters"):
            valid = {}
            for k, v in result["simple_filters"].items():
                if k in schema:
                    valid[k] = v
                else:
                    # Try case-insensitive match
                    for schema_key in schema:
                        if k.lower() == schema_key.lower():
                            valid[schema_key] = v
                            logger.info(f"  Corrected property '{k}' -> '{schema_key}'")
                            break
            result["simple_filters"] = valid if valid else None
            if not valid:
                logger.info(f"  All simple_filters were invalid: {result['simple_filters']}")

        return result

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get_examples(prop_name: str, prop_schema: dict) -> Optional[str]:
        """Get example values from enum or schema description."""
        enum_vals = prop_schema.get("enum")
        if enum_vals:
            examples = [str(v) for v in enum_vals[:3]]
            return ", ".join(examples)

        # Try description for hints
        desc = prop_schema.get("description", "")
        if desc and len(desc) < 100:
            return desc

        return None

    @staticmethod
    def _extract_json(text: str) -> Optional[str]:
        """Extract JSON object from text, handling markdown code blocks.

        Uses a balanced-brace approach to correctly handle nested JSON
        (e.g., ``{"simple_filters": {"provincie": "Limburg"}}``).
        """
        # Try ```json ... ``` blocks first
        block_match = re.search(
            r"```(?:json)?\s*\n?(\{.*?\})\n?\s*```", text, re.DOTALL
        )
        if block_match:
            candidate = block_match.group(1)
            # Verify it's complete valid JSON by trying to parse it
            try:
                json.loads(candidate)
                return candidate
            except json.JSONDecodeError:
                # Might be truncated by the non-greedy match; fall through
                pass

        # Balanced-brace extraction: find the first '{' and track depth
        start = text.find("{")
        if start == -1:
            return None

        depth = 0
        for i in range(start, len(text)):
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : i + 1]
                    # Only return if it looks like valid JSON (starts with {)
                    if candidate.startswith("{"):
                        return candidate
                    break
            # Handle string literals to avoid matching braces inside strings
            elif ch in ("'", '"'):
                quote = ch
                i += 1
                while i < len(text):
                    if text[i] == "\\":
                        i += 1  # skip escaped char
                    elif text[i] == quote:
                        break
                    i += 1

        return None

    @staticmethod
    def _normalize(result: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize field names and set defaults."""
        defaults = {
            "simple_filters": None,
            "cql2_filter": None,
            "filter_lang": None,
            "bbox": None,
            "datetime": None,
            "limit": 10,
            "properties": None,
            "explanation": "",
            "needs_clarification": False,
            "clarifying_question": None,
            "suggested_queries": [],
        }
        for key, default in defaults.items():
            result.setdefault(key, default)
        return result



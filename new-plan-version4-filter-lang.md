# Version 4: Fix CQL2 `filter-lang` Parameter & Clarify Two Filter Methods

## Problem

The current implementation has two distinct OGC API Features filtering methods, but the code **never sets the required `filter-lang=cql2-text` parameter** when using CQL2 filters, and the NLU prompt doesn't clearly distinguish when to use each method.

### Method 1: Simple Property Filters
```
GET /collections/buildings/items?city=Vancouver&status=active
```
- Property names are **direct query parameter names** (`city`, `status`)
- No `filter-lang` needed
- AND logic between multiple params
- ✅ Current `simple_filters` implementation is **correct**

### Method 2: CQL2 Filter
```
GET /collections/buildings/items?filter-lang=cql2-text&filter=city='Vancouver' AND year_built > 2000
```
- Dedicated `filter` parameter
- **REQUIRES** `filter-lang=cql2-text` to tell the server what language the expression is in
- ❌ Current code sets `params["filter"] = expression` but **NEVER** sets `params["filter-lang"] = "cql2-text"`

### The Bug in Detail

When the NLU produces a `cql2_filter` like `city='Vancouver' AND year_built > 2000`, the engine builds:
```
?filter=city='Vancouver' AND year_built > 2000
```

But the correct OGC API Features request should be:
```
?filter-lang=cql2-text&filter=city='Vancouver' AND year_built > 2000
```

Without `filter-lang`, most OGC API Features servers will:
1. Reject the request with a 400 error
2. Misinterpret the `filter` parameter
3. Or silently ignore the filter and return all features

### Where the Bug Manifests

| Function | File | Line | Issue |
|----------|------|------|-------|
| `build_request()` | `ogc_engine.py` | ~590 | Sets `params["filter"]` but no `filter-lang` |
| `query_items()` | `ogc_engine.py` | ~656 | Sets `params["filter"]` but no `filter-lang` |
| `generate_curl()` | `ogc_engine.py` | ~780 | Builds curl command without `filter-lang` |
| `SCHEMA_AWARE_PROMPT` | `nlu_processor.py` | ~395-420 | Parameter table doesn't explain URL-level difference |
| `_normalize()` | `nlu_processor.py` | ~664 | No `filter_lang` field in defaults |
| `QueryUsed` model | `api_server.py` | ~220 | No `filter_lang` field |

---

## Files to Modify (3 files, 6 changes)

| # | File | Line(s) | Change Type | Description |
|---|------|---------|-------------|-------------|
| 1 | `ogc_engine.py` | ~590 | **Code fix** | Add `params["filter-lang"] = "cql2-text"` after `params["filter"]` in `build_request()` |
| 2 | `ogc_engine.py` | ~656 | **Code fix** | Add `params["filter-lang"] = "cql2-text"` after `params["filter"]` in `query_items()` |
| 3 | `ogc_engine.py` | ~780 | **Code fix** | Add `filter-lang=cql2-text` in `generate_curl()` when filter is present |
| 4 | `nlu_processor.py` | ~395-420 | **Prompt fix** | Rewrite Parameter Reference and Rules to clearly distinguish both methods |
| 5 | `nlu_processor.py` | ~664-670 | **Code fix** | Add `filter_lang` to defaults in `_normalize()` |
| 6 | `api_server.py` | ~220-230 | **Code fix** | Add `filter_lang: Optional[str]` to `QueryUsed` Pydantic model |

Total: **~50 lines of changes** (20 code + 30 prompt rewording)

---

## Detailed Change Specifications

### Change 1: `ogc_engine.py` — `build_request()` (~line 590)

**Current:**
```python
            params["filter"] = filter

        # -- property selection --
```

**Fixed:**
```python
            params["filter-lang"] = "cql2-text"
            params["filter"] = filter

        # -- property selection --
```

> This is for CQL2 text format (`filter-lang=cql2-text`), which is the most common. Servers may also support `cql2-json` but text is the standard for URL-based queries.

### Change 2: `ogc_engine.py` — `query_items()` (~line 656)

**Current:**
```python
        if filter:
            params["filter"] = filter
```

**Fixed:**
```python
        if filter:
            params["filter-lang"] = "cql2-text"
            params["filter"] = filter
```

### Change 3: `ogc_engine.py` — `generate_curl()` (~line 780)

**Current:**
```python
    if filter:
        params["filter"] = filter
```

**Fixed:**
```python
    if filter:
        params["filter-lang"] = "cql2-text"
        params["filter"] = filter
```

### Change 4: `nlu_processor.py` — `SCHEMA_AWARE_PROMPT` ~lines 395-420

**Current Parameter Reference:**
```
| Parameter | When to Use | Format |
|-----------|-------------|--------|
| simple_filters | Simple equality: name = 'Netherlands' | {"property": "value"} |
| cql2_filter | Comparisons: population > 1000000 | Only if CQL2 is supported |
```

**Current Rules:**
```
2. For simple property = value, use simple_filters dict.
3. For comparisons (<, >, <=, >=, BETWEEN, LIKE), use cql2_filter (only if CQL2 is supported).
```

**Fixed Parameter Reference:**
```
| Parameter    | When to Use                                    | How It Appears in URL                |
|--------------|------------------------------------------------|--------------------------------------|
| simple_filters | Simple EQUALITY only: name = 'Netherlands'   | ?name=Netherlands&type=lake          |
|               | Property name IS the query parameter name     | Multiple params = AND logic          |
| cql2_filter  | Non-equality: comparisons (<, >, <=, >=),     | ?filter-lang=cql2-text&              |
|               | LIKE, BETWEEN, IN, IS NULL, spatial,          | filter=expression                    |
|               | or any expression with AND/OR/NOT             |                                      |
```

**Fixed Rules (rewrite rules 2-3):**
```
2. DECISION RULE for simple_filters vs cql2_filter:
   - If the filter is a simple EQUALITY (property = value) → use simple_filters
   - If the filter uses ANY operator other than = → use cql2_filter
   - Examples:
     - "name = Netherlands" → simple_filters: {"name": "Netherlands"}
     - "year_built > 2010"  → cql2_filter: "year_built>2010"
     - "population BETWEEN 100000 AND 500000" → cql2_filter: "population BETWEEN 100000 AND 500000"
     - "name LIKE '%dam%'"  → cql2_filter: "name LIKE '%dam%'"
     - "city = 'X' AND year > 2000" → cql2_filter: "city='X' AND year>2000"

3. WARNING: simple_filters are applied as direct query parameters.
   cql2_filter expressions are sent via the "filter" parameter with "filter-lang=cql2-text".
   The server interprets them differently!
```

### Change 5: `nlu_processor.py` — `_normalize()` (~line 664)

**Current:**
```python
defaults = {
    "simple_filters": None,
    "cql2_filter": None,
    "bbox": None,
    "datetime": None,
    "limit": 10,
    "properties": None,
    "explanation": "",
    "needs_clarification": False,
    "clarifying_question": None,
    "suggested_queries": [],
}
```

**Fixed (add `filter_lang`):**
```python
defaults = {
    "simple_filters": None,
    "cql2_filter": None,
    "filter_lang": None,          # NEW: will be "cql2-text" when cql2_filter is set
    "bbox": None,
    "datetime": None,
    "limit": 10,
    "properties": None,
    "explanation": "",
    "needs_clarification": False,
    "clarifying_question": None,
    "suggested_queries": [],
}
```

Also add auto-setting in `_parse_and_validate()`:
```python
# After validating cql2_filter, auto-set filter_lang
if result.get("cql2_filter") and not result.get("filter_lang"):
    result["filter_lang"] = "cql2-text"
```

### Change 6: `api_server.py` — `QueryUsed` model (~line 220)

**Current:**
```python
class QueryUsed(BaseModel):
    """The structured query parameters that were actually executed."""
    simple_filters: Optional[Dict[str, str]] = Field(None, ...)
    cql2_filter: Optional[str] = Field(None, ...)
    bbox: Optional[str] = Field(None, ...)
    datetime: Optional[str] = Field(None, ...)
    limit: int = Field(10, ...)
    properties: Optional[str] = Field(None, ...)
    sortby: Optional[str] = Field(None, ...)
```

**Fixed (add `filter_lang`):**
```python
class QueryUsed(BaseModel):
    """The structured query parameters that were actually executed."""
    simple_filters: Optional[Dict[str, str]] = Field(None, ...)
    cql2_filter: Optional[str] = Field(None, ...)
    filter_lang: Optional[str] = Field(None, description="CQL2 language when cql2_filter is used (e.g., 'cql2-text')")
    bbox: Optional[str] = Field(None, ...)
    datetime: Optional[str] = Field(None, ...)
    limit: int = Field(10, ...)
    properties: Optional[str] = Field(None, ...)
    sortby: Optional[str] = Field(None, ...)
```

---

## Test Scenarios

After the fix, these queries should produce the correct URLs:

| Input Text | Expected Filter Method | Expected URL |
|-----------|----------------------|--------------|
| `"Show me where name = Netherlands"` | Method 1 (simple) | `?name=Netherlands&limit=10` |
| `"Show me where status = active and city = Vancouver"` | Method 1 (simple) | `?status=active&city=Vancouver&limit=10` |
| `"Show me where year_built > 2010"` | Method 2 (CQL2) | `?filter-lang=cql2-text&filter=year_built%3E2010&limit=10` |
| `"Show me where population BETWEEN 100000 AND 500000"` | Method 2 (CQL2) | `?filter-lang=cql2-text&filter=population+BETWEEN+100000+AND+500000&limit=10` |
| `"Show me where name LIKE '%dam%'"` | Method 2 (CQL2) | `?filter-lang=cql2-text&filter=name+LIKE+%27%25dam%25%27&limit=10` |
| `"Show me where city = 'Amsterdam' AND year_built > 2000"` | Method 2 (CQL2) | `?filter-lang=cql2-text&filter=city%3D%27Amsterdam%27+AND+year_built%3E2000&limit=10` |

Note: The LLM in the NLU still needs to correctly classify which method to use. The prompt rewording in Change 4 is what enables this.

---

## Implementation Order

1. `ogc_engine.py` — Fix `build_request()` (Change 1)
2. `ogc_engine.py` — Fix `query_items()` (Change 2)
3. `ogc_engine.py` — Fix `generate_curl()` (Change 3)
4. `nlu_processor.py` — Rewrite prompt parameters and rules (Change 4)
5. `nlu_processor.py` — Add `filter_lang` defaults and auto-set (Change 5)
6. `api_server.py` — Add `filter_lang` to `QueryUsed` model (Change 6)
7. Test all scenarios

---

## Progress Tracking

- [ ] Change 1: `ogc_engine.py` `build_request()` — add `filter-lang`
- [ ] Change 2: `ogc_engine.py` `query_items()` — add `filter-lang`
- [ ] Change 3: `ogc_engine.py` `generate_curl()` — add `filter-lang`
- [ ] Change 4: `nlu_processor.py` `SCHEMA_AWARE_PROMPT` — rewrite parameter table and rules
- [ ] Change 5: `nlu_processor.py` `_normalize()` — add `filter_lang` defaults + auto-set
- [ ] Change 6: `api_server.py` `QueryUsed` — add `filter_lang` field
- [ ] Test: Verify URL generation for all 6 scenarios
- [ ] Test: Verify live server response with CQL2 filters

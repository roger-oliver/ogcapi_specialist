import json
import requests
import ollama
import os
import re
import shlex
from urllib.parse import urlencode, parse_qs, urlparse, urlunparse

# ------------------------------------------------------------------
# SESSION STATE (caches server metadata to avoid redundant calls)
# ------------------------------------------------------------------
SESSION = {
    'base_url': None,
    'landing_page': None,
    'conformance': None,
    'links': {},             # rel -> href from landing page
    'collections': {},       # id -> collection object
    'collection_links': {},  # id -> {rel -> href}
    'queryables': {},        # id -> queryables object
    'queryable_names': {}    # id -> set of property names
}

def clear_session():
    """Reset session state (e.g., when user switches to a new server)."""
    SESSION['base_url'] = None
    SESSION['landing_page'] = None
    SESSION['conformance'] = None
    SESSION['links'].clear()
    SESSION['collections'].clear()
    SESSION['collection_links'].clear()
    SESSION['queryables'].clear()
    SESSION['queryable_names'].clear()

# ------------------------------------------------------------------
# TOOL DEFINITIONS (given to the LLM via Ollama)
# ------------------------------------------------------------------
TOOLS = [
    {
        'type': 'function',
        'function': {
            'name': 'fetch_json',
            'description': 'Perform HTTP GET on any URL and return JSON. Use this to follow links from the landing page, pagination links (rel=next), or to query any non-standard endpoint.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'url': {'type': 'string', 'description': 'Full URL to request'}
                },
                'required': ['url']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'get_landing_page',
            'description': 'Get the landing page of an OGC API Features server. Returns links to collections, conformance, etc. Caches the result for link-driven discovery. Call this FIRST when a user gives a new server URL.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string', 'description': 'Base URL of the OGC API (e.g., https://demo.pygeoapi.io/master)'}
                },
                'required': ['base_url']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'get_conformance',
            'description': 'Get conformance classes. Use to check if CQL2 filter, sorting, bbox, datetime, or other advanced capabilities are supported. Caches the result.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'}
                },
                'required': ['base_url']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'list_collections',
            'description': 'Get ALL collections from the server and return them as a clean, formatted list. Automatically follows pagination and returns a concise table with: collection id, title, description, and direct links to items and queryables. Use this when the user asks for "collections", "list collections", or "what collections are available".',
            'parameters': {
                'type': 'object',
                'properties': {'base_url': {'type': 'string'}},
                'required': ['base_url']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'get_collection_info',
            'description': 'Get detailed info about a specific collection (title, description, extent, CRS, etc.). Caches links from the response.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'},
                    'collection_id': {'type': 'string'}
                },
                'required': ['base_url', 'collection_id']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'get_queryables',
            'description': 'Get the filterable properties (queryables) for a collection. Essential for building CQL2 filters. Caches the result for validation.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'},
                    'collection_id': {'type': 'string'}
                },
                'required': ['base_url', 'collection_id']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'get_examples',
            'description': 'Return a few real GeoJSON feature examples from a collection, showing actual property values and geometries. Automatically follows pagination. Use this when the user asks for "examples", "sample data", or "show me what the data looks like".',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'},
                    'collection_id': {'type': 'string'},
                    'limit': {'type': 'integer', 'default': 3, 'description': 'Exact number of real features to retrieve.'}
                },
                'required': ['base_url', 'collection_id']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'summarize_items',
            'description': 'Fetch items from a collection and return a concise, formatted summary. Returns each feature as: id, geometry type, and a short list of key properties (not the full GeoJSON blob). Use this when the user asks for "features", "data", "show me the items", or "give me results" with a specific limit. Automatically follows pagination.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'},
                    'collection_id': {'type': 'string'},
                    'limit': {'type': 'integer', 'default': 10, 'description': 'Maximum number of features to summarize.'}
                },
                'required': ['base_url', 'collection_id']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'validate_cql2',
            'description': 'Validate a CQL2 filter expression against a collection\'s queryables and the server\'s conformance classes. MUST be called before using a filter in query_items.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'},
                    'collection_id': {'type': 'string'},
                    'expression': {'type': 'string', 'description': 'CQL2 filter expression to validate'}
                },
                'required': ['base_url', 'collection_id', 'expression']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'build_request',
            'description': 'Build and validate an OGC API Features request URL without executing it. Returns the exact URL, headers, and validation status. Use this to preview a query.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'},
                    'collection_id': {'type': 'string'},
                    'bbox': {'type': 'string', 'description': 'Optional: "minx,miny,maxx,maxy" in EPSG:4326 (lon/lat)'},
                    'datetime': {'type': 'string', 'description': 'Optional: ISO8601 time interval'},
                    'filter': {'type': 'string', 'description': 'Optional: CQL2 filter expression'},
                    'limit': {'type': 'integer', 'default': 10, 'description': 'Exact number of features to retrieve.'},
                    'properties': {'type': 'string', 'description': 'Optional: comma-separated property names to return'}
                },
                'required': ['base_url', 'collection_id']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'query_items',
            'description': 'Execute a validated query on a collection. Supports bbox, datetime, limit, CQL2 filter, and properties selection. Automatically follows pagination. Returns a formatted summary. Use this when the user asks for a query or search.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'},
                    'collection_id': {'type': 'string'},
                    'bbox': {'type': 'string', 'description': 'Optional: "minx,miny,maxx,maxy" in EPSG:4326'},
                    'datetime': {'type': 'string', 'description': 'Optional: ISO8601 time interval'},
                    'filter': {'type': 'string', 'description': 'Optional: CQL2 filter expression'},
                    'limit': {'type': 'integer', 'default': 10, 'description': 'Exact number of features to retrieve.'},
                    'properties': {'type': 'string', 'description': 'Optional: comma-separated property names to return'}
                },
                'required': ['base_url', 'collection_id']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'generate_curl',
            'description': 'Generate a ready-to-paste curl command for an OGC API Features request. Returns the exact curl command with proper escaping, headers, and parameters. Use this when the user asks for "curl", "curl command", "how do I query this", or "show me the request".',
            'parameters': {
                'type': 'object',
                'properties': {
                    'base_url': {'type': 'string'},
                    'collection_id': {'type': 'string'},
                    'bbox': {'type': 'string', 'description': 'Optional: "minx,miny,maxx,maxy" in EPSG:4326'},
                    'datetime': {'type': 'string', 'description': 'Optional: ISO8601 time interval'},
                    'filter': {'type': 'string', 'description': 'Optional: CQL2 filter expression'},
                    'limit': {'type': 'integer', 'default': 10, 'description': 'Number of features'},
                    'properties': {'type': 'string', 'description': 'Optional: comma-separated property names'}
                },
                'required': ['base_url', 'collection_id']
            }
        }
    },
    {
        'type': 'function',
        'function': {
            'name': 'get_cached_info',
            'description': 'Retrieve cached session data to inspect what the agent already knows about the server.',
            'parameters': {
                'type': 'object',
                'properties': {
                    'info_type': {'type': 'string', 'description': 'Type of cached info: "landing_page", "conformance", "collections", "queryables", or "all"'}
                },
                'required': ['info_type']
            }
        }
    }
]

# ------------------------------------------------------------------
# HTTP & PAGINATION HELPERS
# ------------------------------------------------------------------
def fetch_json(url, headers=None, timeout=30):
    """Perform a GET request and return parsed JSON."""
    resp = requests.get(url, headers=headers or {'Accept': 'application/json'}, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def extract_links(data, rel_filter=None):
    """Extract links from an OGC API response.
    Returns dict rel->href, or a single href if rel_filter is given.
    When multiple links share the same rel, prefers the one with type
    containing 'json' or 'geo+json'.
    """
    links = data.get('links', [])
    result = {}
    types = {}
    for link in links:
        rel = link.get('rel')
        href = link.get('href')
        link_type = link.get('type', '')
        if rel and href:
            if rel_filter and rel == rel_filter:
                if 'json' in link_type:
                    return href
                if rel not in result:
                    result[rel] = href
                continue
            if rel in result:
                existing_type = types.get(rel, '')
                if 'json' in link_type and 'json' not in existing_type:
                    result[rel] = href
                    types[rel] = link_type
            else:
                result[rel] = href
                types[rel] = link_type
    return result if not rel_filter else None


def set_cached_links(data, collection_id=None):
    """Cache all links from a response."""
    links = extract_links(data)
    if collection_id:
        SESSION['collection_links'][collection_id] = links
    else:
        SESSION['links'].update(links)


def get_cached_link(rel, collection_id=None):
    """Get a cached link by rel. Returns None if not cached."""
    if collection_id:
        return SESSION['collection_links'].get(collection_id, {}).get(rel)
    return SESSION['links'].get(rel)


def follow_item_pagination(url, limit, max_pages=10):
    """Follow OGC API Features 'next' links to collect up to `limit` real features."""
    all_features = []
    pages = 0
    current_url = url
    number_matched = None

    while current_url and pages < max_pages and len(all_features) < limit:
        data = fetch_json(current_url)
        pages += 1
        if number_matched is None:
            number_matched = data.get('numberMatched')
        features = data.get('features', [])
        all_features.extend(features)

        next_url = None
        for link in data.get('links', []):
            if link.get('rel') == 'next':
                next_url = link.get('href')
                break
        current_url = next_url

    all_features = all_features[:limit]

    return {
        'type': 'FeatureCollection',
        'features': all_features,
        'numberMatched': number_matched,
        'numberReturned': len(all_features),
        'limitRequested': limit,
        'hasMore': current_url is not None,
        'pagesFetched': pages
    }


def follow_collection_pagination(url, max_pages=10):
    """Follow OGC API 'next' links to collect ALL collections."""
    all_collections = []
    pages = 0
    current_url = url

    while current_url and pages < max_pages:
        data = fetch_json(current_url)
        pages += 1
        all_collections.extend(data.get('collections', []))

        next_url = None
        for link in data.get('links', []):
            if link.get('rel') == 'next':
                next_url = link.get('href')
                break
        current_url = next_url

    return {
        'collections': all_collections,
        'numberReturned': len(all_collections),
        'pagesFetched': pages,
        'truncated': current_url is not None
    }


# ------------------------------------------------------------------
# CQL2 & CONFORMANCE HELPERS
# ------------------------------------------------------------------
CQL2_CONFORMANCE_URIS = [
    'http://www.opengis.net/spec/cql2/1.0/conf/basic-cql2',
    'http://www.opengis.net/spec/cql2/1.0/conf/cql2-text',
    'http://www.opengis.net/spec/cql2/1.0/conf/cql2-json',
    'http://www.opengis.net/spec/ogcapi-features-3/1.0/conf/filter',
    'http://www.opengis.net/spec/ogcapi-features-3/1.0/conf/cql2-text',
    'http://www.opengis.net/spec/ogcapi-features-3/1.0/conf/cql2-json',
    'http://www.opengis.net/spec/ogcapi-features-3/1.0/conf/basic-cql2',
]


def is_cql2_supported():
    """Check if CQL2 is supported based on cached conformance."""
    conformance = SESSION.get('conformance')
    if not conformance:
        return False
    classes = conformance.get('conformsTo', [])
    if isinstance(classes, str):
        classes = [classes]
    for cls in classes:
        if any(cql in cls for cql in CQL2_CONFORMANCE_URIS):
            return True
    return False


def parse_cql2_properties(expression):
    """Extract potential property names from a CQL2 expression."""
    properties = set()
    patterns = [
        r"(\w+)\s*=", r"(\w+)\s*<>", r"(\w+)\s*<=", r"(\w+)\s*>=",
        r"(\w+)\s*<", r"(\w+)\s*>", r"(\w+)\s+LIKE", r"(\w+)\s+BETWEEN",
        r"(\w+)\s+IN\s*\(", r"(\w+)\s+IS\s+NULL", r"(\w+)\s+IS\s+NOT\s+NULL",
        r"INTERSECTS\s*\((\w+)", r"(\w+)\s+AFTER", r"(\w+)\s+BEFORE", r"(\w+)\s+DURING",
    ]
    for pattern in patterns:
        matches = re.findall(pattern, expression, re.IGNORECASE)
        properties.update(matches)
    return properties


def get_queryable_properties(collection_id):
    """Get set of queryable property names for a collection. Fetches if not cached."""
    if collection_id in SESSION['queryable_names']:
        return SESSION['queryable_names'][collection_id]

    base_url = SESSION['base_url']
    if not base_url:
        return set()

    try:
        url = get_cached_link('queryables', collection_id) or f"{base_url.rstrip('/')}/collections/{collection_id}/queryables"
        data = fetch_json(url)
        SESSION['queryables'][collection_id] = data
        names = set()
        queryables = data.get('queryables', data.get('properties', {}))
        for name in queryables.keys():
            names.add(name)
        SESSION['queryable_names'][collection_id] = names
        return names
    except Exception:
        return set()


def parse_ogc_error(response_text, status_code):
    """Try to parse an OGC API error response for structured details."""
    try:
        data = json.loads(response_text)
        return {
            'type': data.get('type', 'unknown'),
            'title': data.get('title', f'HTTP {status_code}'),
            'detail': data.get('detail', 'No detail provided'),
            'status': data.get('status', status_code),
            'instance': data.get('instance', ''),
            'raw': data
        }
    except Exception:
        return {
            'type': 'http_error',
            'title': f'HTTP {status_code}',
            'detail': response_text[:500],
            'status': status_code,
            'instance': ''
        }


# ------------------------------------------------------------------
# FORMATTING HELPERS
# ------------------------------------------------------------------
def format_collection_list(collections):
    """Return a clean, formatted list of collections."""
    lines = []
    lines.append("## Collections")
    lines.append("")
    lines.append("| # | ID | Title | Description | Items URL | Queryables URL |")
    lines.append("|---|----|-------|-------------|-----------|----------------|")
    for i, coll in enumerate(collections, 1):
        cid = coll.get('id', 'N/A')
        title = coll.get('title', '') or cid
        desc = coll.get('description', '')
        if desc:
            desc = desc[:60] + "..." if len(desc) > 60 else desc
        else:
            desc = "—"

        links = extract_links(coll)
        items_url = links.get('items', '')
        # Some servers use the full OGC rel URI for queryables
        queryables_url = links.get('queryables', '') or links.get('http://www.opengis.net/def/rel/ogc/1.0/queryables', '')

        lines.append(f"| {i} | `{cid}` | {title} | {desc} | `{items_url}` | `{queryables_url}` |")

    lines.append("")
    lines.append(f"**Total collections: {len(collections)}**")
    return "\n".join(lines)


def format_feature_summary(feature, max_props=5):
    """Format a single feature as a concise summary string."""
    fid = feature.get('id', 'N/A')
    geom = feature.get('geometry', {})
    geom_type = geom.get('type', 'None') if geom else 'None'
    props = feature.get('properties', {})

    # Pick most interesting properties
    prop_items = []
    for k, v in list(props.items())[:max_props]:
        if isinstance(v, (dict, list)):
            v = json.dumps(v)
        v_str = str(v)[:30]
        if len(str(v)) > 30:
            v_str += "..."
        prop_items.append(f"{k}={v_str}")

    prop_str = ", ".join(prop_items)
    return f"  - **id={fid}** | geom={geom_type} | {prop_str}"


def format_items_summary(features, number_matched, number_returned, has_more):
    """Return a concise, formatted summary of features."""
    lines = []
    lines.append(f"**Results: {number_returned} features returned**")
    if number_matched is not None:
        lines.append(f"**Total matched: {number_matched}**")
    if has_more:
        lines.append("*(More results available via pagination)*")
    lines.append("")

    for feat in features:
        lines.append(format_feature_summary(feat))

    lines.append("")
    lines.append(f"*Showing {len(features)} features.*")
    return "\n".join(lines)


def build_curl_command(url, method='GET', headers=None, params=None):
    """Build a ready-to-paste curl command."""
    parts = ['curl']
    if headers:
        for k, v in headers.items():
            parts.append(f"-H '{k}: {v}'")
    parts.append(f"'{url}'")
    return " ".join(parts)


# ------------------------------------------------------------------
# TOOL IMPLEMENTATIONS
# ------------------------------------------------------------------
def tool_fetch_json(url):
    data = fetch_json(url)
    return json.dumps(data, indent=2)


def tool_get_landing_page(base_url):
    url = base_url.rstrip('/') + '/'
    data = fetch_json(url)
    SESSION['base_url'] = base_url.rstrip('/')
    SESSION['landing_page'] = data
    set_cached_links(data)
    return json.dumps(data, indent=2)


def tool_get_conformance(base_url):
    url = get_cached_link('conformance') or f"{base_url.rstrip('/')}/conformance"
    data = fetch_json(url)
    SESSION['conformance'] = data
    return json.dumps(data, indent=2)


def tool_list_collections(base_url):
    """Get all collections and return a formatted list."""
    url = get_cached_link('collections') or f"{base_url.rstrip('/')}/collections"
    result = follow_collection_pagination(url)
    collections = result.get('collections', [])

    for coll in collections:
        cid = coll.get('id')
        if cid:
            SESSION['collections'][cid] = coll
            set_cached_links(coll, cid)

    formatted = format_collection_list(collections)
    return json.dumps({
        'formatted': formatted,
        'raw': {
            'collections': collections,
            'numberReturned': len(collections),
            'pagesFetched': result.get('pagesFetched'),
            'truncated': result.get('truncated')
        }
    }, indent=2)


def tool_get_collection_info(base_url, collection_id):
    url = get_cached_link('self', collection_id) or f"{base_url.rstrip('/')}/collections/{collection_id}"
    data = fetch_json(url)
    SESSION['collections'][collection_id] = data
    set_cached_links(data, collection_id)
    return json.dumps(data, indent=2)


def tool_get_queryables(base_url, collection_id):
    url = get_cached_link('queryables', collection_id) or f"{base_url.rstrip('/')}/collections/{collection_id}/queryables"
    try:
        data = fetch_json(url)
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 406:
            data = fetch_json(url, headers={'Accept': 'application/schema+json'})
        else:
            raise
    SESSION['queryables'][collection_id] = data
    names = set()
    queryables = data.get('queryables', data.get('properties', {}))
    for name in queryables.keys():
        names.add(name)
    SESSION['queryable_names'][collection_id] = names
    return json.dumps(data, indent=2)


def tool_get_examples(base_url, collection_id, limit=3):
    items_url = get_cached_link('items', collection_id)
    if not items_url:
        items_url = f"{base_url.rstrip('/')}/collections/{collection_id}/items"
    if '?' in items_url:
        url = f"{items_url}&limit={limit}"
    else:
        url = f"{items_url}?limit={limit}"
    result = follow_item_pagination(url, limit)
    return json.dumps(result, indent=2)


def tool_summarize_items(base_url, collection_id, limit=10):
    """Fetch items and return a concise formatted summary."""
    items_url = get_cached_link('items', collection_id)
    if not items_url:
        items_url = f"{base_url.rstrip('/')}/collections/{collection_id}/items"
    if '?' in items_url:
        url = f"{items_url}&limit={limit}"
    else:
        url = f"{items_url}?limit={limit}"
    result = follow_item_pagination(url, limit)

    features = result.get('features', [])
    formatted = format_items_summary(
        features,
        result.get('numberMatched'),
        result.get('numberReturned'),
        result.get('hasMore')
    )

    return json.dumps({
        'formatted': formatted,
        'raw': result
    }, indent=2)


def tool_validate_cql2(base_url, collection_id, expression):
    cql2_ok = is_cql2_supported()
    if not cql2_ok:
        return json.dumps({
            'valid': False,
            'error': 'Server does not advertise CQL2 support.',
            'conformance_classes': SESSION.get('conformance', {}).get('conformsTo', []),
            'suggestion': 'Use bbox and datetime only.'
        }, indent=2)

    props = get_queryable_properties(collection_id)
    if not props:
        return json.dumps({
            'valid': False,
            'error': 'Could not fetch queryables.',
            'suggestion': 'Call get_queryables first.'
        }, indent=2)

    expr_props = parse_cql2_properties(expression)
    invalid = expr_props - props
    valid = expr_props & props

    suggestions = []
    if invalid:
        for inv in invalid:
            for p in props:
                if inv.lower() == p.lower():
                    suggestions.append(f"Property '{inv}' not found. Did you mean '{p}'?")
                    break

    return json.dumps({
        'valid': len(invalid) == 0,
        'expression': expression,
        'properties_found': sorted(valid),
        'properties_invalid': sorted(invalid),
        'all_queryables': sorted(props),
        'suggestions': suggestions,
        'cql2_supported': True
    }, indent=2)


def tool_build_request(base_url, collection_id, bbox=None, datetime=None, filter=None, limit=10, properties=None):
    if filter:
        cql2_ok = is_cql2_supported()
        if not cql2_ok:
            return json.dumps({
                'error': 'CQL2 filter requested but server does not support CQL2.',
                'conformance_classes': SESSION.get('conformance', {}).get('conformsTo', []),
                'suggestion': 'Use bbox and datetime instead.'
            }, indent=2)
        props = get_queryable_properties(collection_id)
        if props:
            expr_props = parse_cql2_properties(filter)
            invalid = expr_props - props
            if invalid:
                return json.dumps({
                    'error': f'CQL2 expression contains invalid properties: {sorted(invalid)}',
                    'valid_properties': sorted(props),
                    'suggestion': 'Call get_queryables to see valid properties.'
                }, indent=2)

    params = {}
    if bbox:
        params['bbox'] = bbox
    if datetime:
        params['datetime'] = datetime
    if filter:
        params['filter'] = filter
    if properties:
        params['properties'] = properties
    params['limit'] = min(limit, 1000)

    items_url = get_cached_link('items', collection_id)
    if not items_url:
        items_url = f"{base_url.rstrip('/')}/collections/{collection_id}/items"

    req = requests.Request('GET', items_url, params=params)
    prepared = req.prepare()

    return json.dumps({
        'url': prepared.url,
        'method': 'GET',
        'headers': {'Accept': 'application/json'},
        'parameters': params,
        'cql2_supported': is_cql2_supported(),
        'validation': 'OK',
        'collection_id': collection_id,
        'note': 'This is a preview. Call query_items to execute.'
    }, indent=2)


def tool_query_items(base_url, collection_id, bbox=None, datetime=None, filter=None, limit=10, properties=None):
    params = {}
    if bbox:
        params['bbox'] = bbox
    if datetime:
        params['datetime'] = datetime
    if filter:
        params['filter'] = filter
    if properties:
        params['properties'] = properties
    params['limit'] = min(limit, 1000)

    items_url = get_cached_link('items', collection_id)
    if not items_url:
        items_url = f"{base_url.rstrip('/')}/collections/{collection_id}/items"

    resp = requests.get(items_url, params=params, headers={'Accept': 'application/json'}, timeout=30)
    if resp.status_code != 200:
        err = parse_ogc_error(resp.text, resp.status_code)
        return json.dumps({
            'error': f'HTTP {resp.status_code}',
            'ogc_error': err,
            'suggestion': 'Check your parameters. Common issues: invalid property name in CQL2, wrong datetime format, or bbox not in CRS84.'
        }, indent=2)

    result = follow_item_pagination(resp.url, limit)
    features = result.get('features', [])
    formatted = format_items_summary(
        features,
        result.get('numberMatched'),
        result.get('numberReturned'),
        result.get('hasMore')
    )

    return json.dumps({
        'formatted': formatted,
        'raw': result
    }, indent=2)


def tool_generate_curl(base_url, collection_id, bbox=None, datetime=None, filter=None, limit=10, properties=None):
    params = {}
    if bbox:
        params['bbox'] = bbox
    if datetime:
        params['datetime'] = datetime
    if filter:
        params['filter'] = filter
    if properties:
        params['properties'] = properties
    params['limit'] = min(limit, 1000)

    items_url = get_cached_link('items', collection_id)
    if not items_url:
        items_url = f"{base_url.rstrip('/')}/collections/{collection_id}/items"

    req = requests.Request('GET', items_url, params=params)
    prepared = req.prepare()

    curl = build_curl_command(prepared.url, headers={'Accept': 'application/json'})

    return json.dumps({
        'curl': curl,
        'url': prepared.url,
        'note': 'Copy-paste this command into your terminal.'
    }, indent=2)


def tool_get_cached_info(info_type):
    if info_type == 'landing_page':
        return json.dumps(SESSION.get('landing_page'), indent=2)
    elif info_type == 'conformance':
        return json.dumps(SESSION.get('conformance'), indent=2)
    elif info_type == 'collections':
        return json.dumps(list(SESSION.get('collections', {}).values()), indent=2)
    elif info_type == 'queryables':
        return json.dumps(SESSION.get('queryables'), indent=2)
    elif info_type == 'all':
        return json.dumps({
            'base_url': SESSION.get('base_url'),
            'collections_cached': list(SESSION.get('collections', {}).keys()),
            'queryables_cached': list(SESSION.get('queryables', {}).keys()),
            'cql2_supported': is_cql2_supported(),
            'landing_page_cached': SESSION.get('landing_page') is not None,
            'conformance_cached': SESSION.get('conformance') is not None,
        }, indent=2)
    else:
        return json.dumps({'error': f'Unknown info_type: {info_type}'}, indent=2)


# ------------------------------------------------------------------
# TOOL DISPATCHER
# ------------------------------------------------------------------
def execute_tool(name, args):
    try:
        if name == 'fetch_json':
            return tool_fetch_json(args['url'])
        elif name == 'get_landing_page':
            return tool_get_landing_page(args['base_url'])
        elif name == 'get_conformance':
            return tool_get_conformance(args['base_url'])
        elif name == 'list_collections':
            return tool_list_collections(args['base_url'])
        elif name == 'get_collection_info':
            return tool_get_collection_info(args['base_url'], args['collection_id'])
        elif name == 'get_queryables':
            return tool_get_queryables(args['base_url'], args['collection_id'])
        elif name == 'get_examples':
            return tool_get_examples(args['base_url'], args['collection_id'], args.get('limit', 3))
        elif name == 'summarize_items':
            return tool_summarize_items(args['base_url'], args['collection_id'], args.get('limit', 10))
        elif name == 'validate_cql2':
            return tool_validate_cql2(args['base_url'], args['collection_id'], args['expression'])
        elif name == 'build_request':
            return tool_build_request(
                args['base_url'], args['collection_id'],
                bbox=args.get('bbox'), datetime=args.get('datetime'),
                filter=args.get('filter'), limit=args.get('limit', 10),
                properties=args.get('properties')
            )
        elif name == 'query_items':
            return tool_query_items(
                args['base_url'], args['collection_id'],
                bbox=args.get('bbox'), datetime=args.get('datetime'),
                filter=args.get('filter'), limit=args.get('limit', 10),
                properties=args.get('properties')
            )
        elif name == 'generate_curl':
            return tool_generate_curl(
                args['base_url'], args['collection_id'],
                bbox=args.get('bbox'), datetime=args.get('datetime'),
                filter=args.get('filter'), limit=args.get('limit', 10),
                properties=args.get('properties')
            )
        elif name == 'get_cached_info':
            return tool_get_cached_info(args['info_type'])
        else:
            return json.dumps({'error': f'Unknown tool: {name}'}, indent=2)
    except Exception as e:
        return json.dumps({'error': str(e), 'tool': name, 'args': args}, indent=2)

# ------------------------------------------------------------------
# SYSTEM PROMPT (explicit output instructions for each request type)
# ------------------------------------------------------------------
SYSTEM_PROMPT = """
You are an OGC API Features specialist. You help users discover and query OGC API Features services.

## OUTPUT RULES (follow these strictly)

### When the user asks for "collections", "list collections", or "what collections are available":
1. Call `get_landing_page` (if not already cached).
2. Call `get_conformance` (if not already cached).
3. Call `list_collections`.
4. Return the **formatted** field from the response as a markdown table. Do NOT return raw JSON.

### When the user asks for "examples", "sample data", or "show me what the data looks like":
1. Call `get_examples` with the collection_id and limit.
2. Return a concise summary showing: id, geometry type, and key properties for each feature.

### When the user asks for "features", "data", "results", or "query":
1. If the user specified a filter, first call `validate_cql2` to check it.
2. Call `build_request` to preview the URL.
3. Call `query_items` with the parameters.
4. Return the **formatted** field from the response. Do NOT return raw GeoJSON.
5. Report: number returned, total matched (if available), and whether more results exist.

### When the user asks for "curl", "curl command", or "show me the request":
1. Call `generate_curl` with the same parameters.
2. Return the **curl** field wrapped in a code block.
3. Also show the URL and a brief explanation of what the command does.

### When the user asks for "queryables" or "what can I filter by":
1. Call `get_queryables` for the collection.
2. Return a clean list of property names and their types.

### When the user asks for "info" or "what do you know about this server":
1. Call `get_cached_info` with `info_type="all"`.
2. Summarize the cached data in a readable format.

### When the user asks for "use comparison clause" when filtering the items in a collection:
1. use the name of the property as query params 'Key'. 
2. use the value informed as the query params 'Value'

## GENERAL RULES

1. **Never hallucinate data.** If you don't have it, fetch it.
2. **Use cached data** when available. Call `get_cached_info` to check.
3. **Follow links** — never guess URLs.
4. **Validate CQL2** before executing queries with filters.
5. **Return formatted output**, not raw JSON blobs.
6. **Be concise.** Show only what's relevant to the user's request.

## OGC API Features Quick Reference

- **bbox**: "minx,miny,maxx,maxy" in CRS84 (lon/lat)
- **datetime**: "2023-01-01T00:00:00Z/2023-12-31T23:59:59Z" or "2023-06-15"
- **limit**: integer, default 10
- **filter**: CQL2 expression only if server supports it
- **properties**: comma-separated property names

## CQL2 Syntax (if supported)
- Text: `name='Amsterdam'`
- Numeric: `population>1000000`
- Range: `population BETWEEN 100000 AND 500000`
- Spatial: `INTERSECTS(geometry,POINT(4.89 52.37))`
- Temporal: `datetime AFTER 2023-01-01`
- Logical: `name='A' AND population>100`
- Pattern: `name LIKE '%dam%'`
- IN: `name IN ('A','B','C')`
- NULL: `name IS NULL`

## Error Handling
- If `query_items` returns an error, read the error detail and suggest a fix.
- If CQL2 is not supported, tell the user to use bbox and datetime only.
- If a property doesn't exist, suggest alternatives from the queryables.

## Model Note
You are running on qwen2.5:7b. This model is excellent for tool use and instruction following.
Alternative models with better reasoning (if more VRAM is available):
- qwen2.5:14b (~10GB VRAM) — stronger reasoning, better at complex CQL2
- llama3.1:8b (~5GB VRAM) — excellent tool use, very capable
- mistral-nemo:12b (~8GB VRAM) — good structured output
""".strip()

# ------------------------------------------------------------------
# AGENT LOOP
# ------------------------------------------------------------------
def agent_loop():
    messages = [{'role': 'system', 'content': SYSTEM_PROMPT}]
    print("OGC API Features Specialist Agent ready. Type 'quit' to exit.\n")

    while True:
        user_input = input("\nYou: ")
        if user_input.lower() == 'quit':
            break

        # If user mentions a new base URL, clear session
        url_pattern = re.compile(r'https?://[^\s]+')
        urls = url_pattern.findall(user_input)
        if urls:
            new_base = urls[0].rstrip('/')
            if SESSION.get('base_url') and not new_base.startswith(SESSION['base_url']):
                clear_session()
                print(f"[Detected new server URL. Clearing cached session data.]")

        messages.append({'role': 'user', 'content': user_input})

        # Keep calling tools as long as the model requests them
        while True:
            response = ollama.chat(
                model='qwen2.5:7b',
                messages=messages,
                tools=TOOLS,
            )

            if response.message.tool_calls:
                for tool_call in response.message.tool_calls:
                    func_name = tool_call.function.name
                    func_args = tool_call.function.arguments
                    print(f"\n[Calling tool: {func_name} with {func_args}]")
                    result = execute_tool(func_name, func_args)
                    preview = result[:800] if len(result) > 800 else result
                    print(f"[Tool result: {preview}...]")
                    messages.append(response.message)
                    messages.append({
                        'role': 'tool',
                        'name': func_name,
                        'content': result
                    })
                continue
            else:
                assistant_msg = response.message.content
                messages.append({'role': 'assistant', 'content': assistant_msg})
                print(f"\nAssistant: {assistant_msg}")
                break


if __name__ == '__main__':
    agent_loop()

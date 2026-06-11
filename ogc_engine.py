"""
ogc_engine.py — Core OGC API Features Engine

A reusable, stateless (or session-aware) engine that:
  - Discovers OGC API Features servers (landing page, conformance, collections)
  - Retrieves queryables and property schemas per collection
  - Builds validated request URIs for web app consumption
  - Executes queries and returns GeoJSON features
  - Supports simple key/value filters AND CQL2 expressions
  - Supports authentication (basic, bearer, apikey) via AuthManager

This is the foundation for the FastAPI server (api_server.py) and the NLU
processor (nlu_processor.py).
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlencode

import requests

from auth_manager import AuthConfig, AuthManager, AuthType

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CQL2_CONFORMANCE_URIS: List[str] = [
    "http://www.opengis.net/spec/cql2/1.0/conf/basic-cql2",
    "http://www.opengis.net/spec/cql2/1.0/conf/cql2-text",
    "http://www.opengis.net/spec/cql2/1.0/conf/cql2-json",
    "http://www.opengis.net/spec/ogcapi-features-3/1.0/conf/filter",
    "http://www.opengis.net/spec/ogcapi-features-3/1.0/conf/cql2-text",
    "http://www.opengis.net/spec/ogcapi-features-3/1.0/conf/cql2-json",
    "http://www.opengis.net/spec/ogcapi-features-3/1.0/conf/basic-cql2",
]

BBOX_CONFORMANCE_URIS: List[str] = [
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/core",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/geojson",
]

DATETIME_CONFORMANCE_URIS: List[str] = [
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/core",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/geojson",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/temporal",
]

DEFAULT_TIMEOUT: int = 30
MAX_ITEMS_LIMIT: int = 1000
MAX_PAGINATION_PAGES: int = 10


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class OgcApiError(Exception):
    """Raised when an OGC API Feature service returns an error."""

    def __init__(self, message: str, status_code: int = 0, detail: str = ""):
        self.status_code = status_code
        self.detail = detail
        super().__init__(message)


class Cql2NotSupportedError(OgcApiError):
    """Raised when CQL2 is used but not supported by the server."""

    def __init__(self, detail: str = "Server does not support CQL2."):
        super().__init__(detail, status_code=400, detail=detail)


class InvalidPropertyError(OgcApiError):
    """Raised when a filter property is not in the collection's queryables."""

    def __init__(self, properties: List[str], valid: List[str]):
        self.invalid_properties = properties
        self.valid_properties = valid
        super().__init__(
            f"Invalid properties: {properties}. Valid: {valid}",
            status_code=400,
            detail=f"Properties {properties} not in queryables",
        )


# ---------------------------------------------------------------------------
# Session  (mutable per-server session cache)
# ---------------------------------------------------------------------------


class OgcApiSession:
    """Caches discovered metadata for a single OGC API Features server."""

    def __init__(self) -> None:
        self.base_url: Optional[str] = None
        self.landing_page: Optional[dict] = None
        self.conformance: Optional[dict] = None
        self.links: Dict[str, str] = {}  # rel -> href from landing page
        self.collections: Dict[str, dict] = {}  # id -> collection object
        self.collection_links: Dict[str, Dict[str, str]] = {}  # id -> {rel -> href}
        self.queryables: Dict[str, dict] = {}  # id -> queryables schema
        self.queryable_names: Dict[str, Set[str]] = {}  # id -> set of property names

    def clear(self) -> None:
        self.base_url = None
        self.landing_page = None
        self.conformance = None
        self.links.clear()
        self.collections.clear()
        self.collection_links.clear()
        self.queryables.clear()
        self.queryable_names.clear()

    def to_dict(self) -> dict:
        """Return a plain dict snapshot for debugging / inspection."""
        return {
            "base_url": self.base_url,
            "landing_page_cached": self.landing_page is not None,
            "conformance_cached": self.conformance is not None,
            "collections_cached": list(self.collections.keys()),
            "queryables_cached": list(self.queryables.keys()),
            "cql2_supported": self._check_any_conformance(CQL2_CONFORMANCE_URIS),
        }

    def _check_any_conformance(self, uris: List[str]) -> bool:
        """Check if any of the given URIs appear in the conformance list."""
        if not self.conformance:
            return False
        classes = self.conformance.get("conformsTo", [])
        if isinstance(classes, str):
            classes = [classes]
        for cls in classes:
            for uri in uris:
                if uri in cls:
                    return True
        return False

    @property
    def cql2_supported(self) -> bool:
        return self._check_any_conformance(CQL2_CONFORMANCE_URIS)

    @property
    def bbox_supported(self) -> bool:
        return self._check_any_conformance(BBOX_CONFORMANCE_URIS)

    @property
    def datetime_supported(self) -> bool:
        return self._check_any_conformance(DATETIME_CONFORMANCE_URIS)


# ---------------------------------------------------------------------------
# OGC API Engine
# ---------------------------------------------------------------------------


class OgcApiEngine:
    """
    Core engine for interacting with OGC API Features services.

    Usage::

        engine = OgcApiEngine()
        caps = engine.get_capabilities("https://demo.pygeoapi.io/master")
        result = engine.query_items(
            "https://demo.pygeoapi.io/master",
            "lakes",
            simple_filters={"name": "Netherlands"},
        )

    With authentication::

        from auth_manager import AuthConfig, AuthType
        config = AuthConfig(auth_type=AuthType.BEARER, token="eyJhbGciOi...")
        engine = OgcApiEngine(auth_config=config)
    """

    def __init__(
        self,
        session: Optional[OgcApiSession] = None,
        auth_config: Optional[AuthConfig] = None,
    ) -> None:
        self.session = session or OgcApiSession()
        self.auth_config = auth_config
        self.auth_manager = AuthManager()

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    def fetch_json(self, url: str, headers: Optional[dict] = None, timeout: int = DEFAULT_TIMEOUT) -> dict:
        """Perform an HTTP GET and return parsed JSON.

        Automatically applies authentication headers if auth_config is set.
        """
        merged_headers = {"Accept": "application/json"}
        if headers:
            merged_headers.update(headers)

        # Apply auth if configured
        if self.auth_config and self.auth_config.auth_type != AuthType.NONE:
            merged_headers = self.auth_manager.apply_auth(merged_headers, self.auth_config)
            # Handle API key as query param if needed
            if self.auth_config.auth_type == AuthType.APIKEY and self.auth_config.apikey_param:
                url = self.auth_manager.apply_apikey_param(url, self.auth_config)

        resp = requests.get(url, headers=merged_headers, timeout=timeout)
        if resp.status_code != 200:
            raise OgcApiError(
                f"HTTP {resp.status_code} for {url}",
                status_code=resp.status_code,
                detail=self._parse_error_detail(resp.text),
            )
        return resp.json()

    @staticmethod
    def _parse_error_detail(text: str) -> str:
        """Extract 'detail' from an OGC API error response."""
        try:
            return json.loads(text).get("detail", text[:300])
        except Exception:
            return text[:300]

    # ------------------------------------------------------------------
    # Link helpers (extracted from ogc_agent.py)
    # ------------------------------------------------------------------

    @staticmethod
    def extract_links(data: dict, rel_filter: Optional[str] = None):
        """Extract links from an OGC API response.

        Returns dict rel->href, or a single href if rel_filter is given.
        When multiple links share the same rel, prefers JSON.
        """
        links = data.get("links", [])
        result: Dict[str, str] = {}
        link_types: Dict[str, str] = {}

        for link in links:
            rel = link.get("rel")
            href = link.get("href")
            link_type = link.get("type", "")
            if not rel or not href:
                continue

            if rel_filter:
                if rel == rel_filter:
                    if "json" in link_type:
                        return href
                    if rel not in result:
                        result[rel] = href
                continue

            # Prefer JSON links
            if rel in result:
                existing = link_types.get(rel, "")
                if "json" in link_type and "json" not in existing:
                    result[rel] = href
                    link_types[rel] = link_type
            else:
                result[rel] = href
                link_types[rel] = link_type

        return result if not rel_filter else result.get(rel_filter)

    def _set_cached_links(self, data: dict, collection_id: Optional[str] = None) -> None:
        """Cache all links from a response."""
        links = self.extract_links(data)
        if collection_id:
            self.session.collection_links[collection_id] = links
        else:
            self.session.links.update(links)

    def _get_cached_link(self, rel: str, collection_id: Optional[str] = None) -> Optional[str]:
        """Get a cached link by rel."""
        if collection_id:
            return self.session.collection_links.get(collection_id, {}).get(rel)
        return self.session.links.get(rel)

    # ------------------------------------------------------------------
    # Pagination helpers
    # ------------------------------------------------------------------

    def _follow_item_pagination(self, url: str, limit: int) -> dict:
        """Follow 'next' links to collect up to `limit` real features."""
        all_features: List[dict] = []
        pages = 0
        current_url = url
        number_matched: Optional[int] = None

        while current_url and pages < MAX_PAGINATION_PAGES and len(all_features) < limit:
            data = self.fetch_json(current_url)
            pages += 1
            if number_matched is None:
                number_matched = data.get("numberMatched")
            features = data.get("features", [])
            all_features.extend(features)

            next_url = None
            for link in data.get("links", []):
                if link.get("rel") == "next":
                    next_url = link.get("href")
                    break
            current_url = next_url

        all_features = all_features[:limit]

        return {
            "type": "FeatureCollection",
            "features": all_features,
            "numberMatched": number_matched,
            "numberReturned": len(all_features),
            "limitRequested": limit,
            "hasMore": current_url is not None,
            "pagesFetched": pages,
        }

    def _follow_collection_pagination(self, url: str) -> dict:
        """Follow 'next' links to collect ALL collections."""
        all_collections: List[dict] = []
        pages = 0
        current_url = url

        while current_url and pages < MAX_PAGINATION_PAGES:
            data = self.fetch_json(current_url)
            pages += 1
            all_collections.extend(data.get("collections", []))

            next_url = None
            for link in data.get("links", []):
                if link.get("rel") == "next":
                    next_url = link.get("href")
                    break
            current_url = next_url

        return {
            "collections": all_collections,
            "numberReturned": len(all_collections),
            "pagesFetched": pages,
            "truncated": current_url is not None,
        }

    # ------------------------------------------------------------------
    # Core discovery methods
    # ------------------------------------------------------------------

    def get_landing_page(self, base_url: str) -> dict:
        """Fetch and cache the landing page of an OGC API Features server."""
        url = base_url.rstrip("/") + "/"
        data = self.fetch_json(url)
        self.session.base_url = base_url.rstrip("/")
        self.session.landing_page = data
        self._set_cached_links(data)
        return data

    def get_conformance(self, base_url: str) -> dict:
        """Fetch and cache conformance classes."""
        url = self._get_cached_link("conformance") or f"{base_url.rstrip('/')}/conformance"
        data = self.fetch_json(url)
        self.session.conformance = data
        return data

    def list_collections(self, base_url: str) -> dict:
        """Get all collections with automatic pagination. Returns formatted + raw."""
        url = self._get_cached_link("collections") or f"{base_url.rstrip('/')}/collections"
        result = self._follow_collection_pagination(url)
        collections = result.get("collections", [])

        for coll in collections:
            cid = coll.get("id")
            if cid:
                self.session.collections[cid] = coll
                self._set_cached_links(coll, cid)

        return {
            "formatted": self._format_collection_list(collections),
            "raw": {
                "collections": collections,
                "numberReturned": len(collections),
                "pagesFetched": result.get("pagesFetched"),
                "truncated": result.get("truncated"),
            },
        }

    def get_collection_info(self, base_url: str, collection_id: str) -> dict:
        """Get detailed info about a specific collection."""
        url = (
            self._get_cached_link("self", collection_id)
            or f"{base_url.rstrip('/')}/collections/{collection_id}"
        )
        data = self.fetch_json(url)
        self.session.collections[collection_id] = data
        self._set_cached_links(data, collection_id)
        return data

    def get_queryables(self, base_url: str, collection_id: str) -> dict:
        """Get queryable (filterable) properties for a collection."""
        url = (
            self._get_cached_link("queryables", collection_id)
            or f"{base_url.rstrip('/')}/collections/{collection_id}/queryables"
        )
        try:
            data = self.fetch_json(url)
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 406:
                data = self.fetch_json(url, headers={"Accept": "application/schema+json"})
            else:
                raise

        self.session.queryables[collection_id] = data
        names: Set[str] = set()
        queryables = data.get("queryables", data.get("properties", {}))
        for name in queryables.keys():
            names.add(name)
        self.session.queryable_names[collection_id] = names
        return data

    # ------------------------------------------------------------------
    # NEW: get_capabilities (unified capabilities response)
    # ------------------------------------------------------------------

    def get_capabilities(self, base_url: str) -> dict:
        """Fetch and return a unified capabilities response.

        This is the ONE call a web app needs to render a layer picker.
        Returns server info, supported features, and all collections with
        their queryable properties.
        """
        # Ensure we have the landing page and conformance
        if self.session.base_url != base_url.rstrip("/"):
            self.session.clear()
            self.get_landing_page(base_url)

        if not self.session.conformance:
            try:
                self.get_conformance(base_url)
            except Exception:
                pass  # Non-fatal — some servers don't expose conformance

        # Get all collections
        coll_result = self.list_collections(base_url)
        collections_raw = coll_result["raw"]["collections"]

        collections_out: List[dict] = []
        for coll in collections_raw:
            cid = coll.get("id", "")
            # Fetch queryables for each collection to get properties
            props: List[str] = []
            geom_type: Optional[str] = None
            queryable = False
            try:
                qdata = self.get_queryables(base_url, cid)
                q_schema = qdata.get("queryables", qdata.get("properties", {}))
                props = list(q_schema.keys())
                # Try to determine geometry type
                for pname, pschema in q_schema.items():
                    if isinstance(pschema, dict):
                        ref = pschema.get("$ref", "")
                        if "geometry" in pname.lower() or "geometry" in ref:
                            geom_type = pschema.get("type", "Geometry")
                            break
                queryable = len(props) > 0
            except Exception:
                props = []
                queryable = False

            # Extract extent
            extent = coll.get("extent", {})
            links_dict = self.extract_links(coll)
            items_url = links_dict.get("items", "")
            queryables_url = links_dict.get(
                "queryables",
                links_dict.get("http://www.opengis.net/def/rel/ogc/1.0/queryables", ""),
            )

            collections_out.append(
                {
                    "id": cid,
                    "title": coll.get("title", "") or cid,
                    "description": (coll.get("description", "") or "")[:200],
                    "queryable": queryable,
                    "properties": props,
                    "geometry_type": geom_type or "Unknown",
                    "crs": "EPSG:4326",
                    "extent": extent,
                    "links": {"items": items_url, "queryables": queryables_url},
                }
            )

        return {
            "server": {
                "base_url": self.session.base_url or base_url,
                "title": (self.session.landing_page or {}).get("title", ""),
                "description": (self.session.landing_page or {}).get("description", ""),
                "conformance": (self.session.conformance or {}).get("conformsTo", []),
                "cql2_supported": self.session.cql2_supported,
                "bbox_supported": self.session.bbox_supported,
                "datetime_supported": self.session.datetime_supported,
            },
            "collections": collections_out,
            "total_collections": len(collections_out),
        }

    # ------------------------------------------------------------------
    # NEW: get_collection_properties (detailed property summary)
    # ------------------------------------------------------------------

    def get_collection_properties(self, base_url: str, collection_id: str) -> dict:
        """Return a detailed property summary for a collection.

        Returns property names, types, descriptions, and whether they are
        sortable or filterable.
        """
        qdata = self.get_queryables(base_url, collection_id)
        schema = qdata.get("queryables", qdata.get("properties", {}))

        properties_out: List[dict] = []
        for prop_name, prop_schema in schema.items():
            if isinstance(prop_schema, dict):
                properties_out.append(
                    {
                        "name": prop_name,
                        "type": prop_schema.get("type", "string"),
                        "title": prop_schema.get("title", ""),
                        "description": prop_schema.get("description", ""),
                        "format": prop_schema.get("format"),
                        "enum": prop_schema.get("enum"),
                        "nullable": prop_schema.get("nullable", True),
                    }
                )

        # Also fetch a few example features to show actual values
        examples: List[dict] = []
        try:
            raw = self.get_examples(base_url, collection_id, limit=3)
            for feat in raw.get("features", []):
                examples.append(
                    {
                        "id": feat.get("id"),
                        "geometry_type": feat.get("geometry", {}).get("type") if feat.get("geometry") else None,
                        "properties": self._summarize_properties(feat.get("properties", {}), 8),
                    }
                )
        except Exception:
            pass

        return {
            "collection_id": collection_id,
            "total_properties": len(properties_out),
            "properties": properties_out,
            "example_features": examples,
        }

    # ------------------------------------------------------------------
    # NEW: Simple key/value filtering + enhanced build_request
    # ------------------------------------------------------------------

    def build_request(
        self,
        base_url: str,
        collection_id: str,
        *,
        simple_filters: Optional[Dict[str, str]] = None,
        bbox: Optional[str] = None,
        datetime: Optional[str] = None,
        filter: Optional[str] = None,
        limit: int = 10,
        properties: Optional[str] = None,
        sortby: Optional[str] = None,
    ) -> dict:
        """Build and validate an OGC API Features request URL without executing it.

        Returns a standardized response with the URI and validation status
        that web apps can consume directly.
        """
        params: Dict[str, Any] = {}

        # -- simple key/value filters (NEW) --
        if simple_filters:
            for k, v in simple_filters.items():
                params[k] = v

        # -- spatial filter --
        if bbox:
            params["bbox"] = bbox

        # -- temporal filter --
        if datetime:
            params["datetime"] = datetime

        # -- CQL2 filter (requires validation) --
        if filter:
            if not self.session.cql2_supported:
                return {
                    "error": "CQL2 filter requested but server does not support CQL2.",
                    "conformance_classes": (self.session.conformance or {}).get("conformsTo", []),
                    "suggestion": "Use simple_filters, bbox, and datetime instead.",
                }

            # Validate properties in expression
            props = self._get_queryable_properties(collection_id)
            if props:
                expr_props = self._parse_cql2_properties(filter)
                invalid = expr_props - props
                if invalid:
                    return {
                        "error": f"CQL2 expression contains invalid properties: {sorted(invalid)}",
                        "valid_properties": sorted(props),
                        "suggestion": "Call get_queryables to see valid properties.",
                    }
            params["filter-lang"] = "cql2-text"
            params["filter"] = filter

        # -- property selection --
        if properties:
            params["properties"] = properties

        # -- sorting --
        if sortby:
            params["sortby"] = sortby

        # -- limit --
        params["limit"] = min(limit, MAX_ITEMS_LIMIT)

        # Build URL
        items_url = self._get_cached_link("items", collection_id)
        if not items_url:
            items_url = f"{base_url.rstrip('/')}/collections/{collection_id}/items"

        if params:
            items_url += ("&" if "?" in items_url else "?") + urlencode(params, doseq=True)

        return {
            "request_uri": items_url,
            "method": "GET",
            "headers": {"Accept": "application/geo+json"},
            "parameters": params,
            "collection_id": collection_id,
            "base_url": base_url,
            "cql2_supported": self.session.cql2_supported,
            "supports_pagination": True,
            "limit": limit,
            "validation": "OK",
        }

    # ------------------------------------------------------------------
    # Query execution
    # ------------------------------------------------------------------

    def query_items(
        self,
        base_url: str,
        collection_id: str,
        *,
        simple_filters: Optional[Dict[str, str]] = None,
        bbox: Optional[str] = None,
        datetime: Optional[str] = None,
        filter: Optional[str] = None,
        limit: int = 10,
        properties: Optional[str] = None,
        sortby: Optional[str] = None,
    ) -> dict:
        """Execute a query on a collection and return real GeoJSON features.

        Returns both a formatted summary for humans and raw GeoJSON for web apps.
        """
        # Build and validate the request (includes CQL2 property validation)
        req = self.build_request(
            base_url, collection_id,
            simple_filters=simple_filters, bbox=bbox, datetime=datetime,
            filter=filter, limit=limit, properties=properties, sortby=sortby,
        )
        if "error" in req:
            raise OgcApiError(
                req["error"],
                status_code=400,
                detail=req.get("suggestion", ""),
            )

        items_url = req["request_uri"]

        # Build request headers with auth
        request_headers = {"Accept": "application/geo+json"}
        if self.auth_config and self.auth_config.auth_type != AuthType.NONE:
            request_headers = self.auth_manager.apply_auth(request_headers, self.auth_config)
            # Handle API key as query param if needed
            if self.auth_config.auth_type == AuthType.APIKEY and self.auth_config.apikey_param:
                items_url = self.auth_manager.apply_apikey_param(items_url, self.auth_config)

        resp = requests.get(
            items_url,
            headers=request_headers,
            timeout=DEFAULT_TIMEOUT,
        )

        if resp.status_code != 200:
            err_detail = self._parse_error_detail(resp.text)
            raise OgcApiError(
                f"Query failed: HTTP {resp.status_code}",
                status_code=resp.status_code,
                detail=err_detail,
            )

        result = self._follow_item_pagination(resp.url, limit)
        features = result.get("features", [])

        return {
            "type": "FeatureCollection",
            "features": features,
            "numberMatched": result.get("numberMatched"),
            "numberReturned": result.get("numberReturned"),
            "hasMore": result.get("hasMore"),
            "formatted": self._format_items_summary(features, result.get("numberMatched"), result.get("numberReturned"), result.get("hasMore")),
            "request_url": str(resp.url),
        }

    def get_examples(self, base_url: str, collection_id: str, limit: int = 3) -> dict:
        """Return a few real GeoJSON feature examples from a collection."""
        items_url = self._get_cached_link("items", collection_id)
        if not items_url:
            items_url = f"{base_url.rstrip('/')}/collections/{collection_id}/items"
        sep = "&" if "?" in items_url else "?"
        url = f"{items_url}{sep}limit={limit}"
        return self._follow_item_pagination(url, limit)

    # ------------------------------------------------------------------
    # CQL2 validation helpers
    # ------------------------------------------------------------------

    def validate_cql2(self, base_url: str, collection_id: str, expression: str) -> dict:
        """Validate a CQL2 filter expression against the collection's queryables."""
        if not self.session.cql2_supported:
            return {
                "valid": False,
                "error": "Server does not advertise CQL2 support.",
                "conformance_classes": (self.session.conformance or {}).get("conformsTo", []),
                "suggestion": "Use simple_filters, bbox, and datetime only.",
            }

        props = self._get_queryable_properties(collection_id)
        if not props:
            return {
                "valid": False,
                "error": "Could not fetch queryables.",
                "suggestion": "Call get_queryables first.",
            }

        expr_props = self._parse_cql2_properties(expression)
        invalid = expr_props - props
        valid = expr_props & props

        suggestions: List[str] = []
        if invalid:
            for inv in invalid:
                for p in props:
                    if inv.lower() == p.lower():
                        suggestions.append(f"Property '{inv}' not found. Did you mean '{p}'?")
                        break

        return {
            "valid": len(invalid) == 0,
            "expression": expression,
            "properties_found": sorted(valid),
            "properties_invalid": sorted(invalid),
            "all_queryables": sorted(props),
            "suggestions": suggestions,
            "cql2_supported": True,
        }

    # ------------------------------------------------------------------
    # Curl generation
    # ------------------------------------------------------------------

    def generate_curl(
        self,
        base_url: str,
        collection_id: str,
        *,
        simple_filters: Optional[Dict[str, str]] = None,
        bbox: Optional[str] = None,
        datetime: Optional[str] = None,
        filter: Optional[str] = None,
        limit: int = 10,
        properties: Optional[str] = None,
    ) -> dict:
        """Generate a ready-to-paste curl command."""
        result = self.build_request(
            base_url,
            collection_id,
            simple_filters=simple_filters,
            bbox=bbox,
            datetime=datetime,
            filter=filter,
            limit=limit,
            properties=properties,
        )
        url = result.get("request_uri", "")
        curl_parts = ["curl", "-H", "Accept: application/json", url]
        return {
            "curl": " ".join(curl_parts),
            "url": url,
            "method": "GET",
            "note": "Copy-paste this command into your terminal.",
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_queryable_properties(self, collection_id: str) -> Set[str]:
        """Get cached queryable property names, fetching if needed."""
        if collection_id in self.session.queryable_names:
            return self.session.queryable_names[collection_id]

        if not self.session.base_url:
            return set()

        try:
            self.get_queryables(self.session.base_url, collection_id)
            return self.session.queryable_names.get(collection_id, set())
        except Exception:
            return set()

    @staticmethod
    def _parse_cql2_properties(expression: str) -> Set[str]:
        """Extract potential property names from a CQL2 expression."""
        properties: Set[str] = set()
        patterns = [
            r"(\w+)\s*=",
            r"(\w+)\s*<>",
            r"(\w+)\s*<=",
            r"(\w+)\s*>=",
            r"(\w+)\s*<",
            r"(\w+)\s*>",
            r"(\w+)\s+LIKE",
            r"(\w+)\s+BETWEEN",
            r"(\w+)\s+IN\s*\(",
            r"(\w+)\s+IS\s+NULL",
            r"(\w+)\s+IS\s+NOT\s+NULL",
            r"INTERSECTS\s*\((\w+)",
            r"(\w+)\s+AFTER",
            r"(\w+)\s+BEFORE",
            r"(\w+)\s+DURING",
        ]
        for pattern in patterns:
            matches = re.findall(pattern, expression, re.IGNORECASE)
            properties.update(matches)
        return properties

    @staticmethod
    def _summarize_properties(props: dict, max_items: int = 5) -> dict:
        """Summarize a feature's properties, truncating long values."""
        out = {}
        for k, v in list(props.items())[:max_items]:
            if isinstance(v, (dict, list)):
                v = json.dumps(v)
            v_str = str(v)
            if len(v_str) > 40:
                v_str = v_str[:40] + "..."
            out[k] = v_str
        return out

    # ------------------------------------------------------------------
    # Formatting helpers (reused from ogc_agent.py)
    # ------------------------------------------------------------------

    @staticmethod
    def _format_collection_list(collections: List[dict]) -> str:
        """Return a clean, formatted list of collections as a markdown table."""
        lines = [
            "## Collections",
            "",
            "| # | ID | Title | Description | Items URL | Queryables URL |",
            "|---|----|-------|-------------|-----------|----------------|",
        ]
        for i, coll in enumerate(collections, 1):
            cid = coll.get("id", "N/A")
            title = coll.get("title", "") or cid
            desc = coll.get("description", "")
            if desc:
                desc = desc[:60] + "..." if len(desc) > 60 else desc
            else:
                desc = "—"

            links = OgcApiEngine.extract_links(coll)
            items_url = links.get("items", "")
            queryables_url = links.get("queryables", "") or links.get(
                "http://www.opengis.net/def/rel/ogc/1.0/queryables", ""
            )

            lines.append(f"| {i} | `{cid}` | {title} | {desc} | `{items_url}` | `{queryables_url}` |")

        lines.append("")
        lines.append(f"**Total collections: {len(collections)}**")
        return "\n".join(lines)

    @staticmethod
    def _format_feature_summary(feature: dict, max_props: int = 5) -> str:
        """Format a single feature as a concise summary string."""
        fid = feature.get("id", "N/A")
        geom = feature.get("geometry", {})
        geom_type = geom.get("type", "None") if geom else "None"
        props = feature.get("properties", {})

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

    @staticmethod
    def _format_items_summary(
        features: List[dict],
        number_matched: Optional[int],
        number_returned: int,
        has_more: bool,
    ) -> str:
        """Return a concise, formatted summary of features."""
        lines = [f"**Results: {number_returned} features returned**"]
        if number_matched is not None:
            lines.append(f"**Total matched: {number_matched}**")
        if has_more:
            lines.append("*(More results available via pagination)*")
        lines.append("")

        for feat in features:
            lines.append(OgcApiEngine._format_feature_summary(feat))

        lines.append("")
        lines.append(f"*Showing {len(features)} features.*")
        return "\n".join(lines)

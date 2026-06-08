#!/usr/bin/env python3
"""
cli_test.py — CLI for testing the OGC API Engine directly (without LLM).

Usage:
    # Get server capabilities (landing, conformance, collections, properties)
    python cli_test.py --url https://demo.pygeoapi.io/master --capabilities

    # List all collections
    python cli_test.py --url https://demo.pygeoapi.io/master --collections

    # Get collection properties
    python cli_test.py --url https://demo.pygeoapi.io/master --properties lakes

    # Simple key/value filter
    python cli_test.py --url https://demo.pygeoapi.io/master --query lakes --filter "name=Netherlands"

    # CQL2 filter
    python cli_test.py --url https://demo.pygeoapi.io/master --query lakes --cql2 "name='Netherlands'"

    # Spatial + temporal filter
    python cli_test.py --url https://demo.pygeoapi.io/master --query obs --bbox "5,50,6,51" --datetime "2020-01-01/2020-12-31"

    # Build URL only (no execute)
    python cli_test.py --url https://demo.pygeoapi.io/master --build-url lakes --filter "name=Netherlands"

    # Get 5 examples from a collection
    python cli_test.py --url https://demo.pygeoapi.io/master --examples lakes --limit 5
"""

import argparse
import json
import sys
from ogc_engine import OgcApiEngine, OgcApiError


def pretty(data: dict) -> str:
    """Return JSON with consistent indentation."""
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


def cmd_capabilities(args: argparse.Namespace, engine: OgcApiEngine) -> None:
    """Fetch and display unified capabilities."""
    print(f"\n🔍 Fetching capabilities from: {args.url}\n")
    result = engine.get_capabilities(args.url)
    print(pretty(result))


def cmd_collections(args: argparse.Namespace, engine: OgcApiEngine) -> None:
    """List all collections."""
    print(f"\n📋 Listing collections from: {args.url}\n")
    result = engine.list_collections(args.url)
    print(result["formatted"])


def cmd_properties(args: argparse.Namespace, engine: OgcApiEngine) -> None:
    """Show property summary for a collection."""
    print(f"\n🔎 Properties for collection '{args.properties}':\n")
    result = engine.get_collection_properties(args.url, args.properties)
    print(pretty(result))


def cmd_query(args: argparse.Namespace, engine: OgcApiEngine) -> None:
    """Execute a query with optional filters."""
    print(f"\n📊 Querying collection '{args.query}':\n")

    # Parse simple key/value filters (format: key=value,key2=value2)
    simple_filters = None
    if args.filter:
        simple_filters = {}
        for pair in args.filter.split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                simple_filters[k.strip()] = v.strip()

    try:
        result = engine.query_items(
            args.url,
            args.query,
            simple_filters=simple_filters,
            bbox=args.bbox,
            datetime=args.datetime,
            filter=args.cql2,
            limit=args.limit,
        )
        print(result.get("formatted", pretty(result)))
        print(f"\n🔗 Request URL: {result.get('request_url', 'N/A')}")
    except OgcApiError as e:
        print(f"❌ Error: {e}")
        sys.exit(1)


def cmd_build_url(args: argparse.Namespace, engine: OgcApiEngine) -> None:
    """Build and validate a request URL without executing it."""
    print(f"\n🔗 Building URL for collection '{args.build_url}':\n")

    simple_filters = None
    if args.filter:
        simple_filters = {}
        for pair in args.filter.split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                simple_filters[k.strip()] = v.strip()

    result = engine.build_request(
        args.url,
        args.build_url,
        simple_filters=simple_filters,
        bbox=args.bbox,
        datetime=args.datetime,
        filter=args.cql2,
        limit=args.limit,
    )
    print(pretty(result))


def cmd_examples(args: argparse.Namespace, engine: OgcApiEngine) -> None:
    """Fetch real examples from a collection."""
    print(f"\n📦 Examples from collection '{args.examples}' (limit={args.limit}):\n")
    result = engine.get_examples(args.url, args.examples, limit=args.limit)
    features = result.get("features", [])
    for feat in features:
        fid = feat.get("id", "N/A")
        geom = feat.get("geometry", {})
        gtype = geom.get("type", "N/A") if geom else "N/A"
        props = feat.get("properties", {})
        print(f"  • id={fid} | geom={gtype} | props={json.dumps(props, default=str)[:120]}")
    print(f"\nTotal: {len(features)} features")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="OGC API Features Engine CLI Test",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--url", required=True, help="Base URL of the OGC API Features server")

    # Modes (mutually exclusive)
    mode = parser.add_argument_group("mode (choose one)")
    mode.add_argument("--capabilities", action="store_true", help="Get unified server capabilities")
    mode.add_argument("--collections", action="store_true", help="List all collections")
    mode.add_argument("--properties", metavar="COLLECTION_ID", help="Get property summary for a collection")
    mode.add_argument("--query", metavar="COLLECTION_ID", help="Query a collection (execute)")
    mode.add_argument("--build-url", metavar="COLLECTION_ID", help="Build request URL (no execute)")
    mode.add_argument("--examples", metavar="COLLECTION_ID", help="Get example features")

    # Optional filters
    parser.add_argument("--filter", help='Simple key=value filters (comma-separated: "name=X,type=Y")')
    parser.add_argument("--cql2", help="CQL2 filter expression")
    parser.add_argument("--bbox", help='Spatial extent: "minx,miny,maxx,maxy"')
    parser.add_argument("--datetime", help='Temporal extent: "2023-01-01/2023-12-31"')
    parser.add_argument("--limit", type=int, default=10, help="Max features to return (default: 10)")
    parser.add_argument("--no-cache", action="store_true", help="Clear cached session before running")

    args = parser.parse_args()

    # Validate that exactly one mode is selected
    modes = [args.capabilities, args.collections, args.properties, args.query, args.build_url, args.examples]
    if sum(1 for m in modes if m) != 1:
        parser.print_help()
        print("\n❌ Please specify exactly one mode: --capabilities, --collections, --properties, --query, --build-url, or --examples")
        sys.exit(1)

    engine = OgcApiEngine()

    if args.no_cache:
        engine.session.clear()

    try:
        if args.capabilities:
            cmd_capabilities(args, engine)
        elif args.collections:
            cmd_collections(args, engine)
        elif args.properties:
            cmd_properties(args, engine)
        elif args.query:
            cmd_query(args, engine)
        elif args.build_url:
            cmd_build_url(args, engine)
        elif args.examples:
            cmd_examples(args, engine)
    except OgcApiError as e:
        print(f"\n❌ OGC API Error ({e.status_code}): {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Unexpected Error: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

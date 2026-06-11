"""
chat_agent.py — Interactive Conversational Agent for OGC API Features

A stateful, multi-turn conversational agent that guides users through:
  1. Connecting to a server (base URL + optional auth)
  2. Discovering collections
  3. Understanding queryable properties
  4. Building and executing queries
  5. Presenting results with the request used

Usage::

    from chat_agent import ChatAgent

    agent = ChatAgent()
    result = agent.process_message(session_id="abc123", message="Show me castles")
    # result == {"session_id": "abc123", "response": "What is the base URL?", ...}

    result = agent.process_message(session_id="abc123", message="https://demo.pygeoapi.io/master")
    # result == {"session_id": "abc123", "response": "Connected! Found 17 collections...", ...}
"""

from __future__ import annotations

import json
import logging
import re
from enum import Enum
from typing import Any, Dict, List, Optional

from auth_manager import AuthConfig, AuthManager, AuthType
from ogc_engine import OgcApiEngine, OgcApiError

logger = logging.getLogger("ogc.chat_agent")


# ---------------------------------------------------------------------------
# Conversation states
# ---------------------------------------------------------------------------


class ChatState(Enum):
    """States in the conversation flow."""

    IDLE = "idle"
    NEED_BASE_URL = "need_base_url"
    NEED_COLLECTION = "need_collection"
    NEED_PROPERTIES = "need_properties"
    NEED_AUTH = "need_auth"
    READY = "ready"
    COMPLETE = "complete"


# ---------------------------------------------------------------------------
# Chat session
# ---------------------------------------------------------------------------


class ChatSession:
    """Persistent conversation state for a single user session."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.state = ChatState.IDLE
        self.base_url: Optional[str] = None
        self.collection_id: Optional[str] = None
        self.collections_cache: Optional[List[dict]] = None
        self.queryables_cache: Optional[dict] = None
        self.queryables_names: Optional[List[str]] = None
        self.auth_config: Optional[AuthConfig] = None
        self.auth_detection: Optional[dict] = None
        self.user_intent: Optional[str] = None
        self.last_request_url: Optional[str] = None
        self.last_response: Optional[dict] = None
        self.message_history: List[Dict[str, str]] = []


# ---------------------------------------------------------------------------
# Chat agent
# ---------------------------------------------------------------------------


class ChatAgent:
    """
    Interactive conversational agent for OGC API Features.

    Guides users through discovery, query building, and execution via
    a multi-turn conversation. Each message is processed in the context
    of the current conversation state.
    """

    def __init__(self, model: str = "qwen2.5-coder:7b"):
        self.model = model
        self.auth_manager = AuthManager()
        self.sessions: Dict[str, ChatSession] = {}

    def process_message(self, session_id: str, message: str) -> dict:
        """
        Process a user message and return the agent's response.

        Args:
            session_id: Unique session identifier. Creates new session if not found.
            message: The user's natural language message.

        Returns:
            dict with keys:
                session_id, response, state, collections, queryables,
                features, request_used, auth_required, auth_type
        """
        session = self._get_or_create_session(session_id)
        session.message_history.append({"role": "user", "content": message})

        # Route to appropriate handler based on state
        handlers = {
            ChatState.IDLE: self._handle_idle,
            ChatState.NEED_BASE_URL: self._handle_base_url,
            ChatState.NEED_COLLECTION: self._handle_collection,
            ChatState.NEED_PROPERTIES: self._handle_properties,
            ChatState.NEED_AUTH: self._handle_auth,
            ChatState.READY: self._handle_ready,
            ChatState.COMPLETE: self._handle_complete,
        }

        handler = handlers.get(session.state, self._handle_idle)
        result = handler(session, message)

        session.message_history.append({"role": "assistant", "content": result.get("response", "")})
        return result

    # ------------------------------------------------------------------
    # State handlers
    # ------------------------------------------------------------------

    def _handle_idle(self, session: ChatSession, message: str) -> dict:
        """Initial state: extract intent and check for URL."""
        url = self._extract_url(message)
        if url:
            session.base_url = url
            session.user_intent = message
            return self._connect_to_server(session)

        # No URL provided, ask for it
        session.state = ChatState.NEED_BASE_URL
        session.user_intent = message
        return self._make_response(
            session,
            "I'd like to help you query an OGC API Features service.\n\n"
            "What is the base URL of the service?\n"
            "(e.g., `https://demo.pygeoapi.io/master`)",
        )

    def _handle_base_url(self, session: ChatSession, message: str) -> dict:
        """User provides the base URL."""
        url = self._extract_url(message)
        if not url:
            return self._make_response(
                session,
                "I couldn't detect a valid URL. Please provide the base URL "
                "of the OGC API Features service.\n"
                "(e.g., `https://demo.pygeoapi.io/master`)",
            )

        session.base_url = url
        session.user_intent = message
        return self._connect_to_server(session)

    def _handle_collection(self, session: ChatSession, message: str) -> dict:
        """User selects a collection."""
        msg = message.lower().strip()

        # Handle "list" command
        if msg in ("list", "all", "show all", "show collections", "ls"):
            return self._show_collections_list(session)

        # Handle "capabilities" or "info" command
        if msg in ("capabilities", "info", "server info", "status"):
            return self._show_capabilities(session)

        # Try to match collection from user message
        collection_id = self._match_collection(message, session.collections_cache or [])
        if not collection_id:
            return self._make_response(
                session,
                f"I couldn't find a collection matching `{message}`.\n"
                "Please provide a valid collection ID, or type `list` to see all collections.",
            )

        session.collection_id = collection_id
        return self._fetch_queryables(session)

    def _handle_properties(self, session: ChatSession, message: str) -> dict:
        """User specifies filters or asks to see all items."""
        msg = message.lower().strip()

        # Handle "all" or "show all"
        if msg in ("all", "show all", "everything", "no filter"):
            return self._execute_query(session, {})

        # Handle "list" to go back to collections
        if msg in ("list", "collections", "back"):
            session.state = ChatState.NEED_COLLECTION
            return self._show_collections_list(session)

        # Use NLU to interpret the filter request
        nlu_result = self._interpret_filters(session, message)
        return self._execute_query(session, nlu_result)

    def _handle_auth(self, session: ChatSession, message: str) -> dict:
        """User provides auth credentials."""
        auth_config = self._parse_auth_input(message, session.auth_detection)
        session.auth_config = auth_config

        # Retry connection with auth
        return self._connect_to_server(session)

    def _handle_ready(self, session: ChatSession, message: str) -> dict:
        """All info gathered, execute the query."""
        return self._handle_properties(session, message)

    def _handle_complete(self, session: ChatSession, message: str) -> dict:
        """Query already executed. Handle follow-up questions."""
        msg = message.lower().strip()

        if any(word in msg for word in ("new", "start over", "different", "reset")):
            session.state = ChatState.NEED_COLLECTION
            return self._make_response(
                session,
                "Let's start a new query. Which collection would you like to explore?",
                collections=session.collections_cache,
            )

        if msg in ("list", "collections", "all collections"):
            session.state = ChatState.NEED_COLLECTION
            return self._show_collections_list(session)

        if msg in ("same", "again", "repeat", "retry"):
            return self._execute_query(session, {})

        # Default: treat as a new filter on the same collection
        return self._handle_properties(session, message)

    # ------------------------------------------------------------------
    # Core actions
    # ------------------------------------------------------------------

    def _connect_to_server(self, session: ChatSession) -> dict:
        """Connect to the server, detect auth, fetch collections."""
        # Step 1: Detect auth
        auth_result = self.auth_manager.detect_auth(session.base_url)
        session.auth_detection = auth_result

        if auth_result["auth_required"] and not session.auth_config:
            session.state = ChatState.NEED_AUTH
            prompt = self.auth_manager.format_auth_prompt(auth_result)
            return self._make_response(session, prompt, auth_required=True, auth_type=auth_result.get("detected_type"))

        # Step 2: Fetch landing page and collections
        engine = self._get_engine(session)
        try:
            engine.get_landing_page(session.base_url)
            caps = engine.get_capabilities(session.base_url)
            session.collections_cache = caps.get("collections", [])
        except OgcApiError as e:
            return self._make_response(
                session,
                f"Error connecting to server: {str(e)}\n\n"
                f"Please check the URL and try again.",
            )
        except Exception as e:
            logger.exception("Error connecting to server")
            return self._make_response(
                session,
                f"Unexpected error connecting to server: {str(e)}\n\n"
                f"Please check the URL and try again.",
            )

        # Step 3: Use NL to find best collection match
        server_title = caps.get("server", {}).get("title", session.base_url)
        collection_suggestion = self._suggest_collection(
            session.user_intent or "", session.collections_cache
        )

        session.state = ChatState.NEED_COLLECTION

        response = f"Connected to **{server_title}** ({len(session.collections_cache)} collections).\n\n"

        if collection_suggestion:
            response += (
                f"Based on your request, I suggest **{collection_suggestion}**.\n"
                "Would you like to query this collection, or type `list` to see all collections?"
            )
        else:
            # Show first few collections
            coll_list = self._format_collections_summary(session.collections_cache)
            response += f"Available collections:\n{coll_list}\n\n"
            response += "Which collection would you like to query?"

        return self._make_response(
            session,
            response,
            collections=session.collections_cache,
            auth_required=auth_result["auth_required"],
            auth_type=auth_result.get("detected_type"),
        )

    def _fetch_queryables(self, session: ChatSession) -> dict:
        """Fetch queryable properties for the selected collection."""
        engine = self._get_engine(session)
        try:
            queryables = engine.get_queryables(session.base_url, session.collection_id)
            session.queryables_cache = queryables
            session.queryables_names = sorted(
                queryables.get("queryables", queryables.get("properties", {})).keys()
            )
        except OgcApiError:
            session.queryables_names = []
        except Exception:
            logger.exception("Error fetching queryables")
            session.queryables_names = []

        session.state = ChatState.NEED_PROPERTIES

        response = f"Collection **{session.collection_id}** selected.\n\n"

        if session.queryables_names:
            response += f"This collection has **{len(session.queryables_names)} queryable properties**:\n"
            for name in session.queryables_names[:15]:
                response += f"  - `{name}`\n"
            if len(session.queryables_names) > 15:
                response += f"  ... and {len(session.queryables_names) - 15} more\n"
            response += (
                "\nWould you like to filter by specific properties?\n"
                "(e.g., `provincie = Gelderland` or type `all` to see everything)"
            )
        else:
            response += (
                "This collection has no queryable properties.\n"
                "Would you like to see all items? (type `all`)"
            )

        return self._make_response(session, response, queryables=session.queryables_names)

    def _execute_query(self, session: ChatSession, nlu_result: dict) -> dict:
        """Execute the query and return results."""
        engine = self._get_engine(session)

        try:
            result = engine.query_items(
                session.base_url,
                session.collection_id,
                simple_filters=nlu_result.get("simple_filters"),
                bbox=nlu_result.get("bbox"),
                datetime=nlu_result.get("datetime"),
                filter=nlu_result.get("cql2_filter"),
                limit=nlu_result.get("limit", 10),
                properties=nlu_result.get("properties"),
            )

            session.last_request_url = result.get("request_url")
            session.last_response = result
            session.state = ChatState.COMPLETE

            # Format response
            features = result.get("features", [])
            number_matched = result.get("numberMatched", len(features))
            request_url = result.get("request_url", "N/A")

            response = f"**Results for {session.collection_id}:**\n\n"
            response += f"Found **{number_matched}** features, showing **{len(features)}**.\n\n"

            # Show first few features
            for feat in features[:5]:
                props = feat.get("properties", {})
                fid = feat.get("id", "N/A")
                props_str = json.dumps(props, default=str)
                if len(props_str) > 120:
                    props_str = props_str[:117] + "..."
                response += f"  - **id={fid}** | {props_str}\n"

            if len(features) > 5:
                response += f"  ... and {len(features) - 5} more features\n"

            response += f"\n**Request used:**\n`{request_url}`\n\n"
            response += "Type `new` for a new query, `list` to switch collections, or ask another question."

            return self._make_response(
                session,
                response,
                features=features,
                request_used=request_url,
            )

        except OgcApiError as e:
            session.state = ChatState.NEED_PROPERTIES
            return self._make_response(
                session,
                f"Error executing query: {str(e)}\n\n"
                f"Please check your filters and try again, or type `all` to see everything.",
            )
        except Exception as e:
            logger.exception("Error executing query")
            session.state = ChatState.NEED_PROPERTIES
            return self._make_response(
                session,
                f"Unexpected error: {str(e)}\n\nPlease try again.",
            )

    def _show_collections_list(self, session: ChatSession) -> dict:
        """Show the full list of collections."""
        if not session.collections_cache:
            return self._make_response(session, "No collections available. Please connect to a server first.")

        session.state = ChatState.NEED_COLLECTION
        coll_list = self._format_collections_full(session.collections_cache)

        response = f"**Available collections ({len(session.collections_cache)}):**\n\n{coll_list}\n\n"
        response += "Which collection would you like to query?"

        return self._make_response(session, response, collections=session.collections_cache)

    def _show_capabilities(self, session: ChatSession) -> dict:
        """Show server capabilities."""
        engine = self._get_engine(session)
        try:
            caps = engine.get_capabilities(session.base_url)
            server = caps.get("server", {})

            response = f"**Server: {server.get('title', session.base_url)}**\n\n"
            response += f"Base URL: `{session.base_url}`\n"
            response += f"Collections: {caps.get('total_collections', 0)}\n"
            response += f"CQL2 support: {server.get('cql2_supported', False)}\n"
            response += f"BBox support: {server.get('bbox_supported', False)}\n"
            response += f"Datetime support: {server.get('datetime_supported', False)}\n"

            if session.auth_config:
                response += f"Authentication: {session.auth_config.auth_type.value}\n"

            return self._make_response(session, response)
        except Exception as e:
            return self._make_response(session, f"Error fetching capabilities: {str(e)}")

    # ------------------------------------------------------------------
    # NL interpretation
    # ------------------------------------------------------------------

    def _interpret_filters(self, session: ChatSession, message: str) -> dict:
        """Use NLU to interpret filter request from user message."""
        if not session.queryables_cache:
            return {}

        try:
            from nlu_processor import OgcNluInterpreter

            interpreter = OgcNluInterpreter(model=self.model)
            result = interpreter.interpret_for_collection(
                text=message,
                collection_id=session.collection_id,
                collection_info={},
                queryables_data=session.queryables_cache,
                engine=self._get_engine(session),
            )
            return result
        except Exception as e:
            logger.exception("NLU interpretation failed")
            return {}

    def _suggest_collection(self, user_intent: str, collections: List[dict]) -> Optional[str]:
        """Suggest the best collection based on user intent."""
        if not collections:
            return None

        intent_lower = user_intent.lower()

        # First try simple keyword matching
        for coll in collections:
            cid = coll.get("id", "").lower()
            title = (coll.get("title", "") or "").lower()
            if cid in intent_lower or title in intent_lower:
                return coll.get("id")

        # Try word overlap
        intent_words = set(re.findall(r'\w+', intent_lower))
        best_match = None
        best_score = 0

        for coll in collections:
            cid = coll.get("id", "")
            title = (coll.get("title", "") or "")
            desc = (coll.get("description", "") or "")
            coll_words = set(re.findall(r'\w+', f"{cid} {title} {desc}".lower()))
            overlap = len(intent_words & coll_words)
            if overlap > best_score:
                best_score = overlap
                best_match = cid

        if best_score > 0:
            return best_match

        # Fallback: use LLM for suggestion
        try:
            from nlu_processor import OgcNluInterpreter

            interpreter = OgcNluInterpreter(model=self.model)
            coll_list = "\n".join([
                f"  - {c['id']}: {(c.get('title', '') or '')[:50]}"
                for c in collections[:20]
            ])

            prompt = (
                "Given a user request and a list of OGC API Features collections, "
                "suggest the most relevant collection ID.\n\n"
                f"User request: {user_intent}\n\n"
                f"Collections:\n{coll_list}\n\n"
                "Return ONLY the collection ID (no explanation)."
            )

            raw = interpreter._call_llm([
                {"role": "system", "content": prompt},
                {"role": "user", "content": user_intent},
            ])

            for coll in collections:
                if coll["id"] in raw:
                    return coll["id"]
        except Exception:
            pass

        return None

    def _match_collection(self, message: str, collections: List[dict]) -> Optional[str]:
        """Match a collection ID from user message."""
        msg = message.lower().strip()

        # Direct match
        for coll in collections:
            if coll["id"].lower() == msg:
                return coll["id"]

        # Partial match in ID
        for coll in collections:
            if msg in coll["id"].lower() or coll["id"].lower() in msg:
                return coll["id"]

        # Title match
        for coll in collections:
            title = (coll.get("title", "") or "").lower()
            if msg in title or title in msg:
                return coll["id"]

        return None

    def _parse_auth_input(self, message: str, detection: Optional[dict]) -> AuthConfig:
        """Parse auth credentials from user message."""
        if not detection:
            return AuthConfig(auth_type=AuthType.NONE)

        auth_type = detection.get("detected_type", "unknown")

        if auth_type == "basic":
            if ":" in message:
                parts = message.split(":", 1)
                return AuthConfig(
                    auth_type=AuthType.BASIC,
                    username=parts[0].strip(),
                    password=parts[1].strip(),
                )
            parts = message.split()
            if len(parts) >= 2:
                return AuthConfig(
                    auth_type=AuthType.BASIC,
                    username=parts[0],
                    password=parts[1],
                )

        elif auth_type == "bearer":
            token = message.strip()
            # Remove quotes if present
            if (token.startswith('"') and token.endswith('"')) or (token.startswith("'") and token.endswith("'")):
                token = token[1:-1]
            return AuthConfig(auth_type=AuthType.BEARER, token=token)

        elif auth_type == "apikey":
            apikey = message.strip()
            if (apikey.startswith('"') and apikey.endswith('"')) or (apikey.startswith("'") and apikey.endswith("'")):
                apikey = apikey[1:-1]
            return AuthConfig(auth_type=AuthType.APIKEY, apikey=apikey)

        # Unknown type: try to guess from message content
        msg_lower = message.lower()
        if msg_lower.startswith("token "):
            return AuthConfig(auth_type=AuthType.BEARER, token=message[6:].strip())
        if msg_lower.startswith("basic "):
            creds = message[6:].strip()
            if ":" in creds:
                parts = creds.split(":", 1)
                return AuthConfig(auth_type=AuthType.BASIC, username=parts[0], password=parts[1])
        if msg_lower.startswith("apikey ") or msg_lower.startswith("api_key "):
            key = message.split(" ", 1)[1].strip() if " " in message else ""
            return AuthConfig(auth_type=AuthType.APIKEY, apikey=key)

        return AuthConfig(auth_type=AuthType.NONE)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_engine(self, session: ChatSession) -> OgcApiEngine:
        """Get or create an engine for the session."""
        return OgcApiEngine(auth_config=session.auth_config)

    def _get_or_create_session(self, session_id: str) -> ChatSession:
        """Get existing session or create new one."""
        if session_id not in self.sessions:
            self.sessions[session_id] = ChatSession(session_id=session_id)
        return self.sessions[session_id]

    def _make_response(
        self,
        session: ChatSession,
        response_text: str,
        collections: Optional[List[dict]] = None,
        queryables: Optional[List[str]] = None,
        features: Optional[List[dict]] = None,
        request_used: Optional[str] = None,
        auth_required: bool = False,
        auth_type: Optional[str] = None,
    ) -> dict:
        """Build a standardized response dict."""
        return {
            "session_id": session.session_id,
            "response": response_text,
            "state": session.state.value,
            "collections": collections,
            "queryables": queryables,
            "features": features,
            "request_used": request_used or session.last_request_url,
            "auth_required": auth_required or bool(session.auth_config),
            "auth_type": auth_type or (session.auth_config.auth_type.value if session.auth_config else None),
        }

    @staticmethod
    def _extract_url(text: str) -> Optional[str]:
        """Extract a URL from user message."""
        match = re.search(r'https?://[^\s\)]+', text)
        return match.group(0) if match else None

    @staticmethod
    def _format_collections_summary(collections: List[dict], max_items: int = 10) -> str:
        """Format a short summary of collections."""
        lines = []
        for coll in collections[:max_items]:
            cid = coll.get("id", "N/A")
            title = (coll.get("title", "") or "")[:40]
            queryable = "Queryable" if coll.get("queryable") else ""
            lines.append(f"  - `{cid}` — {title} {queryable}")
        if len(collections) > max_items:
            lines.append(f"  ... and {len(collections) - max_items} more")
        return "\n".join(lines)

    @staticmethod
    def _format_collections_full(collections: List[dict]) -> str:
        """Format a full list of collections."""
        lines = []
        for i, coll in enumerate(collections, 1):
            cid = coll.get("id", "N/A")
            title = (coll.get("title", "") or "")[:50]
            desc = (coll.get("description", "") or "")[:60]
            queryable = "Queryable" if coll.get("queryable") else "Not queryable"
            lines.append(f"{i}. `{cid}` — {title}")
            if desc:
                lines.append(f"   {desc}")
            lines.append(f"   {queryable}")
            lines.append("")
        return "\n".join(lines)

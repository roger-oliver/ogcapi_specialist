"""
auth_manager.py — Authentication Detection and Management for OGC API Features

Handles:
  - Detecting what authentication a server requires (basic, bearer, apikey)
  - Storing and managing credentials per session
  - Injecting auth headers/params into HTTP requests
  - Formatting user-friendly prompts for credential collection

Usage::

    from auth_manager import AuthManager, AuthConfig, AuthType

    manager = AuthManager()

    # Detect what auth a server needs
    result = manager.detect_auth("https://protected-server.com/api")
    # result == {"auth_required": True, "detected_type": "bearer", ...}

    # Store credentials
    config = AuthConfig(auth_type=AuthType.BEARER, token="eyJhbGciOi...")
    headers = manager.apply_auth({"Accept": "application/json"}, config)
    # headers == {"Accept": "application/json", "Authorization": "Bearer eyJhbGciOi..."}
"""

from __future__ import annotations

import base64
import logging
import re
from enum import Enum
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger("ogc.auth_manager")


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


class AuthType(Enum):
    """Supported authentication types."""

    NONE = "none"
    BASIC = "basic"
    BEARER = "bearer"
    APIKEY = "apikey"
    UNKNOWN = "unknown"


class AuthConfig:
    """Stores authentication credentials for a session."""

    def __init__(
        self,
        auth_type: AuthType = AuthType.NONE,
        username: Optional[str] = None,
        password: Optional[str] = None,
        token: Optional[str] = None,
        apikey: Optional[str] = None,
        apikey_header: str = "X-API-Key",
        apikey_param: Optional[str] = None,
    ):
        self.auth_type = auth_type
        self.username = username
        self.password = password
        self.token = token
        self.apikey = apikey
        self.apikey_header = apikey_header
        self.apikey_param = apikey_param

    def to_dict(self) -> dict:
        """Return a safe dict representation (masks secrets)."""
        result: Dict[str, Any] = {"auth_type": self.auth_type.value}
        if self.username:
            result["username"] = self.username
        if self.token:
            result["token"] = f"{self.token[:4]}...{self.token[-4:]}" if len(self.token) > 8 else "****"
        if self.apikey:
            result["apikey"] = f"{self.apikey[:4]}...{self.apikey[-4:]}" if len(self.apikey) > 8 else "****"
        if self.apikey_header:
            result["apikey_header"] = self.apikey_header
        return result


# ---------------------------------------------------------------------------
# Auth Manager
# ---------------------------------------------------------------------------


class AuthManager:
    """
    Handles authentication detection and credential management.

    Detection strategy:
      1. Fetch the landing page (/) without auth
      2. If 200 -> no auth needed
      3. If 401 -> extract WWW-Authenticate header to determine type
      4. If 403 -> permission denied, auth exists but credentials wrong
      5. Check OpenAPI spec (/api) for security definitions if available
    """

    # Known WWW-Authenticate patterns
    BASIC_PATTERN = re.compile(r'basic', re.IGNORECASE)
    BEARER_PATTERN = re.compile(r'bearer', re.IGNORECASE)

    def detect_auth(self, base_url: str, timeout: int = 15) -> dict:
        """
        Probe the landing page and detect authentication requirements.

        Args:
            base_url: The OGC API Features server base URL.
            timeout: HTTP request timeout in seconds.

        Returns:
            dict with keys:
                - auth_required (bool): Whether authentication is needed
                - detected_type (str or None): "basic", "bearer", "apikey", or None
                - status_code (int): HTTP status code from the probe
                - message (str): Human-readable explanation
                - www_authenticate (str or None): Raw WWW-Authenticate header
                - openapi_security (dict or None): Security info from OpenAPI spec
        """
        url = base_url.rstrip("/") + "/"
        result: Dict[str, Any] = {
            "auth_required": False,
            "detected_type": None,
            "status_code": 0,
            "message": "",
            "www_authenticate": None,
            "openapi_security": None,
        }

        # Step 1: Try landing page without auth
        try:
            resp = requests.get(
                url,
                headers={"Accept": "application/json"},
                timeout=timeout,
                allow_redirects=True,
            )
            result["status_code"] = resp.status_code

            if resp.status_code == 200:
                result["message"] = "No authentication required."
                return result

            if resp.status_code == 401:
                result["auth_required"] = True
                www_auth = resp.headers.get("WWW-Authenticate", "")
                result["www_authenticate"] = www_auth
                result["detected_type"] = self._parse_www_authenticate(www_auth)
                result["message"] = self._format_detection_message(result)
                return result

            if resp.status_code == 403:
                result["auth_required"] = True
                result["detected_type"] = "unknown"
                result["message"] = (
                    "Access denied (403). The server requires authentication, "
                    "but the type could not be determined from the response headers. "
                    "Please provide credentials (token, username:password, or API key)."
                )
                return result

            # Other error codes
            result["message"] = f"Server returned HTTP {resp.status_code}."
            return result

        except requests.exceptions.ConnectionError:
            result["message"] = f"Could not connect to {url}. Check the URL and try again."
            return result
        except requests.exceptions.Timeout:
            result["message"] = f"Connection to {url} timed out."
            return result
        except Exception as e:
            result["message"] = f"Error probing server: {str(e)}"
            return result

        # Step 2: If we got here, check OpenAPI spec for security definitions
        # (This is a secondary check for servers that return 200 but have security)
        try:
            openapi_security = self._check_openapi_security(base_url, timeout)
            if openapi_security:
                result["openapi_security"] = openapi_security
                if not result["auth_required"]:
                    result["message"] = (
                        "Server returned 200 but advertises security requirements. "
                        f"Detected: {openapi_security.get('type', 'unknown')}"
                    )
        except Exception:
            pass

        return result

    def apply_auth(self, headers: Dict[str, str], config: AuthConfig) -> Dict[str, str]:
        """
        Inject authentication headers into a request.

        Args:
            headers: Existing headers dict.
            config: Authentication configuration.

        Returns:
            Updated headers dict with auth injected.
        """
        if config.auth_type == AuthType.NONE:
            return headers

        if config.auth_type == AuthType.BASIC:
            if config.username and config.password:
                credentials = f"{config.username}:{config.password}"
                encoded = base64.b64encode(credentials.encode("utf-8")).decode("utf-8")
                headers["Authorization"] = f"Basic {encoded}"
            else:
                logger.warning("Basic auth configured but username/password missing")

        elif config.auth_type == AuthType.BEARER:
            if config.token:
                headers["Authorization"] = f"Bearer {config.token}"
            else:
                logger.warning("Bearer auth configured but token missing")

        elif config.auth_type == AuthType.APIKEY:
            if config.apikey:
                if config.apikey_param:
                    # API key as query param — handled elsewhere
                    pass
                else:
                    # API key as header
                    headers[config.apikey_header] = config.apikey
            else:
                logger.warning("API key auth configured but apikey missing")

        return headers

    def apply_apikey_param(self, url: str, config: AuthConfig) -> str:
        """
        Append API key as a query parameter to the URL.

        Args:
            url: The request URL.
            config: Authentication configuration.

        Returns:
            URL with API key parameter appended.
        """
        if config.auth_type != AuthType.APIKEY or not config.apikey_param:
            return url

        sep = "&" if "?" in url else "?"
        return f"{url}{sep}{config.apikey_param}={config.apikey}"

    def format_auth_prompt(self, detection_result: dict) -> str:
        """
        Format a user-friendly message asking for credentials.

        Args:
            detection_result: Result from detect_auth().

        Returns:
            Human-readable prompt asking for credentials.
        """
        auth_type = detection_result.get("detected_type")

        if auth_type == "basic":
            return (
                "This server requires **Basic Authentication**.\n\n"
                "Please provide your credentials in one of these formats:\n"
                "  - `username:password` (e.g., `admin:secret123`)\n"
                "  - Just type your username and password separated by a space"
            )

        if auth_type == "bearer":
            return (
                "This server requires a **Bearer token**.\n\n"
                "Please provide your access token. This is typically a long string "
                "like `eyJhbGciOiJSUzI1NiIs...`\n"
                "You can usually get this from the server's authentication portal."
            )

        if auth_type == "apikey":
            return (
                "This server requires an **API key**.\n\n"
                "Please provide your API key. It will be sent as a header "
                f"(default: `X-API-Key`)."
            )

        return (
            "This server requires authentication, but the type could not be "
            "determined automatically.\n\n"
            "Please provide one of the following:\n"
            "  - A bearer token: `token YOUR_TOKEN_HERE`\n"
            "  - Basic auth: `basic username:password`\n"
            "  - An API key: `apikey YOUR_KEY_HERE`"
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _parse_www_authenticate(self, header_value: str) -> Optional[str]:
        """
        Parse WWW-Authenticate header to determine auth type.

        Common formats:
          - `Basic realm="..."` -> basic
          - `Bearer realm="..."` -> bearer
          - `ApiKey` or `APIKey` -> apikey
        """
        if not header_value:
            return None

        if self.BASIC_PATTERN.search(header_value):
            return "basic"

        if self.BEARER_PATTERN.search(header_value):
            return "bearer"

        # Check for API key patterns
        if re.search(r"api[\s-]?key", header_value, re.IGNORECASE):
            return "apikey"

        return None

    def _format_detection_message(self, result: dict) -> str:
        """Format a detection result into a user-friendly message."""
        auth_type = result.get("detected_type")

        if auth_type == "basic":
            return (
                "Server requires Basic Authentication (HTTP 401). "
                "Please provide your username and password."
            )
        if auth_type == "bearer":
            return (
                "Server requires a Bearer token (HTTP 401). "
                "Please provide your access token."
            )
        if auth_type == "apikey":
            return (
                "Server requires an API key (HTTP 401). "
                "Please provide your API key."
            )

        return (
            "Server requires authentication (HTTP 401), "
            "but the type could not be determined. "
            "Please provide your credentials."
        )

    def _check_openapi_security(self, base_url: str, timeout: int = 10) -> Optional[dict]:
        """
        Check the OpenAPI spec for security definitions.

        Many OGC API Features servers expose their OpenAPI spec at /api.
        """
        openapi_url = base_url.rstrip("/") + "/api"
        try:
            resp = requests.get(
                openapi_url,
                headers={"Accept": "application/json"},
                timeout=timeout,
            )
            if resp.status_code != 200:
                return None

            spec = resp.json()

            # Check for security schemes
            components = spec.get("components", {})
            security_schemes = components.get("securitySchemes", {})

            for scheme_name, scheme_def in security_schemes.items():
                scheme_type = scheme_def.get("type", "").lower()
                if scheme_type == "http":
                    return {"type": scheme_def.get("scheme", "unknown"), "scheme_name": scheme_name}
                if scheme_type == "apikey":
                    return {"type": "apikey", "scheme_name": scheme_name, "in": scheme_def.get("in")}
                if scheme_type == "oauth2":
                    return {"type": "bearer", "scheme_name": scheme_name}

            # Check global security
            global_security = spec.get("security", [])
            if global_security:
                return {"type": "unknown", "schemes": list(global_security[0].keys()) if global_security else []}

        except Exception:
            pass

        return None

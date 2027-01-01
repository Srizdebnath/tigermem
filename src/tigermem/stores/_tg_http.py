"""Real HTTPS client for TigerGraph Savanna Cloud (RESTPP, GSQL, openCypher).

Uses Python stdlib (`urllib.request`, `ssl`, `json`) so core has zero extra dependencies.
Guarantees strict redaction of tokens, secrets, and credentialed headers in all errors/logs.
"""

from __future__ import annotations

import json
import random
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from tigermem.stores._docrows import StoreError, TransientError, ValidationError

_PAUSED_WORKGROUP_MARKERS = (
    "paused",
    "stopped",
    "not started",
    "workgroup is stopped",
    "workspace is paused",
    "warming up",
    "starting",
    "cold start",
    "no active",
)

_SECRET_PATTERNS = (
    re.compile(r"((?:Bearer|Basic)\s+)[A-Za-z0-9\-._~+/=]+", re.IGNORECASE),
    re.compile(r"(X-Api-Key\s*:\s*)[A-Za-z0-9\-._~+/=]+", re.IGNORECASE),
    re.compile(r"((?:token|secret|password|apikey|api_key)\s*[=:]\s*)['\"]?[A-Za-z0-9\-._~+/=]+['\"]?", re.IGNORECASE),
)


def redact_secrets(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Scrub bearer tokens, API secrets, passwords, and explicit secret values."""
    out = text
    for pat in _SECRET_PATTERNS:
        out = pat.sub(r"\1[REDACTED]", out)
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[REDACTED]")
    return out


def normalize_base_url(host: str, port: int | None = None, *, allow_http: bool = False) -> str:
    """Normalize a Savanna Cloud endpoint into a clean origin URL without trailing slash."""
    raw = (host or "").strip()
    if not raw:
        raise ValidationError(
            "TigerGraph host must be a non-empty URL or hostname.",
            code="invalid_input",
            field="host",
        )
    if "://" not in raw:
        scheme = "http" if allow_http and (raw.startswith("127.0.0.1") or raw.startswith("localhost")) else "https"
        raw = f"{scheme}://{raw}"
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("https", "http"):
        raise ValidationError(
            f"Unsupported URL scheme {parsed.scheme!r}; use https://.",
            code="invalid_input",
            field="host",
        )
    if parsed.scheme == "http" and not allow_http:
        raise ValidationError(
            "Plain HTTP is disallowed for TigerGraph Savanna Cloud; use https://.",
            code="invalid_input",
            field="host",
        )
    if parsed.username or parsed.password:
        raise ValidationError(
            "Do not embed credentials in host URL; pass token or secret separately.",
            code="invalid_input",
            field="host",
        )
    hostname = parsed.hostname
    if not hostname:
        raise ValidationError("TigerGraph host URL is missing a hostname.", code="invalid_input", field="host")
    effective_port = port if port is not None else parsed.port
    default_port = 443 if parsed.scheme == "https" else 80
    netloc = f"{hostname}:{effective_port}" if (effective_port and effective_port != default_port) else hostname
    path = parsed.path.rstrip("/")
    return f"{parsed.scheme}://{netloc}{path}"


@dataclass(slots=True)
class TigerGraphHTTPConfig:
    """Connection configuration for TigerGraph Savanna Cloud HTTP APIs."""

    host: str
    graph: str = "tigermem"
    token: str | None = None
    secret: str | None = None
    port: int | None = None
    timeout: float = 30.0
    max_retries: int = 3
    retry_backoff_base: float = 0.25
    retry_backoff_cap: float = 4.0
    verify_ssl: bool = True
    allow_http: bool = False
    _resolved_token: str | None = field(default=None, init=False, repr=False)

    def __repr__(self) -> str:
        return (
            f"TigerGraphHTTPConfig(host={self.host!r}, graph={self.graph!r}, "
            f"port={self.port!r}, has_token={bool(self.token)}, has_secret={bool(self.secret)})"
        )


class TigerGraphHTTPClient:
    """HTTPS transport client for TigerGraph 4.x RESTPP, GSQL, and openCypher endpoints."""

    def __init__(self, config: TigerGraphHTTPConfig) -> None:
        self.config = config
        self.base_url = normalize_base_url(
            config.host,
            config.port,
            allow_http=config.allow_http,
        )
        self._token: str | None = config.token
        self._ssl_ctx: ssl.SSLContext | None = None
        if self.base_url.startswith("https://"):
            if config.verify_ssl:
                self._ssl_ctx = ssl.create_default_context()
            else:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                self._ssl_ctx = ctx

    def _secrets(self) -> tuple[str, ...]:
        vals: list[str] = []
        if self.config.token:
            vals.append(self.config.token)
        if self.config.secret:
            vals.append(self.config.secret)
        if self._token:
            vals.append(self._token)
        return tuple(vals)

    def redact(self, text: str) -> str:
        return redact_secrets(text, self._secrets())

    def ensure_token(self) -> str | None:
        """Return an active bearer token, exchanging secret if needed."""
        if self._token:
            return self._token
        if not self.config.secret:
            return None
        payload = {"secret": self.config.secret, "graph": self.config.graph}
        # TigerGraph 4.x unified token endpoint; falls back to /restpp/requesttoken.
        try:
            data = self._request_json(
                "POST",
                "/gsql/v1/tokens",
                body=payload,
                auth=False,
                allow_retry=True,
            )
        except StoreError as exc:
            if exc.code != "database_not_found":
                raise
            data = self._request_json(
                "POST",
                "/restpp/requesttoken",
                body=payload,
                auth=False,
                allow_retry=True,
            )
        token = data.get("token") if isinstance(data, dict) else None
        if not token and isinstance(data, dict):
            results = data.get("results")
            if isinstance(results, dict):
                token = results.get("token")
        if not isinstance(token, str) or not token:
            raise StoreError(
                "TigerGraph token exchange succeeded without returning a token.",
                code="store_auth_failed",
                hint="Verify TIGERMEM_TG_SECRET is valid for the configured graph.",
            )
        self._token = token
        return token

    def _classify_http_error(self, status: int, body_text: str, path: str) -> StoreError:
        safe_body = self.redact(body_text[:400])
        lower = safe_body.lower()

        if status in (401, 403):
            return StoreError(
                f"TigerGraph authentication failed (HTTP {status}) on {path}: {safe_body}",
                code="store_auth_failed",
                hint="Check TIGERMEM_TG_TOKEN or TIGERMEM_TG_SECRET permissions for this graph.",
                retryable=False,
            )

        if status in (503, 502, 504) and any(m in lower for m in _PAUSED_WORKGROUP_MARKERS):
            return StoreError(
                f"TigerGraph Savanna workgroup is not ready (HTTP {status}): {safe_body}",
                code="store_not_started",
                hint="Resume the Savanna Cloud workgroup/workspace and retry once active.",
                retryable=True,
            )

        if status == 404:
            return StoreError(
                f"TigerGraph endpoint or graph not found (HTTP 404) on {path}: {safe_body}",
                code="database_not_found",
                hint="Verify TIGERMEM_TG_HOST and TIGERMEM_TG_GRAPH match an existing graph.",
                retryable=False,
            )

        if status == 429:
            return TransientError(
                f"TigerGraph rate limit exceeded (HTTP 429) on {path}: {safe_body}",
                code="transient_error",
                hint="Back off and retry the request.",
                retryable=True,
            )

        if status in (502, 503, 504):
            return TransientError(
                f"TigerGraph service temporarily unavailable (HTTP {status}) on {path}: {safe_body}",
                code="transient_error",
                hint="Retry after a short backoff.",
                retryable=True,
            )

        if status == 408 or "rest-4000" in lower or "timeout" in lower:
            return TransientError(
                f"TigerGraph query timed out (HTTP {status}) on {path}: {safe_body}",
                code="query_failed",
                hint="Narrow filters, reduce batch size, or increase timeout.",
                retryable=True,
            )

        if status >= 500:
            return TransientError(
                f"TigerGraph server error (HTTP {status}) on {path}: {safe_body}",
                code="store_error",
                retryable=True,
            )

        # Check 4xx paused workgroup responses some gateways return.
        if any(m in lower for m in _PAUSED_WORKGROUP_MARKERS):
            return StoreError(
                f"TigerGraph Savanna workgroup is not ready (HTTP {status}): {safe_body}",
                code="store_not_started",
                hint="Resume the Savanna Cloud workgroup/workspace and retry once active.",
                retryable=True,
            )

        return StoreError(
            f"TigerGraph request failed (HTTP {status}) on {path}: {safe_body}",
            code="query_failed",
            retryable=False,
        )

    def _backoff_delay(self, attempt: int) -> float:
        base = min(self.config.retry_backoff_base * (2**attempt), self.config.retry_backoff_cap)
        jitter = random.uniform(0.0, base * 0.25)
        return base + jitter

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        auth: bool = True,
        allow_retry: bool = True,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        qs = ""
        if params:
            filtered = {k: str(v) for k, v in params.items() if v is not None}
            if filtered:
                qs = "?" + urllib.parse.urlencode(filtered)
        url = f"{self.base_url}{path}{qs}"

        headers: dict[str, str] = {"Accept": "application/json"}
        data_bytes: bytes | None = None
        if body is not None:
            data_bytes = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        if auth:
            tok = self.ensure_token()
            if tok:
                headers["Authorization"] = f"Bearer {tok}"

        attempts = (self.config.max_retries + 1) if allow_retry else 1
        eff_timeout = timeout if timeout is not None else self.config.timeout
        last_exc: Exception | None = None

        for attempt in range(attempts):
            req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=eff_timeout, context=self._ssl_ctx) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    if not raw.strip():
                        return {}
                    parsed = json.loads(raw)
                    if not isinstance(parsed, dict):
                        return {"results": parsed}
                    if parsed.get("error") is True:
                        msg = self.redact(str(parsed.get("message", "Unknown TigerGraph error")))
                        err_code = str(parsed.get("code", "")).lower()
                        if "rest-4000" in err_code or "timeout" in msg.lower():
                            raise TransientError(msg, code="query_failed", retryable=True)
                        if any(m in msg.lower() for m in _PAUSED_WORKGROUP_MARKERS):
                            raise StoreError(msg, code="store_not_started", retryable=True)
                        if "auth" in err_code or "unauthorized" in msg.lower():
                            raise StoreError(msg, code="store_auth_failed", retryable=False)
                        raise StoreError(msg, code="query_failed", retryable=False)
                    return parsed
            except urllib.error.HTTPError as exc:
                body_text = ""
                try:
                    body_text = exc.read().decode("utf-8", errors="replace")
                except OSError:
                    body_text = exc.reason if isinstance(exc.reason, str) else str(exc.reason)
                err = self._classify_http_error(exc.code, body_text, path)
                last_exc = err
                if err.retryable and attempt + 1 < attempts:
                    time.sleep(self._backoff_delay(attempt))
                    continue
                raise err from None
            except TimeoutError:
                err = TransientError(
                    f"TigerGraph request timed out after {eff_timeout}s on {path}.",
                    code="query_failed",
                    hint="Check network connectivity or increase timeout.",
                    retryable=True,
                )
                last_exc = err
                if attempt + 1 < attempts:
                    time.sleep(self._backoff_delay(attempt))
                    continue
                raise err from None
            except urllib.error.URLError as exc:
                reason_str = self.redact(str(exc.reason))
                if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                    err = TransientError(
                        f"TigerGraph request timed out after {eff_timeout}s on {path}.",
                        code="query_failed",
                        retryable=True,
                    )
                elif any(m in reason_str.lower() for m in _PAUSED_WORKGROUP_MARKERS):
                    err = StoreError(
                        f"TigerGraph Savanna workgroup is not started: {reason_str}",
                        code="store_not_started",
                        retryable=True,
                    )
                else:
                    err = TransientError(
                        f"TigerGraph connection error on {path}: {reason_str}",
                        code="transient_error",
                        retryable=True,
                    )
                last_exc = err
                if attempt + 1 < attempts:
                    time.sleep(self._backoff_delay(attempt))
                    continue
                raise err from None
            except json.JSONDecodeError as exc:
                raise StoreError(
                    f"Invalid JSON response from TigerGraph on {path}: {self.redact(exc.msg)}",
                    code="store_error",
                    retryable=False,
                ) from None

        if isinstance(last_exc, StoreError):
            raise last_exc
        raise TransientError(
            f"TigerGraph request failed on {path} after {attempts} attempts.",
            code="transient_error",
            retryable=True,
        )

    def restpp_echo(self) -> dict[str, Any]:
        return self._request_json("GET", "/restpp/echo")

    def upsert_graph(
        self,
        payload: dict[str, Any],
        *,
        atomic: bool = True,
        ack: str = "all",
    ) -> dict[str, Any]:
        path = f"/restpp/graph/{urllib.parse.quote(self.config.graph, safe='')}"
        params: dict[str, Any] = {"ack": ack}
        if atomic:
            params["atomic"] = "true"
        return self._request_json("POST", path, params=params, body=payload)

    def get_vertex(
        self,
        vertex_type: str,
        vertex_id: str,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any] | None:
        graph = urllib.parse.quote(self.config.graph, safe="")
        vtype = urllib.parse.quote(vertex_type, safe="")
        vid = urllib.parse.quote(vertex_id, safe="")
        try:
            resp = self._request_json(
                "GET",
                f"/restpp/graph/{graph}/vertices/{vtype}/{vid}",
                timeout=timeout,
            )
        except StoreError as exc:
            msg = str(exc).lower()
            if (
                exc.code == "database_not_found"
                or "rest-3002" in msg
                or "does not exist" in msg
                or "not a valid vertex id" in msg
                or "invalid vertex id" in msg
            ):
                return None
            raise
        results = resp.get("results")
        if isinstance(results, list) and results:
            return results[0] if isinstance(results[0], dict) else None
        return None

    def get_edges_from(
        self,
        vertex_type: str,
        vertex_id: str,
        edge_type: str = "TMEdge",
        *,
        timeout: float | None = None,
    ) -> list[dict[str, Any]]:
        graph = urllib.parse.quote(self.config.graph, safe="")
        vtype = urllib.parse.quote(vertex_type, safe="")
        vid = urllib.parse.quote(vertex_id, safe="")
        etype = urllib.parse.quote(edge_type, safe="")
        try:
            resp = self._request_json(
                "GET",
                f"/restpp/graph/{graph}/edges/{vtype}/{vid}/{etype}",
                timeout=timeout,
            )
        except StoreError as exc:
            msg = str(exc).lower()
            if (
                exc.code == "database_not_found"
                or "rest-3002" in msg
                or "does not exist" in msg
                or "not a valid vertex id" in msg
                or "invalid vertex id" in msg
            ):
                return []
            raise
        results = resp.get("results")
        return [r for r in results if isinstance(r, dict)] if isinstance(results, list) else []

    def run_query(
        self,
        query_name: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        graph = urllib.parse.quote(self.config.graph, safe="")
        qname = urllib.parse.quote(query_name, safe="")
        return self._request_json(
            "POST",
            f"/restpp/query/{graph}/{qname}",
            body=params or {},
            timeout=timeout,
        )

    def run_cypher(
        self,
        cypher: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        graph = urllib.parse.quote(self.config.graph, safe="")
        body: dict[str, Any] = {"query": cypher}
        if params:
            body["parameters"] = params
        return self._request_json(
            "POST",
            f"/restpp/cypher/{graph}",
            body=body,
            timeout=timeout,
        )

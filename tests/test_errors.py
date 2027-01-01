from __future__ import annotations

from typing import get_args

import pytest

from tigermem.errors import (
    ConflictError,
    ErrorCode,
    ExtractionError,
    HINTS,
    InternalError,
    NotFoundError,
    PromptTemplateError,
    STORE_CLOSED_MESSAGE,
    SetupError,
    StoreError,
    TigerMemError,
    TransientError,
    ValidationError,
    WARNING_HINTS,
    WarningCode,
    connection_lost,
    escape_controls,
    mask_uri,
    mcp_warning_hints,
    redact_secret,
    redact_uri,
    redact_urls,
    require_encoded_userinfo,
    stored_data_error,
)
from tigermem.models import SchemaViolation


def test_every_error_code_has_hint() -> None:
    codes = set(get_args(ErrorCode))
    assert codes == set(HINTS.keys())
    for code, hint in HINTS.items():
        assert isinstance(hint, str) and len(hint) > 10, f"empty hint for {code}"


def test_every_warning_code_has_hint() -> None:
    codes = set(get_args(WarningCode))
    assert codes == set(WARNING_HINTS.keys())
    for code, hint in WARNING_HINTS.items():
        assert isinstance(hint, str) and len(hint) > 10, f"empty warning hint for {code}"


def test_mcp_warning_hints_profiles() -> None:
    write_hints = mcp_warning_hints("write")
    core_hints = mcp_warning_hints("core")
    assert "insert_text" in write_hints["basic_extraction"]
    assert "--tools write" in core_hints["contradiction"]
    assert "--tools write" not in write_hints["contradiction"]


def test_store_closed_message() -> None:
    assert "closed" in STORE_CLOSED_MESSAGE
    assert "TigerMem" in STORE_CLOSED_MESSAGE


def test_error_hierarchy_and_to_dict() -> None:
    err = TigerMemError("bad value", code="invalid_argument", field="depth")
    data = err.to_dict()
    assert data["error"] == "bad value"
    assert data["error_type"] == "TigerMemError"
    assert data["code"] == "invalid_argument"
    assert data["field"] == "depth"
    assert data["hint"] == HINTS["invalid_argument"]
    assert data["retryable"] is False
    assert data["docs"].endswith("#invalid_argument")

    trans = TransientError("busy")
    assert trans.retryable is True
    assert isinstance(trans, StoreError)

    rl = ExtractionError("rate limited", code="llm_rate_limited")
    assert rl.retryable is True

    nf = NotFoundError("Entity", "person:ada", namespace="demo", suggestion="person:adam")
    assert nf.code == "not_found"
    assert "person:ada" in str(nf)
    assert "demo" in str(nf)
    assert "person:adam" in str(nf)

    cf = ConflictError("Entity", "person:ada")
    assert cf.code == "already_exists"
    assert isinstance(SetupError("missing"), TigerMemError)
    assert isinstance(PromptTemplateError("bad"), TigerMemError)
    assert isinstance(InternalError("boom"), TigerMemError)


def test_validation_error_violations() -> None:
    v = SchemaViolation(code="unknown_entity_type", message="Widget not in schema", target_type="Widget")
    err = ValidationError("strict failure", code="schema_violation", violations=[v])
    d = err.to_dict()
    assert len(d["violations"]) == 1
    assert d["violations"][0]["code"] == "unknown_entity_type"


def test_stored_data_error() -> None:
    err = stored_data_error({"id": "entity:1", "ns": "acme"}, field="doc", holds="a JSON object")
    assert err.code == "invalid_stored_data"
    assert err.field == "doc"
    assert "entity:1" in str(err)
    assert "acme" in str(err)


def test_credential_redaction() -> None:
    uri = "https://alice:s3cr3t@example.tgcloud.io:443/restpp?token=tok_123&mode=read"
    masked = mask_uri(uri)
    assert "s3cr3t" not in masked
    assert "tok_123" not in masked
    assert "***" in masked
    assert "mode=read" in masked

    msg = f"failed calling {uri} with Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc"
    cleaned = redact_secret(msg, "raw-secret-val")
    assert "s3cr3t" not in cleaned
    assert "tok_123" not in cleaned
    assert "eyJhbGciOiJIUzI1NiJ9.abc" not in cleaned
    assert "Bearer ***" in cleaned

    assert "s3cr3t" not in redact_uri(f"uri={uri!r}", uri)
    assert "tok_123" not in redact_urls(f"url is {uri}")
    assert redact_secret("token=my_tg_tok", "my_tg_tok") == "token=***"


def test_require_encoded_userinfo() -> None:
    require_encoded_userinfo("https://user:p%40ss@host.example.com:443/graph")
    with pytest.raises(ValidationError) as exc:
        require_encoded_userinfo("https://user:p@ss@host.example.com:443/graph")
    assert exc.value.code == "invalid_setting"


def test_escape_controls_and_connection_lost() -> None:
    assert escape_controls("a\nb\tc\x00\x1b") == "a\\nb\\tc\\x00\\x1b"
    assert connection_lost(RuntimeError("Connection reset by peer")) is True
    assert connection_lost(RuntimeError("failed to connect: connection reset")) is False

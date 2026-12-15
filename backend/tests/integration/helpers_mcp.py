"""Shared helpers and mock Streamable HTTP (2026-07-28) MCP server for Feature 003 tests."""

import json
from collections.abc import Callable
from typing import Any

import httpx
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User


def create_mcp_test_context(
    db: Session,
    *,
    suffix: str,
) -> dict[str, Any]:
    """Create an isolated Organization, Store, Administrator, and Manager."""
    org = Organization(code=f"org-{suffix}", name=f"Org {suffix}")
    db.add(org)
    db.flush()

    store = Store(
        organization_id=org.id,
        code=f"STR-{suffix}",
        name=f"Store {suffix}",
        timezone="UTC",
        is_active=True,
    )
    db.add(store)
    db.flush()

    admin = User(
        organization_id=org.id,
        store_id=None,
        email=f"admin-{suffix}@example.com",
        full_name="Test Admin",
        password_hash=hash_password("TestPass123!"),
        role="Administrator",
        is_active=True,
    )
    manager = User(
        organization_id=org.id,
        store_id=store.id,
        email=f"manager-{suffix}@example.com",
        full_name="Test Manager",
        password_hash=hash_password("TestPass123!"),
        role="Manager",
        is_active=True,
    )
    db.add_all([admin, manager])
    db.flush()
    return {
        "org": org,
        "store": store,
        "admin": admin,
        "manager": manager,
    }


def login_headers(client: TestClient, email: str, password: str = "TestPass123!") -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def make_mock_mcp_transport(
    *,
    tools_provider: Callable[[], list[dict[str, Any]]],
    status_code: int = 200,
    raise_timeout: bool = False,
    executed_tools: list[str] | None = None,
) -> httpx.MockTransport:
    """Create a deterministic stateless 2026-07-28 Streamable HTTP MockTransport."""

    def handler(request: httpx.Request) -> httpx.Response:
        if raise_timeout:
            raise httpx.ReadTimeout("Simulated MCP timeout", request=request)
        if status_code >= 400:
            return httpx.Response(status_code, json={"error": "error"})

        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        req_id = body.get("id")

        if method == "initialize":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2026-07-28",
                        "serverInfo": {"name": "mock-mcp", "version": "1.0.0"},
                        "capabilities": {"tools": {}},
                    },
                },
            )
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": tools_provider()},
                },
            )
        if method == "tools/call":
            if executed_tools is not None:
                executed_tools.append(str(body.get("params", {}).get("name")))
            return httpx.Response(500, json={"error": "must not execute tools"})
        return httpx.Response(404)

    return httpx.MockTransport(handler)

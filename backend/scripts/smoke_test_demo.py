#!/usr/bin/env python3
"""Repeatable smoke-test script for Autonomous AI Store Manager demo verification (P4.5).

Covers:
  1. Authentication (health/ready, login, /me, refresh)
  2. Copilot queries (conversations list + optional live Gemini prompt)
  3. Five monitoring activities (MON-01, MON-05, MON-07, MON-09, MON-10)
  4. Five autonomous activities (AUT-11, AUT-12, AUT-13, AUT-22, AUT-30)
  5. Human approval queue inspection (HApprovalRequest)
  6. Natural-language workflow generation (/api/v1/activities/nl-draft)
  7. Visual Activity Builder APIs (capabilities + workflow definitions)
  8. Trigger management (/api/v1/workflows/triggers)
  9. Four reference workflows (optional dry-run validation via --include-writes)
 10. Execution history (/api/v1/workflows/executions)

Usage:
    python backend/scripts/smoke_test_demo.py \\
      --base-url http://127.0.0.1:8000 \\
      --email manager@demo.example.com \\
      --password "$DEMO_MANAGER_PASSWORD"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

MON_ACTIVITIES = ("MON-01", "MON-05", "MON-07", "MON-09", "MON-10")
AUT_ACTIVITIES = ("AUT-11", "AUT-12", "AUT-13", "AUT-22", "AUT-30")


class SmokeResult:
    def __init__(self) -> None:
        self.passed: list[str] = []
        self.skipped: list[str] = []
        self.failed: list[str] = []

    def ok(self, name: str, detail: str = "") -> None:
        self.passed.append(name)
        suffix = f" ({detail})" if detail else ""
        print(f"  [PASS] {name}{suffix}")

    def skip(self, name: str, reason: str) -> None:
        self.skipped.append(name)
        print(f"  [SKIP] {name} ({reason})")

    def fail(self, name: str, detail: str) -> None:
        self.failed.append(name)
        print(f"  [FAIL] {name}: {detail}", file=sys.stderr)


def _request(
    base_url: str,
    method: str,
    path: str,
    *,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any]:
    url = f"{base_url.rstrip('/')}{path}"
    headers: dict[str, str] = {"Accept": "application/json"}
    data: bytes | None = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body: Any = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            body = raw
        return exc.code, body


def _reference_workflow_dags(store_id: str) -> dict[str, tuple[dict[str, Any], bool]]:
    """Return (dag_json, expected_valid) for the 4 Phase 3 reference workflows."""
    return {
        "ref_1_low_stock_replenishment": (
            {
                "schema_version": "1.0",
                "nodes": [
                    {
                        "id": "list_inv",
                        "type": "capability",
                        "capability_key": "internal.wms.list_inventory",
                        "input": {"store_id": store_id},
                    },
                    {
                        "id": "create_ticket",
                        "type": "capability",
                        "capability_key": "internal.task_desk.create_ticket",
                        "input": {"store_id": store_id, "title": "Smoke low stock"},
                    },
                    {
                        "id": "replenish",
                        "type": "capability",
                        "capability_key": "internal.wms.replenish_shelf",
                        "input": {"store_id": store_id, "sku_code": "SKU-001", "quantity": 1},
                    },
                ],
                "edges": [
                    {"from": "list_inv", "to": "create_ticket"},
                    {"from": "create_ticket", "to": "replenish"},
                ],
            },
            True,
        ),
        "ref_2_expiry_unseeded_rejected": (
            {
                "schema_version": "1.0",
                "nodes": [
                    {
                        "id": "expiring",
                        "type": "capability",
                        "capability_key": "internal.wms.list_expiring_batches",
                        "input": {"store_id": store_id},
                    }
                ],
                "edges": [],
            },
            False,
        ),
        "ref_3_human_approval_po": (
            {
                "schema_version": "1.0",
                "nodes": [
                    {
                        "id": "po",
                        "type": "capability",
                        "capability_key": "internal.erp.create_purchase_order",
                        "input": {"store_id": store_id, "sku_code": "SKU-001", "quantity": 5},
                    }
                ],
                "edges": [],
            },
            True,
        ),
        "ref_4_conditional_branching": (
            {
                "schema_version": "1.0",
                "nodes": [
                    {
                        "id": "inv",
                        "type": "capability",
                        "capability_key": "internal.wms.list_inventory",
                        "input": {"store_id": store_id},
                    },
                    {
                        "id": "check",
                        "type": "condition",
                        "expression": "true",
                    },
                    {
                        "id": "ticket",
                        "type": "capability",
                        "capability_key": "internal.task_desk.create_ticket",
                        "input": {"store_id": store_id, "title": "Branch ticket"},
                    },
                ],
                "edges": [
                    {"from": "inv", "to": "check"},
                    {"from": "check", "to": "ticket"},
                ],
            },
            True,
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Autonomous AI Store Manager demo smoke tests.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="manager@demo.example.com")
    parser.add_argument("--password", default=os.getenv("DEMO_MANAGER_PASSWORD", ""))
    parser.add_argument(
        "--include-writes",
        action="store_true",
        help="Also test draft creation/validation for the 4 reference workflows and NL draft.",
    )
    parser.add_argument(
        "--include-llm",
        action="store_true",
        help="Send a live Copilot message and NL draft request (requires GEMINI_API_KEY).",
    )
    args = parser.parse_args()

    res = SmokeResult()
    base = args.base_url.rstrip("/")

    print(f"Running smoke tests against {base} ...")

    # 0. Health & Readiness
    st, body = _request(base, "GET", "/health")
    if st == 200 and isinstance(body, dict) and body.get("status") == "ok":
        res.ok("Health (/health)")
    else:
        res.fail("Health (/health)", f"status={st} body={body}")
        return 1

    st, body = _request(base, "GET", "/ready")
    if st == 200 and isinstance(body, dict) and body.get("status") == "ready":
        res.ok("Readiness (/ready)")
    else:
        res.fail("Readiness (/ready)", f"status={st} body={body}")
        return 1

    if not args.password:
        res.skip("Authenticated flows", "No --password or DEMO_MANAGER_PASSWORD provided")
        print(
            f"\nSummary: {len(res.passed)} passed, "
            f"{len(res.skipped)} skipped, {len(res.failed)} failed"
        )
        return 0 if not res.failed else 1

    # 1. Authentication
    st, body = _request(
        base,
        "POST",
        "/api/v1/auth/login",
        payload={"email": args.email, "password": args.password},
    )
    if st != 200 or not isinstance(body, dict) or not body.get("access_token"):
        res.fail("1. Auth login", f"status={st} body={body}")
        return 1
    token = str(body["access_token"])
    refresh_token = body.get("refresh_token")
    res.ok("1. Auth login", f"user={args.email}")

    st, me = _request(base, "GET", "/api/v1/auth/me", token=token)
    if st == 200 and isinstance(me, dict) and me.get("email") == args.email:
        res.ok("1. Auth /me", f"role={me.get('role')}")
    else:
        res.fail("1. Auth /me", f"status={st} body={me}")

    st, stores = _request(base, "GET", "/api/v1/stores", token=token)
    store_id: str | None = None
    if st == 200 and isinstance(stores, list) and stores:
        store_id = str(stores[0]["id"])
        res.ok("1. Stores discovery", f"store={stores[0].get('code', store_id)}")
    else:
        res.fail("1. Stores discovery", f"status={st} body={stores}")

    if refresh_token:
        st, ref = _request(
            base, "POST", "/api/v1/auth/refresh", payload={"refresh_token": refresh_token}
        )
        if st == 200 and isinstance(ref, dict) and ref.get("access_token"):
            token = str(ref["access_token"])
            res.ok("1. Auth refresh rotation")
        else:
            res.fail("1. Auth refresh rotation", f"status={st}")

    # 2. Copilot queries
    st, convs = _request(base, "GET", "/api/v1/copilot/conversations", token=token)
    if st == 200 and isinstance(convs, list):
        res.ok("2. Copilot conversations", f"count={len(convs)}")
    else:
        res.fail("2. Copilot conversations", f"status={st} body={convs}")

    if args.include_llm and store_id:
        st, conv = _request(
            base,
            "POST",
            "/api/v1/copilot/conversations",
            token=token,
            payload={"store_id": store_id, "title": "Smoke Test Conversation"},
        )
        if st in (200, 201) and isinstance(conv, dict) and conv.get("id"):
            st_msg, msg = _request(
                base,
                "POST",
                f"/api/v1/copilot/conversations/{conv['id']}/messages",
                token=token,
                payload={"content": "Give me a quick summary of today's store sales."},
                timeout=35.0,
            )
            if st_msg == 200:
                res.ok("2. Copilot live query")
            elif st_msg == 502:
                res.skip("2. Copilot live query", "LLM unavailable / GEMINI_API_KEY not configured")
            else:
                res.fail("2. Copilot live query", f"status={st_msg} body={msg}")
        else:
            res.fail("2. Copilot create conversation", f"status={st} body={conv}")
    else:
        res.skip("2. Copilot live query", "Pass --include-llm to invoke Gemini")

    if store_id:
        # 3. Five monitoring activities
        st, mon_state = _request(
            base, "GET", f"/api/v1/stores/{store_id}/monitoring/state", token=token
        )
        if st == 200:
            res.ok("3. Monitoring state", f"activities={','.join(MON_ACTIVITIES)}")
        else:
            res.fail("3. Monitoring state", f"status={st} body={mon_state}")

        st, prio = _request(
            base, "GET", f"/api/v1/stores/{store_id}/monitoring/priorities", token=token
        )
        if st == 200:
            res.ok("3. Monitoring priorities (MON-10)")
        else:
            res.fail("3. Monitoring priorities (MON-10)", f"status={st} body={prio}")

        st, findings = _request(
            base, "GET", f"/api/v1/stores/{store_id}/monitoring/findings", token=token
        )
        if st == 200 and isinstance(findings, list):
            res.ok("3. Monitoring findings", f"count={len(findings)}")
        else:
            res.fail("3. Monitoring findings", f"status={st} body={findings}")

        # 4. Five autonomous activities
        st, exec_state = _request(
            base, "GET", f"/api/v1/stores/{store_id}/executions/state", token=token
        )
        if st == 200:
            res.ok("4. Autonomous execution state", f"activities={','.join(AUT_ACTIVITIES)}")
        else:
            res.fail("4. Autonomous execution state", f"status={st} body={exec_state}")

        st, jobs = _request(base, "GET", f"/api/v1/stores/{store_id}/executions/jobs", token=token)
        if st == 200 and isinstance(jobs, list):
            res.ok("4. Autonomous execution jobs", f"count={len(jobs)}")
        else:
            res.fail("4. Autonomous execution jobs", f"status={st} body={jobs}")

    # 5. Human approvals
    st, approvals = _request(base, "GET", "/api/v1/copilot/approvals", token=token)
    if st == 200 and isinstance(approvals, list):
        res.ok("5. Human approvals queue", f"count={len(approvals)}")
    else:
        res.fail("5. Human approvals queue", f"status={st} body={approvals}")

    # 6. Natural-language workflow generation
    if args.include_llm and store_id:
        st, nl = _request(
            base,
            "POST",
            "/api/v1/activities/nl-draft",
            token=token,
            payload={
                "goal": "List low-stock inventory and create a replenishment ticket.",
                "store_id": store_id,
                "save_draft": False,
            },
            timeout=35.0,
        )
        if st == 200 and isinstance(nl, dict):
            res.ok("6. NL Activity Builder draft")
        elif st == 502:
            res.skip(
                "6. NL Activity Builder draft",
                "LLM unavailable / GEMINI_API_KEY not configured",
            )
        else:
            res.fail("6. NL Activity Builder draft", f"status={st} body={nl}")
    else:
        res.skip("6. NL Activity Builder draft", "Pass --include-llm to invoke Gemini")

    # 7. Visual Activity Builder APIs
    st, caps = _request(base, "GET", "/api/v1/workflows/capabilities", token=token)
    if st == 200 and isinstance(caps, list):
        res.ok("7. Activity Builder capabilities", f"count={len(caps)}")
    else:
        res.fail("7. Activity Builder capabilities", f"status={st} body={caps}")

    st, wfs = _request(base, "GET", "/api/v1/workflows", token=token)
    if st == 200 and isinstance(wfs, list):
        res.ok("7. Workflow definitions list", f"count={len(wfs)}")
    else:
        res.fail("7. Workflow definitions list", f"status={st} body={wfs}")

    # 8. Trigger management
    st, triggers = _request(base, "GET", "/api/v1/workflows/triggers", token=token)
    if st == 200 and isinstance(triggers, list):
        res.ok("8. Trigger management list", f"count={len(triggers)}")
    else:
        res.fail("8. Trigger management list", f"status={st} body={triggers}")

    # 9. Four reference workflows
    if args.include_writes and store_id:
        for name, (dag, expected_valid) in _reference_workflow_dags(store_id).items():
            st, created = _request(
                base,
                "POST",
                "/api/v1/workflows",
                token=token,
                payload={
                    "store_id": store_id,
                    "name": f"Smoke {name}",
                    "description": "Created by smoke_test_demo.py",
                    "dag_json": dag,
                },
            )
            if st not in (200, 201) or not isinstance(created, dict) or not created.get("id"):
                res.fail(f"9. Reference workflow {name}", f"create status={st} body={created}")
                continue
            wf_id = created["id"]
            st_val, val_body = _request(
                base, "POST", f"/api/v1/workflows/{wf_id}/validate", token=token
            )
            is_valid = bool(val_body.get("is_valid")) if isinstance(val_body, dict) else False
            if st_val == 200 and is_valid == expected_valid:
                res.ok(f"9. Reference workflow {name}", f"is_valid={is_valid}")
            else:
                res.fail(
                    f"9. Reference workflow {name}",
                    f"status={st_val} expected_valid={expected_valid} "
                    f"actual={is_valid} body={val_body}",
                )
    else:
        res.skip(
            "9. Reference workflow validation",
            "Pass --include-writes to create & validate draft reference workflows",
        )

    # 10. Execution history
    st, execs = _request(base, "GET", "/api/v1/workflows/executions", token=token)
    if st == 200 and isinstance(execs, list):
        res.ok("10. Execution history", f"count={len(execs)}")
    else:
        res.fail("10. Execution history", f"status={st} body={execs}")

    print(
        f"\nSummary: {len(res.passed)} passed, "
        f"{len(res.skipped)} skipped, {len(res.failed)} failed"
    )
    return 0 if not res.failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

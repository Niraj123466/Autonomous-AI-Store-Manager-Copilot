# AI Usage & Engineering Review Log

## Feature `001-platform-foundation` — Platform Foundation and Multi-Manager Access

- **Date**: 2026-12-16
- **Spec Kit Workflow Executed**:
  1. `/speckit-constitution` — Ratified `.specify/memory/constitution.md` v1.0.0 from `MASTER_SRS.md` and `ARCHITECTURE_DECISION_REGISTER.md`.
  2. `/speckit-specify` — Authored `specs/001-platform-foundation/spec.md` and quality checklist.
  3. `/speckit-clarify` — Resolved 5 design questions (`ADR-035` auth/session lifecycle, env-driven Admin bootstrap, shared-store vs. manager-private isolation, immediate global deactivation revocation, append-only audit visibility).
  4. `/speckit-plan` & Remediation — Authored `plan.md`, `research.md`, `data-model.md`, `contracts/api-contracts.md`, `quickstart.md`, and applied `H1`, `M1`, `M2`, `M3`, `L1`, `L2` fixes.
  5. `/speckit-tasks` & `/speckit-analyze` — Generated 44 dependency-ordered tasks (`T001`–`T044`) with 0 open analysis issues.
  6. `/speckit-implement` — Implemented Phases 1–7 (`T001`–`T044`).

- **Key Review & Verification Findings**:
  - Added `backend/src/app/py.typed` (PEP 561) so `mypy --strict` type-checks the editable `app` package.
  - Updated FastAPI `Depends`/`Query` parameters in `deps.py`, `admin_users.py`, and `audit_logs.py` to `Annotated[...]` to satisfy `ruff` `B008`.
  - Validated `ruff check src tests`, `mypy src/app`, `alembic downgrade base` + `alembic upgrade head` against live PostgreSQL, and full `pytest -v` suite (`21 passed` in `1.58s`, covering all unit and live PostgreSQL integration tests).
  - Updated `backend/tests/conftest.py` to use SQLAlchemy 2.0 `join_transaction_mode="create_savepoint"` so service-level `db.commit()` calls stay isolated inside per-test savepoints.
  - Measured local PostgreSQL session-validation latency (`UserSession` + `User` indexed join, 100 samples): `p95 = 0.61ms` (target `< 20ms` p95).

## Feature `004-conversational-copilot` — Conversational Copilot

- **Date**: 2026-12-17
- **Spec Kit Workflow Executed**:
  1. `/speckit-specify` & Pre-Clarify Refinement — Authored `specs/004-conversational-copilot/spec.md`, aligned `COP-01`–`COP-04` and `SEC-01`–`SEC-02`, and preserved 5+5 activity scope.
  2. `/speckit-clarify` — Resolved 5 design questions (`ADR-042`–`ADR-044`: owner-only proposal confirmation with Admin view/reject, `15m` proposal TTL, ephemeral single-turn LangGraph state vs. PostgreSQL domain persistence, `30d` conversation retention independent of `AuditLog`, and `store_policy_permitted` vs. `admin_only` audit visibility).
  3. `/speckit-plan` & Architecture Validation — Authored `plan.md`, `research.md`, `data-model.md`, `contracts/copilot-api.md`, `quickstart.md`, and resolved `NOT_READY_FOR_TASKS` findings by adding reusable `HApprovalRequest` (`HApprovalService`) and WMS `TransferRequest` (`ADR-045`).
  4. `/speckit-tasks` & `/speckit-analyze` — Generated and refined 35 dependency-ordered tasks (`T001`–`T035`) with 0 critical/high analysis issues.
  5. `/speckit-implement` (Phases 1–8, `T001`–`T035`) — Implemented additive migration `0004_conversational_copilot.py`, repositories, `LLMProvider` (`GeminiLLMProvider` + `MockLLMProvider`), `WMSAdapter` transfer-request ops, `MCPTransport.call_tool`, `CopilotGraph` (`StateGraph`), `CopilotToolExecutor`, `HApprovalService`, `/api/v1/copilot/*` routes, security hardening, and documentation.

- **Key Review & Verification Findings**:
  - Caught and fixed `MON-02`–`MON-04` false-positive regex block in `copilot_guardrails.py` during Phase 3 security review.
  - Moved `CopilotGraph.run_turn(...)` before `user_msg` persistence in `CopilotService.submit_message` and added `IntegrityError` recovery on `uq_conv_messages_conv_idem` so LLM timeouts leave 0 orphaned user messages.
  - Verified `0004_conversational_copilot` upgrade, downgrade to `0003_mcp_tool_registry`, and re-upgrade on disposable PostgreSQL DBs without altering `store_manager` baseline data.
  - Fixed `SKU.unit_price` reference in `CopilotToolExecutor` for `AUT-12` post-approval PO creation.
  - Wrapped prior `user` history turns in `<untrusted_data source="history_user">` and scanned retrieved tool outputs for injection telemetry (`T032`).
  - Verified with `pytest` (Feature 004 + MCP transport tests and Feature 001–003 clean-DB regression suite), `ruff`, and `mypy --strict`. Note: `GeminiLLMProvider` was verified using mocked `google.genai` clients (`_FakeClient` / `MockLLMProvider`), not live Gemini API calls.


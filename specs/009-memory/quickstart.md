# Quickstart Validation Guide: Feature 009 — Manager & Store Memory

**Feature**: `009-memory` | **Date**: 2026-12-17

## Prerequisites

- PostgreSQL running and `backend/.env` configured.
- Python virtual environment in `backend/.venv`.

## 1. Apply Database Migration

```bash
cd backend
.venv/bin/alembic upgrade head
```

Expected: Migration `0007_manager_store_memory` applies cleanly on top of `0006_autonomous_execution`.

## 2. Run Automated Tests

```bash
cd backend
.venv/bin/pytest tests/unit/test_memory_service.py tests/integration/test_memory_api_and_rbac.py tests/integration/test_copilot_memory_integration.py -v
```

Expected: All unit, API/RBAC, isolation, Copilot memory integration, and prompt-injection tests pass.

## 3. Run Full Regression Suite

```bash
cd backend
.venv/bin/pytest -q
.venv/bin/ruff check src tests
.venv/bin/mypy src
```

Expected: All existing Features 001–006 tests and new Feature 009 tests pass with zero lint or type errors.

## 4. End-to-End Demo Verification Flow

1. **Save Manager Preference**: `PATCH /api/v1/memory/preferences` with `{"preferences": {"response_style": "concise_bullets"}}` as Manager 1.
2. **Save Store Fact**: `POST /api/v1/memory/stores` with `{"category": "delivery", "title": "Rear dock hours", "content": "Dairy deliveries arrive at the rear dock before 06:00."}` as Manager 1.
3. **Start New Copilot Conversation**: `POST /api/v1/copilot/conversations` and `POST /api/v1/copilot/conversations/{id}/messages` asking about dairy delivery scheduling.
4. **Verify**:
   - Copilot receives Manager 1's preference and Store 1's memory in `memory_context` and reflects them in the response.
   - Manager 2 (same org, different store or different user) cannot see Manager 1's preferences or cross-store memories (`403` / `authz.denied` audited).
   - Deleting the store memory (`DELETE /api/v1/memory/stores/{id}`) removes it from future Copilot turns while `AuditLog` entries remain intact.


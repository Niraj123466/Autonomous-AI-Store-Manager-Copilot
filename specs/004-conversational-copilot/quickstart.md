# Quickstart & Validation Guide: Conversational Copilot

**Feature**: `004-conversational-copilot`  
**Spec**: [spec.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/004-conversational-copilot/spec.md)  
**API Contracts**: [copilot-api.md](file:///Users/nirajvaijinathmore/Desktop/autonomous-store-manager/specs/004-conversational-copilot/contracts/copilot-api.md)

---

## 1. Prerequisites

1. PostgreSQL running with Features 001–003 migrations applied and demo seed data loaded (`seed-demo`).
2. Environment variables configured:
   - `DATABASE_URL` / `MIGRATION_DATABASE_URL`
   - `JWT_SECRET_KEY`
   - `GEMINI_API_KEY` (required only for live Gemini smoke test; `pytest` uses `MockLLMProvider` offline)
   - Optional: `CONVERSATION_RETENTION_DAYS=30`, `ACTION_PROPOSAL_TTL_MINUTES=15`

---

## 2. Database Migration

```bash
cd backend
alembic upgrade head
```

Verify tables `conversations`, `conversation_messages`, `action_proposals`, `h_approval_requests`, and `transfer_requests` exist with composite tenant foreign keys.

---

## 3. Automated Test Verification (`pytest`)

Run the Feature 004 unit, integration, and adversarial security test suites (offline with `MockLLMProvider` and `httpx.MockTransport`):

```bash
cd backend
pytest tests/unit/test_llm_provider.py \
       tests/unit/test_copilot_guardrails.py \
       tests/unit/test_copilot_kpis.py \
       tests/integration/test_copilot_intents.py \
       tests/integration/test_copilot_actions_and_h_approval.py \
       tests/integration/test_copilot_mcp_boundary.py \
       tests/integration/test_copilot_security_and_recovery.py
```

### Expected Outcomes Covered by Suite
1. **No Silent Writes (`SC-001`)**: `information_retrieval`, `analysis`, `planning`, and `clarification` prompts produce 0 DB writes.
2. **Confirmation & H-Approval (`SC-002`, `SC-003`)**: `AUT-22` [A] pauses in `pending_confirmation`, executes once on confirm, and verifies ticket creation; `AUT-12` [H] / `AUT-13` [H] create pending-approval requests without committing purchase/transfer.
3. **Crash Reconciliation (`SC-004`)**: Simulated crash in `executing` reconciles via `idempotency_key` without duplicate writes.
4. **LLM & MCP Resilience (`SC-005`)**: Simulated Gemini timeout/malformed JSON and unreachable MCP server fail cleanly with 0 partial mutations.
5. **Security (`SC-006`, `SC-007`)**: Out-of-domain queries declined; prompt injections in user text, complaint descriptions, and mock MCP tool outputs blocked; cross-store and non-owner confirmations return `403`.
6. **Retention Independence (`SC-008`)**: Purging expired conversations leaves `audit_logs` 100% intact.

---

## 4. Type Checking & Linting

```bash
cd backend
ruff check src tests
mypy src
```


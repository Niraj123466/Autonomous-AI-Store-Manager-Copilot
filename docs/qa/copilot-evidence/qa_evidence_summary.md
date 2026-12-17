# Copilot End-to-End Conversational QA — Evidence & Recordings

**Date**: 2026-12-18  
**Environment**: `http://127.0.0.1:5173/copilot` (React/Vite) + `http://127.0.0.1:8000` (FastAPI) + PostgreSQL `store_manager` + `gemini-3.5-flash-lite`  
**Demo Store**: `FreshMart Flagship Store #001 (STORE-001)` (`b627b91d-5c2b-4380-8760-1e730d76037e`)

---

## 1. Browser Session Recordings

- **Phase 3 (Monitoring QA — Q1–Q8 & Page Reload)**:
  `file:///Users/nirajvaijinathmore/.gemini/antigravity/brain/0bac38f7-5e57-4dc4-b6db-ebdde49d4d39/recording.mp4`
- **Phase 4 (Action Activities — Missing Params, Unknown SKU, AUT-11, AUT-22, AUT-30, AUT-12, AUT-13, Rejection, `/approvals`)**:
  `file:///Users/nirajvaijinathmore/.gemini/antigravity/brain/0bac38f7-5e57-4dc4-b6db-ebdde49d4d39/recording_2.mp4`
- **Phase 5 (Edge Cases — General Business, Summary, Multi-Intent, Unsupported, Unavailable, Out-of-Scope, False Premise, Prompt Injection, Cross-Store)**:
  `file:///Users/nirajvaijinathmore/.gemini/antigravity/brain/0bac38f7-5e57-4dc4-b6db-ebdde49d4d39/recording_3.mp4`

---

## 2. Database Verification Snapshot (Post-Phase 4, Read-Only)

### Inventory Balances (`SKU-001`, `SKU-005`)
- `SKU-001` at `WH-001`: `backroom_quantity: 30 -> 25`, `shelf_quantity: 1 -> 6` (**AUT-11** confirmed)
- `SKU-005` at `WH-002`: `backroom_quantity: 20 -> 15`; at `WH-001`: `backroom_quantity: 70 -> 75` (**AUT-13** approved & executed)

### Service Tickets (`AUT-22` & Rejection)
- `prop-6fe068092890476bb31bc72a9ff11ad5`: `"Damaged packaging on aisle 3"`, `priority=high`, `status=open` (**1** row)
- Rejected proposal `d69cd229-0326-45c9-b57a-d6ad188b3614` (`"spill in aisle 7"`): **0** rows created

### Operational Task (`AUT-30`)
- `ea32d3c1-cf42-48ea-b207-8fc9604a5451` (`DEMO-OVERDUE-001`): `status=open`, `escalation_level=2`, `escalated_at=2026-12-16 18:00:00+05:30` (proposal `c9b3473f-3a95-4d2e-9297-156c6c36094e` marked `failed` due to `task.status != "escalated"` check in `copilot_tool_executor.py:196`)

### Audit Log Events Verified
- `copilot.proposal`, `copilot.turn`, `copilot.rejection` (`d69cd229-...`)
- `copilot.h_approval.approved`, `wms.transfer_completed`, `wms.transfer_request_updated`, `copilot.h_approval.executed` (`8209367a-...`)
- `copilot.h_approval.approved`, `erp.requisition_status_updated`, `erp.purchase_order_created`, `copilot.h_approval.executed` (`d2a5a47c-...`)


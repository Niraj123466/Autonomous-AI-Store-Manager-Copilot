# API Contracts: Feature 009 — Manager & Store Memory

**Base Prefix**: `/api/v1/memory`  
**Auth**: Bearer JWT required on all endpoints (`get_current_context`).  
**Error Envelope**: Standard structured error responses (`401`, `403`, `404`, `422`).

---

## 1. Manager Personal Preferences (Strictly Owner-Only)

Reuses `User.preferences_json` from Feature 001. Always operates exclusively on `ctx.user` (never accepts a target `user_id`).

### `GET /api/v1/memory/preferences`
- **Access**: Any authenticated `Manager` or `Administrator` (own preferences only).
- **Response `200 OK`**:
  ```json
  {
    "preferences": {
      "response_style": "concise_bullets",
      "focus_area": "dairy_and_produce"
    }
  }
  ```

### `PATCH /api/v1/memory/preferences`
- **Access**: Any authenticated `Manager` or `Administrator` (own preferences only).
- **Request Body** (`UpdatePreferencesRequest`, strict — extra fields rejected with `422`):
  ```json
  {
    "preferences": {
      "response_style": "concise_bullets"
    }
  }
  ```
- **Response `200 OK`**: Same shape as `GET /api/v1/memory/preferences`.

---

## 2. Store Memory Management

### Authorization & Scope Rules
- **Manager**: `store_id` defaults to `ctx.store_id`. Providing a `store_id` different from `ctx.store_id` returns `403 MEMORY_FORBIDDEN` and records an `authz.denied` audit log.
- **Administrator**: May omit `store_id` on `GET /api/v1/memory/stores` to list across all stores in `ctx.organization_id`, or specify a `store_id` belonging to `ctx.organization_id`. On `POST`, `store_id` is required for Administrators (unless `ctx.store_id` is set). Specifying a `store_id` outside `ctx.organization_id` (or non-existent) returns `404 STORE_NOT_FOUND` / `403 MEMORY_FORBIDDEN` and audits cross-scope denial.

### `GET /api/v1/memory/stores`
- **Query Params**:
  - `store_id: UUID | None` (optional)
  - `category: str | None` (optional exact filter)
  - `include_inactive: bool = False` (optional)
  - `limit: int = 50` (`1..100`)
- **Response `200 OK`**:
  ```json
  {
    "items": [
      {
        "id": "uuid",
        "organization_id": "uuid",
        "store_id": "uuid",
        "category": "delivery",
        "title": "Rear dock dairy window",
        "content": "Dairy deliveries arrive at the rear dock before 06:00.",
        "is_active": true,
        "created_by_user_id": "uuid",
        "updated_by_user_id": "uuid",
        "created_at": "2026-12-17T12:00:00Z",
        "updated_at": "2026-12-17T12:00:00Z"
      }
    ]
  }
  ```

### `POST /api/v1/memory/stores`
- **Request Body** (`StoreMemoryCreate`, strict):
  ```json
  {
    "store_id": "uuid (optional for Manager; required for Admin without store_id)",
    "category": "delivery",
    "title": "Rear dock dairy window",
    "content": "Dairy deliveries arrive at the rear dock before 06:00.",
    "is_active": true
  }
  ```
- **Response `201 Created`**: Single `StoreMemoryOut` object.
- **Audit**: Records `store_memory.created`.

### `GET /api/v1/memory/stores/{memory_id}`
- **Response `200 OK`**: Single `StoreMemoryOut` object.
- **Errors**: `404 MEMORY_NOT_FOUND` if not found or outside `ctx.organization_id`; `403 MEMORY_FORBIDDEN` if Manager accesses another store's memory.

### `PATCH /api/v1/memory/stores/{memory_id}`
- **Request Body** (`StoreMemoryUpdate`, strict, all fields optional, at least one field required):
  ```json
  {
    "category": "delivery",
    "title": "Updated rear dock window",
    "content": "Dairy deliveries arrive at rear dock before 06:30.",
    "is_active": true
  }
  ```
- **Response `200 OK`**: Updated `StoreMemoryOut` object.
- **Audit**: Records `store_memory.updated`.

### `DELETE /api/v1/memory/stores/{memory_id}`
- **Response `204 No Content`**
- **Audit**: Records `store_memory.deleted` (audit log persists independently after deletion).

---

## 3. Copilot Integration Contract (Feature 004 Extension)

- **No breaking changes** to `/api/v1/copilot/conversations` or `/api/v1/copilot/conversations/{id}/messages`.
- On `submit_message`:
  - `MemoryService` loads caller's `preferences_json` (if non-empty) and top `<= 5` active `StoreMemory` records for `(ctx.organization_id, conv.store_id)` matching the message keywords/recency.
  - Passed to `CopilotGraph.run_turn(..., memory_context=...)` and wrapped in `<untrusted_data source="memory_context">`.
  - Conversation `history` remains strictly separate from `memory_context`.
  - All existing `ActionProposal`, `HApprovalRequest`, domain guardrails, and prompt-injection checks remain unchanged.


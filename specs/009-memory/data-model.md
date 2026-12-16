# Data Model: Feature 009 — Manager & Store Memory

**Feature**: `009-memory` | **Date**: 2026-12-17

## 1. Existing Entities Reused (No Schema Changes)

### `User` (`users` table — Feature 001)
- Reuses `preferences_json: JSONB` (`NOT NULL`, default `{}`) for manager-private personal preferences.
- Accessed strictly for `ctx.user` (`ctx.user_id`) in Feature 009 memory APIs and Copilot retrieval.

### `Conversation` & `ConversationMessage` (`conversations`, `conversation_messages` — Feature 004)
- Preserved unchanged for short-term conversation history (`MEM-01`) and configurable `retention_expires_at` (`MEM-04`).

### `AuditLog` (`audit_logs` — Feature 001)
- Preserved unchanged for independent audit retention (`MEM-04`). Records `store_memory.created`, `store_memory.updated`, `store_memory.deleted`, and `authz.denied` events.

---

## 2. New Entity: `StoreMemory` (`store_memories` table)

Persistent store-specific operational fact or note scoped to a single organization and store. Persists until manually updated or deleted.

### Columns

| Column | Type | Constraints / Default | Description |
|--------|------|-----------------------|-------------|
| `id` | `UUID` | Primary Key, default `uuid.uuid4` | Unique identifier |
| `organization_id` | `UUID` | `NOT NULL`, FK -> `organizations.id` (`ON DELETE RESTRICT`) | Tenant organization scope |
| `store_id` | `UUID` | `NOT NULL` | Store scope (paired with `organization_id` via composite FK) |
| `category` | `String(64)` | `NOT NULL`, default `'operational_note'` | Topic/category label (e.g. `operational_note`, `delivery`, `inventory`, `staffing`, `vendor`, `procedure`) |
| `title` | `String(160)` | `NOT NULL` | Concise summary/title of the store fact |
| `content` | `Text` | `NOT NULL` | Full operational note or fact |
| `is_active` | `Boolean` | `NOT NULL`, default `True` | Whether eligible for Copilot retrieval |
| `created_by_user_id` | `UUID \| None` | Nullable, FK -> `users.id` (`ON DELETE SET NULL`) | User who created the record |
| `updated_by_user_id` | `UUID \| None` | Nullable, FK -> `users.id` (`ON DELETE SET NULL`) | User who last updated the record |
| `created_at` | `DateTime(timezone=True)` | `NOT NULL`, `server_default=func.now()` | Creation timestamp |
| `updated_at` | `DateTime(timezone=True)` | `NOT NULL`, `server_default=func.now()`, `onupdate=func.now()` | Last update timestamp |

### Constraints & Indexes

- `fk_store_memories_org_store`: Composite `ForeignKeyConstraint(["organization_id", "store_id"], ["stores.organization_id", "stores.id"], ondelete="RESTRICT")` — guarantees `store_id` belongs to `organization_id`.
- `ck_store_memories_title_nonempty`: `CheckConstraint("length(btrim(title)) > 0")`
- `ck_store_memories_content_nonempty`: `CheckConstraint("length(btrim(content)) > 0")`
- `ck_store_memories_category_nonempty`: `CheckConstraint("length(btrim(category)) > 0")`
- `ix_store_memories_org_store_active`: `Index("ix_store_memories_org_store_active", "organization_id", "store_id", "is_active", "updated_at")`

### Validation Rules (Pydantic / Service Layer)

- `category`: stripped, length `1..64`, no null bytes.
- `title`: stripped, length `1..160`, no null bytes.
- `content`: stripped, length `1..4000`, no null bytes.
- `is_active`: boolean (default `True`).
- Extra fields rejected (`StrictRequestModel`).


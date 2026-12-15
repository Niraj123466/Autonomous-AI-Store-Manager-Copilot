# Data Model: `002-simulated-systems`

**Feature**: Simulated Supermarket Operational Systems  
**Database**: PostgreSQL 15+ (`ADR-014`)  
**ORM / Migrations**: SQLAlchemy 2.0.x + Alembic (`0002_simulated_systems.py`)

---

## 1. Entity-Relationship Overview (Extending Feature 001)

All new entities scope to `stores(id)` (from Feature 001) and use composite foreign keys `(store_id, <entity_id>)` wherever referencing `skus`, `warehouses`, `employees`, or `suppliers` to enforce same-store relational integrity at the database layer.

```text
stores (Feature 001)
  ├──< pos_transactions ──< pos_transaction_items >── skus (001)
  ├──< sales_targets
  ├──< suppliers ──< purchase_requisitions ──< purchase_orders >── skus (001)
  ├──< inventory_balances >── warehouses (001), skus (001)
  ├──< stock_movements >── warehouses (001), skus (001)
  ├──< employee_shifts >── employees (001)
  ├──< employee_availability >── employees (001)
  ├──< shift_coverage_requirements
  ├──< operational_tasks >── employees (001)
  ├──< customer_complaints ──< service_tickets >── employees (001)
  ├─── simulated_clocks (1:1 per store)
  └──< simulated_events (idempotent event_key per store)
```

---

## 2. New Tables, Columns, Constraints, and Indexes

> **Note on `warehouses` and `employees` composite FK targets**: `0001_platform_foundation` already defines `UNIQUE (store_id, id)` on `warehouses` and `skus`. If `employees` does not yet have `UNIQUE (store_id, id)`, migration `0002_simulated_systems` adds `uq_employees_store_id` on `employees(store_id, id)` so `employee_shifts`, `employee_availability`, `operational_tasks`, and `service_tickets` can enforce composite same-store FKs.

### 2.1 POS Domain

- **`pos_transactions`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `transaction_ref`: `VARCHAR(64)` (NOT NULL)
  - `transaction_type`: `VARCHAR(16)` (NOT NULL, `CHECK (transaction_type IN ('sale', 'return'))`)
  - `occurred_at`: `TIMESTAMPTZ` (NOT NULL — populated from store's `simulated_clocks.current_sim_time` when omitted)
  - `total_amount`: `NUMERIC(12, 2)` (NOT NULL, `CHECK (total_amount >= 0)`)
  - `notes`: `TEXT` (NULLABLE)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
  - **Constraints**: `UNIQUE (store_id, transaction_ref)`, `UNIQUE (store_id, id)`
  - **Indexes**: `ix_pos_transactions_store_occurred` (`store_id`, `occurred_at`)

- **`pos_transaction_items`**
  - `id`: `UUID` (PK)
  - `transaction_id`: `UUID` (NOT NULL)
  - `store_id`: `UUID` (NOT NULL)
  - `sku_id`: `UUID` (NOT NULL)
  - `quantity`: `INTEGER` (NOT NULL, `CHECK (quantity > 0)`)
  - `unit_price`: `NUMERIC(10, 2)` (NOT NULL, `CHECK (unit_price >= 0)`)
  - `line_total`: `NUMERIC(12, 2)` (NOT NULL, `CHECK (line_total >= 0)`)
  - **Constraints**:
    - `FOREIGN KEY (store_id, transaction_id) REFERENCES pos_transactions(store_id, id) ON DELETE CASCADE`
    - `FOREIGN KEY (store_id, sku_id) REFERENCES skus(store_id, id) ON DELETE RESTRICT`
  - **Indexes**: `ix_pos_items_transaction_id`, `ix_pos_items_store_sku` (`store_id`, `sku_id`)

- **`sales_targets`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `target_date`: `DATE` (NOT NULL)
  - `target_amount`: `NUMERIC(12, 2)` (NOT NULL, `CHECK (target_amount >= 0)`)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
  - `updated_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
  - **Constraints**: `UNIQUE (store_id, target_date)`

### 2.2 ERP Domain

- **`suppliers`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `supplier_code`: `VARCHAR(64)` (NOT NULL)
  - `name`: `VARCHAR(255)` (NOT NULL)
  - `contact_email`: `VARCHAR(255)` (NULLABLE)
  - `lead_time_days`: `INTEGER` (NOT NULL, `CHECK (lead_time_days >= 0)`)
  - `is_active`: `BOOLEAN` (NOT NULL, default `TRUE`)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
  - **Constraints**: `UNIQUE (store_id, supplier_code)`, `UNIQUE (store_id, id)`

- **`purchase_requisitions`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `requisition_ref`: `VARCHAR(64)` (NOT NULL)
  - `sku_id`: `UUID` (NOT NULL)
  - `supplier_id`: `UUID` (NOT NULL)
  - `requested_quantity`: `INTEGER` (NOT NULL, `CHECK (requested_quantity > 0)`)
  - `reason`: `TEXT` (NOT NULL)
  - `status`: `VARCHAR(32)` (NOT NULL, `CHECK (status IN ('pending', 'approved', 'rejected', 'converted', 'cancelled'))`)
  - `requested_at`: `TIMESTAMPTZ` (NOT NULL)
  - `updated_at`: `TIMESTAMPTZ` (NOT NULL)
  - **Constraints**:
    - `UNIQUE (store_id, requisition_ref)`
    - `FOREIGN KEY (store_id, sku_id) REFERENCES skus(store_id, id) ON DELETE RESTRICT`
    - `FOREIGN KEY (store_id, supplier_id) REFERENCES suppliers(store_id, id) ON DELETE RESTRICT`
  - **Valid Transitions**: `pending -> {approved, rejected, cancelled}`, `approved -> {converted, cancelled}`

- **`purchase_orders`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `po_number`: `VARCHAR(64)` (NOT NULL)
  - `requisition_id`: `UUID` (FK -> `purchase_requisitions.id`, NULLABLE, `ON DELETE SET NULL`)
  - `supplier_id`: `UUID` (NOT NULL)
  - `sku_id`: `UUID` (NOT NULL)
  - `ordered_quantity`: `INTEGER` (NOT NULL, `CHECK (ordered_quantity > 0)`)
  - `unit_cost`: `NUMERIC(10, 2)` (NOT NULL, `CHECK (unit_cost >= 0)`)
  - `status`: `VARCHAR(32)` (NOT NULL, `CHECK (status IN ('ordered', 'in_transit', 'received', 'overdue', 'cancelled'))`)
  - `ordered_at`: `TIMESTAMPTZ` (NOT NULL)
  - `expected_delivery_at`: `TIMESTAMPTZ` (NOT NULL)
  - `received_at`: `TIMESTAMPTZ` (NULLABLE)
  - `updated_at`: `TIMESTAMPTZ` (NOT NULL)
  - **Constraints**:
    - `UNIQUE (store_id, po_number)`
    - `FOREIGN KEY (store_id, sku_id) REFERENCES skus(store_id, id) ON DELETE RESTRICT`
    - `FOREIGN KEY (store_id, supplier_id) REFERENCES suppliers(store_id, id) ON DELETE RESTRICT`
  - **Valid Transitions**: `ordered -> {in_transit, received, overdue, cancelled}`, `in_transit -> {received, overdue, cancelled}`, `overdue -> {received, cancelled}`

### 2.3 WMS Domain

- **`inventory_balances`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `warehouse_id`: `UUID` (NOT NULL)
  - `sku_id`: `UUID` (NOT NULL)
  - `backroom_quantity`: `INTEGER` (NOT NULL, `CHECK (backroom_quantity >= 0)`)
  - `shelf_quantity`: `INTEGER` (NOT NULL, `CHECK (shelf_quantity >= 0)`)
  - `reserved_quantity`: `INTEGER` (NOT NULL, `default 0`, `CHECK (reserved_quantity >= 0)`)
  - `updated_at`: `TIMESTAMPTZ` (NOT NULL)
  - **Constraints**:
    - `UNIQUE (store_id, warehouse_id, sku_id)`
    - `CHECK (reserved_quantity <= backroom_quantity + shelf_quantity)`
    - `FOREIGN KEY (store_id, warehouse_id) REFERENCES warehouses(store_id, id) ON DELETE RESTRICT`
    - `FOREIGN KEY (store_id, sku_id) REFERENCES skus(store_id, id) ON DELETE RESTRICT`

- **`stock_movements`** *(Immutable Ledger)*
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `sku_id`: `UUID` (NOT NULL)
  - `from_warehouse_id`: `UUID` (NULLABLE)
  - `to_warehouse_id`: `UUID` (NULLABLE)
  - `movement_type`: `VARCHAR(32)` (NOT NULL, `CHECK (movement_type IN ('replenishment', 'transfer', 'receipt', 'adjustment', 'sale', 'return'))`)
  - `quantity_delta`: `INTEGER` (NOT NULL, `CHECK (quantity_delta != 0)`)
  - `reference_id`: `VARCHAR(128)` (NULLABLE)
  - `reason`: `TEXT` (NOT NULL)
  - `occurred_at`: `TIMESTAMPTZ` (NOT NULL)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
  - **Constraints**:
    - `FOREIGN KEY (store_id, sku_id) REFERENCES skus(store_id, id) ON DELETE RESTRICT`
  - **Indexes**: `ix_stock_movements_store_sku_occurred` (`store_id`, `sku_id`, `occurred_at`)

### 2.4 HR Domain

- **`employee_shifts`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `employee_id`: `UUID` (NOT NULL)
  - `shift_date`: `DATE` (NOT NULL)
  - `start_time`: `TIMESTAMPTZ` (NOT NULL)
  - `end_time`: `TIMESTAMPTZ` (NOT NULL, `CHECK (end_time > start_time)`)
  - `role_required`: `VARCHAR(128)` (NOT NULL)
  - `status`: `VARCHAR(32)` (NOT NULL, `CHECK (status IN ('scheduled', 'completed', 'absent', 'cancelled'))`)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
  - **Constraints**: `FOREIGN KEY (store_id, employee_id) REFERENCES employees(store_id, id) ON DELETE RESTRICT`
  - **Indexes**: `ix_employee_shifts_store_date` (`store_id`, `shift_date`)

- **`employee_availability`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `employee_id`: `UUID` (NOT NULL)
  - `available_date`: `DATE` (NOT NULL)
  - `start_time`: `TIMESTAMPTZ` (NOT NULL)
  - `end_time`: `TIMESTAMPTZ` (NOT NULL, `CHECK (end_time > start_time)`)
  - `is_available`: `BOOLEAN` (NOT NULL, default `TRUE`)
  - **Constraints**: `FOREIGN KEY (store_id, employee_id) REFERENCES employees(store_id, id) ON DELETE RESTRICT`

- **`shift_coverage_requirements`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `shift_date`: `DATE` (NOT NULL)
  - `window_start`: `TIMESTAMPTZ` (NOT NULL)
  - `window_end`: `TIMESTAMPTZ` (NOT NULL, `CHECK (window_end > window_start)`)
  - `role_required`: `VARCHAR(128)` (NOT NULL)
  - `required_count`: `INTEGER` (NOT NULL, `CHECK (required_count > 0)`)
  - **Constraints**: `UNIQUE (store_id, window_start, window_end, role_required)`

### 2.5 Task & Service Desk Domain

- **`operational_tasks`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `task_ref`: `VARCHAR(64)` (NOT NULL)
  - `title`: `VARCHAR(255)` (NOT NULL)
  - `description`: `TEXT` (NOT NULL)
  - `assigned_employee_id`: `UUID` (NULLABLE)
  - `priority`: `VARCHAR(16)` (NOT NULL, `CHECK (priority IN ('low', 'medium', 'high', 'critical'))`)
  - `status`: `VARCHAR(32)` (NOT NULL, `CHECK (status IN ('open', 'in_progress', 'completed', 'cancelled'))`)
  - `due_at`: `TIMESTAMPTZ` (NOT NULL)
  - `escalation_level`: `INTEGER` (NOT NULL, `default 0`, `CHECK (escalation_level >= 0)`)
  - `escalated_at`: `TIMESTAMPTZ` (NULLABLE)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL)
  - `updated_at`: `TIMESTAMPTZ` (NOT NULL)
  - **Constraints**:
    - `UNIQUE (store_id, task_ref)`
    - `FOREIGN KEY (store_id, assigned_employee_id) REFERENCES employees(store_id, id) ON DELETE RESTRICT` (`MATCH SIMPLE`)
  - **Valid Transitions**: `open -> {in_progress, completed, cancelled}`, `in_progress -> {completed, cancelled}`

- **`customer_complaints`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `complaint_ref`: `VARCHAR(64)` (NOT NULL)
  - `customer_name`: `VARCHAR(255)` (NULLABLE)
  - `category`: `VARCHAR(64)` (NOT NULL)
  - `description`: `TEXT` (NOT NULL)
  - `severity`: `VARCHAR(16)` (NOT NULL, `CHECK (severity IN ('low', 'medium', 'high', 'critical'))`)
  - `reported_at`: `TIMESTAMPTZ` (NOT NULL)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
  - **Constraints**: `UNIQUE (store_id, complaint_ref)`, `UNIQUE (store_id, id)`

- **`service_tickets`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `ticket_ref`: `VARCHAR(64)` (NOT NULL)
  - `complaint_id`: `UUID` (NULLABLE)
  - `title`: `VARCHAR(255)` (NOT NULL)
  - `priority`: `VARCHAR(16)` (NOT NULL, `CHECK (priority IN ('low', 'medium', 'high', 'critical'))`)
  - `status`: `VARCHAR(32)` (NOT NULL, `CHECK (status IN ('open', 'in_progress', 'escalated', 'resolved', 'closed'))`)
  - `assigned_queue`: `VARCHAR(64)` (NOT NULL)
  - `assigned_employee_id`: `UUID` (NULLABLE)
  - `sla_due_at`: `TIMESTAMPTZ` (NOT NULL)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL)
  - `updated_at`: `TIMESTAMPTZ` (NOT NULL)
  - **Constraints**:
    - `UNIQUE (store_id, ticket_ref)`
    - `FOREIGN KEY (store_id, complaint_id) REFERENCES customer_complaints(store_id, id) ON DELETE SET NULL` (`MATCH SIMPLE`)
    - `FOREIGN KEY (store_id, assigned_employee_id) REFERENCES employees(store_id, id) ON DELETE RESTRICT` (`MATCH SIMPLE`)
  - **Valid Transitions**: `open -> {in_progress, escalated, resolved, closed}`, `in_progress -> {escalated, resolved, closed}`, `escalated -> {in_progress, resolved, closed}`, `resolved -> {closed, open}`

### 2.6 Simulated Clock & Event Replay Domain

- **`simulated_clocks`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, UNIQUE, `ON DELETE RESTRICT`)
  - `current_sim_time`: `TIMESTAMPTZ` (NOT NULL)
  - `timezone`: `VARCHAR(64)` (NOT NULL, default `'UTC'`)
  - `last_advanced_by_user_id`: `UUID` (FK -> `users.id`, NULLABLE, `ON DELETE SET NULL`)
  - `updated_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)

- **`simulated_events`**
  - `id`: `UUID` (PK)
  - `store_id`: `UUID` (FK -> `stores.id`, NOT NULL, `ON DELETE RESTRICT`)
  - `event_key`: `VARCHAR(128)` (NOT NULL)
  - `event_type`: `VARCHAR(64)` (NOT NULL — e.g., `'pos.sale'`, `'pos.return'`, `'erp.delivery_received'`, `'wms.stock_adjustment'`, `'hr.shift_absent'`, `'desk.customer_complaint'`)
  - `scheduled_at`: `TIMESTAMPTZ` (NOT NULL)
  - `payload_json`: `JSONB` (NOT NULL, default `'{}'`)
  - `status`: `VARCHAR(16)` (NOT NULL, `CHECK (status IN ('pending', 'processed', 'failed'))`)
  - `is_out_of_order`: `BOOLEAN` (NOT NULL, default `FALSE`)
  - `processed_at`: `TIMESTAMPTZ` (NULLABLE)
  - `error_message`: `TEXT` (NULLABLE)
  - `created_at`: `TIMESTAMPTZ` (NOT NULL, default `now()`)
  - **Constraints**: `UNIQUE (store_id, event_key)`
  - **Indexes**: `ix_simulated_events_store_status_sched` (`store_id`, `status`, `scheduled_at`)

---

## 3. Runtime Role Grants (`app_runtime`)

- `GRANT SELECT, INSERT, UPDATE, DELETE` on `pos_transactions`, `pos_transaction_items`, `sales_targets`, `suppliers`, `purchase_requisitions`, `purchase_orders`, `inventory_balances`, `employee_shifts`, `employee_availability`, `shift_coverage_requirements`, `operational_tasks`, `customer_complaints`, `service_tickets`, `simulated_clocks`, `simulated_events` TO `app_runtime`.
- `GRANT SELECT, INSERT` on `stock_movements` TO `app_runtime` (immutable ledger).


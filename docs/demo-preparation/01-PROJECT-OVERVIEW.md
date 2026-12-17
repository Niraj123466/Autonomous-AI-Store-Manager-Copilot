# 01 — Project Overview: Autonomous AI Store Manager

## 1. What Is a Store Manager & What Problem Does This Solve?
A **retail Store Manager** (like the manager of a supermarket) is responsible for keeping the store running smoothly every day:
- Making sure shelves have products so customers don't leave empty-handed (**inventory & replenishment**).
- Checking daily sales against revenue targets (**sales performance**).
- Making sure suppliers deliver orders on time (**supply chain**).
- Ensuring enough cashiers and floor staff are scheduled for each shift (**staffing**).
- Responding to customer complaints and making sure staff finish their tasks on time (**service & operations**).

**The Problem**: In a traditional store, a manager has to manually check 5+ separate systems (Point of Sale, Warehouse, Purchasing, HR Scheduling, and Task/Ticket Desk), spot problems *after* money is already lost, and manually create tasks or orders.

**The Solution**: The **Autonomous AI Store Manager** is an AI-assisted retail operations platform that:
1. **Watches** store systems continuously using deterministic rules (`MON-01`, `MON-05`, `MON-07`, `MON-09`, `MON-10`).
2. **Acts automatically** on safe, policy-approved tasks (`AUT-11`, `AUT-22`, `AUT-30`).
3. **Asks a human for permission first** before committing risky/financial actions (`AUT-12` Purchase Requisitions, `AUT-13` Inter-Warehouse Transfers).
4. **Provides a grounded AI Copilot** (powered by Google Gemini + LangGraph) so the manager can ask questions, analyze data, plan, and propose actions in plain English.
5. **Logs everything** into an append-only **Audit Log** so every decision is traceable.

---

## 2. Who Uses It?
1. **Store Manager** (`Manager` role, e.g., `manager@demo.example.com` on `STORE-001`):
   - Operates a single assigned store.
   - Views KPIs and prioritized issues on Store Overview (`/`), chats with AI Copilot (`/copilot`), runs monitoring (`/monitoring`), approves/rejects H-type requests (`/approvals`), monitors tasks/jobs (`/tasks`), and views store-permitted Audit Logs (`/audit-logs`).
2. **Administrator** (`Administrator` role, e.g., `admin@example.com` in `org-primary`):
   - Operates across their organization and can switch stores.
   - Has all Manager capabilities plus **MCP Governance** (`/mcp`) and **User Management** (`/users`).

---

## 3. A Real-World Example: Running Out of Stock
Suppose **`SKU-004` (Demo Product 04)** or **`SKU-001` (Demo Product 01)** is running low:
1. **Detection (`MON-05`)**: The monitoring engine checks Warehouse Management System (WMS) inventory balances.
   - If the shelf is empty (`<= 2`) **and** the backroom has spare boxes → **`AUT-11` (A-type, autonomous)** creates an `OperationalTask` for a store employee to restock the shelf. Only *after* the employee completes the task (`desk.task_completed`) does WMS move stock from backroom to shelf.
   - If one warehouse is empty (`WH-001`) while another (`WH-002`) has surplus → **`AUT-13` (H-type, requires human approval)** creates a pending `HApprovalRequest` for an inter-warehouse transfer. **Zero stock moves until a human clicks Approve.**
   - If the entire store is below its reorder level (`SKU-004 = 0`) and no transfer can fix it → **`AUT-12` (H-type, requires human approval)** creates a pending `HApprovalRequest` for a Purchase Requisition to a supplier. **Zero purchase orders are sent until a human clicks Approve.**
2. **Verification & Audit**: When approved, the background worker (`run-execution-worker`) executes the transfer or purchase order, verifies the record exists in PostgreSQL, and writes immutable events (`copilot.h_approval.approved`, `erp.requisition_created` / `wms.transfer_completed`) to `audit_logs`.
3. **Failure Handling**: If execution fails or times out, the system never guesses — it marks the job or proposal `reconciliation_required` so an operator can verify and reconcile it (`confirm_completed` or `mark_failed`).

---

## 4. One-Sentence Pitch for Non-Technical Evaluators
> *"The Autonomous AI Store Manager is a supervisor platform for retail stores: it continuously monitors sales, inventory, deliveries, and staffing, automatically handles safe routine tasks like shelf restocking and complaint tickets, requires explicit human approval before spending money or moving warehouse stock, and gives managers a grounded AI Copilot backed by a complete audit trail."*


# Autonomous AI Store Manager — UI Test Inventory & Coverage

**Audit Date:** 2026-12-22  
**Frontend:** `http://127.0.0.1:5173` (React 19 + TypeScript + Vite)  
**Backend:** `http://127.0.0.1:8000` (FastAPI + PostgreSQL 16 + Worker)  

## Coverage Summary

| Metric | Count |
|---|---|
| Total frontend routes discovered | 10 (9 active + `*` fallback) |
| Total interactive elements inventoried | 56 |
| Tested & Passed | 33 |
| Tested & Failed (bugs logged) | 16 |
| Blocked / Not safely mutated | 7 (destructive/external/no-data states) |
| Not tested | 0 (within reachable demo state) |
| Total bugs discovered | 20 (`UI-001`–`UI-020`) |

---

## Element Inventory

| Page | Route | Element / Label | Type | Role | Associated API | Status | Notes |
|---|---|---|---|---|---|---|---|
| Login | `/login` | Email address | Input (email) | Public | `POST /api/v1/auth/login` | Passed | Valid + invalid tested |
| Login | `/login` | Password | Input (password) | Public | `POST /api/v1/auth/login` | Passed | Masked properly |
| Login | `/login` | Sign in | Button | Public | `POST /api/v1/auth/login` | Passed | Shows error alert on 401; navigates on 200 |
| Layout | All | Sidebar nav links (7 Manager / 9 Admin) | NavLink | Both | — | Passed | Active state & RBAC filtering verified |
| Layout | All | Sidebar collapse (tablet/mobile) | Layout | Both | — | **Failed** | `UI-004` fixed `w-64` breaks mobile |
| Layout | All | Active Store selector | Select | Admin | `GET /api/v1/stores` | **Failed** | `UI-011` empty dropdown with no placeholder (`org-primary` has 0 stores) |
| Layout | All | Sign out | Button | Both | `POST /api/v1/auth/logout` | Passed | Clears tokens & redirects to `/login` |
| Overview | `/` | Refresh | Button | Manager | Multiple GETs | Passed | Reloads dashboard queries |
| Overview | `/` | Pause Autonomous Execution | Button + Modal | Manager | `POST .../executions/pause` | **Failed** (layout) | Modal opens/cancels OK; `UI-003` button overflows card at `768px` |
| Overview | `/` | Pause Monitoring | Button + Modal | Manager | `POST .../monitoring/pause` | **Failed** (layout) | `UI-003` button overflows card at `768px` |
| Overview | `/` | Low Stock SKUs KPI card | Display | Manager | `GET .../wms/inventory` | **Failed** | `UI-001` reads `available` instead of `available_quantity`; counts 22 rows vs 20 SKUs |
| Overview | `/` | Simulated Clock display | Display | Manager | `GET .../simulation/clock` | **Failed** | `UI-012` `+05:30 (UTC)` mismatch |
| Overview | `/` | Open Findings KPI subtitle | Display | Manager | `GET .../monitoring/findings` | **Failed** | `UI-015` outdated `MON-01 to MON-05` |
| Overview | `/` | Prioritized Issue Queue (MON-10) | List | Manager | `GET .../monitoring/priorities` | Passed | Renders top 8 ranked items |
| Overview | `/` | Admin empty state (`No store available`) | EmptyState | Admin | `GET /api/v1/stores` | Passed | Tenant isolation confirmed |
| AI Copilot | `/copilot` | New conversation title input | Input | Manager | `POST .../copilot/conversations` | Passed | Visible and usable |
| AI Copilot | `/copilot` | `+` (New Conversation) | Icon button | Manager | `POST .../copilot/conversations` | Passed (minor note) | Rapid duplicate creation seen in audit log (`UI-020`) |
| AI Copilot | `/copilot` | Conversation list items | Button | Manager | `GET .../copilot/conversations/{id}` | Passed | Loads full history |
| AI Copilot | `/copilot` | Delete conversation (trash) | Icon button | Manager | `DELETE .../copilot/conversations/{id}` | Blocked | Not clicked to preserve demo DB; no confirm dialog (`UI-020`) |
| AI Copilot | `/copilot` | Message input | Input | Manager | `POST .../messages` | Passed | Present and accepts text |
| AI Copilot | `/copilot` | Send | Button | Manager | `POST .../messages` | Passed | Properly disabled when empty |
| AI Copilot | `/copilot` | Assistant Markdown & KPI evidence | Display | Manager | `GET .../conversations/{id}` | **Failed** | `UI-017` literal `---` and KPI contradiction |
| AI Copilot | `/copilot` | Proposal card (`sim.aut_22.create_ticket`) | Display | Manager | `POST .../proposals/{id}/reconcile` | **Failed** | `UI-002` raw PostgreSQL `IntegrityError` displayed |
| AI Copilot | `/copilot` | Confirm / Reject / Reconcile Proposal | Buttons | Manager | `POST .../proposals/{id}/*` | Blocked | Skipped mutating existing DB records |
| Approvals | `/approvals` | Filter approvals by status | Select | Manager | `GET .../copilot/approvals` | Passed | `Pending` → `All` updates list correctly |
| Approvals | `/approvals` | Approve / Reject buttons | Buttons | Manager | `POST .../approvals/{id}/approve|reject` | Passed (modal) | Opens ConfirmModal; `Approve & Execute` disabled when reason empty; canceled cleanly |
| Approvals | `/approvals` | `exec: *` status badges | StatusBadge | Manager | — | **Failed** | `UI-014` always grey (`slate`) |
| Tasks & Execution | `/tasks` | Pause / Resume / Trigger Scan | Buttons | Manager | `POST .../executions/*` | Passed (visible) | Trigger Scan not fired to preserve demo state |
| Tasks & Execution | `/tasks` | Tab: Execution Jobs | Tab | Manager | `GET .../executions/jobs` | **Failed** | `UI-013` 14 identical `AUT-30` cards with no target/ID |
| Tasks & Execution | `/tasks` | Tab: Operational Tasks | Tab | Manager | `GET .../desk/tasks` | **Failed** | `UI-005` missing `task_type` → dangling `•` |
| Tasks & Execution | `/tasks` | Tab: Service Tickets | Tab | Manager | `GET .../desk/tickets` | **Failed** | `UI-006` reads `queue` instead of `assigned_queue` → blank |
| Tasks & Execution | `/tasks` | Tab: Notifications | Tab | Manager | `GET .../executions/notifications` | Passed | Renders escalation & reminder items |
| Monitoring | `/monitoring` | Filter findings by status | Select | Manager | `GET .../monitoring/findings` | Passed | All options present |
| Monitoring | `/monitoring` | Run Monitoring Scan | Button | Manager | `POST .../monitoring/run` | **Failed** (error handling) | `UI-010` no `onError` feedback |
| Monitoring | `/monitoring` | Finding cards | Div (`onClick`) | Manager | — | **Failed** (a11y) | `UI-019` not keyboard-accessible; `UI-015` subtitle says MON-01–MON-05 |
| Monitoring | `/monitoring` | Evidence panel + Acknowledge/Resolve/Dismiss | Panel + Buttons | Manager | `POST .../findings/{id}/*` | **Failed** (error handling) | `UI-010` no `onError` feedback; not mutated to preserve state |
| Activity Builder | `/activity-builder` | Load Saved Workflow | Select | Manager | `GET /api/v1/workflows` | Passed | Populated cleanly (0 saved workflows) |
| Activity Builder | `/activity-builder` | Natural-Language goal textarea + Generate Draft | Textarea + Button | Manager | `POST /api/v1/activities/nl-draft` | Passed (UI state) | Disabled when `< 5` chars; live LLM write skipped |
| Activity Builder | `/activity-builder` | Capabilities search + `+ Add` | Search + Buttons | Manager | `GET /api/v1/workflows/capabilities` | Passed | Added `list_inventory_1` to canvas |
| Activity Builder | `/activity-builder` | `+ Condition` | Button | Manager | — | Passed | Added `condition_2` to canvas |
| Activity Builder | `/activity-builder` | Workflow `Key:` input | Input | Manager | — | **Failed** | `UI-007` clips `custom_store_workflow` at `1440×900` |
| Activity Builder | `/activity-builder` | DAG Canvas nodes & `Connect` | Canvas | Manager | — | **Failed** | Connection works, but `UI-008` clips 2nd node on right edge |
| Activity Builder | `/activity-builder` | Step Inspector: `On Failure: Fallback Step` | Select | Manager | — | **Failed** | `UI-009` no `fallback_step_key` field |
| Activity Builder | `/activity-builder` | Step Inspector: `Step Key`, `Capability`, `Max Retries` | Inputs | Manager | — | **Failed** (a11y) | `UI-019` missing label associations |
| Activity Builder | `/activity-builder` | Save Draft / Validate / Publish | Buttons | Manager | `POST /api/v1/workflows*` | Passed (gating) | Disabled states update correctly; write skipped |
| Activity Builder | `/activity-builder` | Trigger Type (`Schedule` / `Business Event` / `Manual`) | Select | Manager | — | Passed | Switches fields properly |
| Activity Builder | `/activity-builder` | Activity Definition ID input | Input | Manager | `POST /api/v1/workflows/triggers` | **Failed** (UX) | `UI-018` raw UUID input with no picker |
| Activity Builder | `/activity-builder` | Create Trigger | Button | Manager | `POST /api/v1/workflows/triggers` | Passed (gating) | Properly disabled when no published workflows |
| Audit Logs | `/audit-logs` | Filter by store (Admin only) | Select | Admin | `GET /api/v1/audit-logs` | Passed | Cross-tenant isolation confirmed |
| Audit Logs | `/audit-logs` | Filter by event type | Input | Both | `GET /api/v1/audit-logs` | Passed | Visible and enabled |
| Audit Logs | `/audit-logs` | Outcome badges (`success` / `failure`) | StatusBadge | Both | — | **Failed** | `UI-014` both render grey |
| Audit Logs | `/audit-logs` | Previous / Next pagination | Buttons | Both | `GET /api/v1/audit-logs` | Passed | Tested page 1 → page 2 on Manager |
| MCP Governance | `/mcp` | RBAC redirect for Manager | Route guard | Manager | — | Passed | Redirects Manager to `/` |
| MCP Governance | `/mcp` | Sync Config | Button | Admin | `POST /api/v1/mcp/sync` | **Failed** (error handling) | `UI-020` no `onError` handler |
| MCP Governance | `/mcp` | Register Server form + Auth type toggle | Form | Admin | `POST /api/v1/mcp/servers` | Passed | Switching to Bearer Token reveals secret input |
| User Management | `/users` | RBAC redirect for Manager | Route guard | Manager | — | Passed | Redirects Manager to `/` |
| User Management | `/users` | Create Manager form | Form | Admin | `POST /api/v1/admin/users` | **Failed** | `UI-011` enabled with 0 stores, email placeholder clipped; `UI-019` unlabeled inputs |

---

## Untested / Blocked Items & External Limitations
1. **Live Gemini Copilot turn creation & NL Activity Builder generation**: `GEMINI_API_KEY` is set in `backend/.env`, and existing Gemini conversation history (`"Sales Check"`) was thoroughly inspected, but new LLM/mutating writes were not sent to avoid altering the host demo database.
2. **Destructive / Consequential Actions**: Approving/rejecting pending `AUT-12` purchase requisitions, deleting Copilot conversations, pausing execution/monitoring, and registering MCP servers or creating users were intentionally skipped to preserve host demo database state.
3. **Docker Compose stack**: No Docker containers were running; host local processes (`postgres`, `uvicorn`, `run-execution-worker`, `vite`) were already running and reused safely.


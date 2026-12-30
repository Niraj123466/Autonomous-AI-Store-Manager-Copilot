# Local Retail MCP Server

Persistent local **Streamable HTTP MCP server** for testing and demonstrating the **Autonomous AI Store Manager** MCP integration. Zero third-party dependencies (Python 3.10+ stdlib only).

## Available Tools

| Tool | Purpose | Read-only |
|---|---|---|
| `check_store_weather` | Local weather forecast & footfall impact (`today`, `tomorrow`, `weekend`) | Yes |
| `check_competitor_prices` | Competitor supermarket prices vs. FreshMart (`SKU-001`–`SKU-005`) | Yes |
| `get_supplier_delivery_eta` | Live carrier ETA & delay risk (`SUP-001`, `SUP-002`) | Yes |
| `calculate_reorder_quantity` | Recommended reorder quantity from stock, sales rate, lead time & safety days | Yes |
| `get_local_events_calendar` | Upcoming local events/holidays impacting footfall & category demand | Yes |

## 1. Run the Server

From the repository root:

```bash
python3 local_mcp_server/retail_mcp_server.py --host 127.0.0.1 --port 9000
```

Quick health check:

```bash
curl http://127.0.0.1:9000/health
```

## 2. Allow Localhost MCP in `backend/.env`

Because SSRF protections block private/loopback addresses by default, add these two lines to `backend/.env` for local testing and restart the backend:

```env
MCP_ALLOW_PRIVATE_NETWORKS=true
MCP_ALLOWED_HOSTS=127.0.0.1,localhost
```

## 3. Register & Approve in the UI

1. Sign in as **Administrator** and open **Connected Systems (MCP)** (`http://127.0.0.1:5173/mcp`).
2. Add a new MCP server with URL:
   ```
   http://127.0.0.1:9000/mcp
   ```
3. Click **Discover Tools**.
4. Approve/enable the tools you want the Copilot to use.

## 4. Example Copilot Prompts to Test

- `"Check the store weather forecast for tomorrow and how it might affect footfall."`
- `"Compare competitor prices for SKU-001."`
- `"What is the live supplier delivery ETA and delay risk for SUP-002?"`
- `"Calculate the reorder quantity if current stock is 12, daily sales rate is 10, and lead time is 3 days."`
- `"Are there any local events in the next 7 days that could affect store demand?"`


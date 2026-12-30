#!/usr/bin/env python3
"""Persistent local Streamable HTTP MCP server for testing Autonomous AI Store Manager.

Zero third-party dependencies — runs with Python 3.10+ stdlib only.
Exposes:
  - GET  /health   Liveness check
  - POST /mcp      JSON-RPC 2.0 MCP endpoint (initialize, tools/list, tools/call)

Usage:
  python3 local_mcp_server/retail_mcp_server.py
  python3 local_mcp_server/retail_mcp_server.py --host 127.0.0.1 --port 9000
"""

from __future__ import annotations

import argparse
import json
import math
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SERVER_NAME = "retail-local-mcp"
SERVER_VERSION = "1.0.0"
DEFAULT_PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_VERSIONS = {"2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26"}

# Deterministic sample retail data for testing and demos
_WEATHER_BY_DAY: dict[str, dict[str, Any]] = {
    "today": {
        "condition": "Partly Cloudy",
        "temp_c": 24,
        "rain_probability_pct": 15,
        "footfall_impact_pct": 0,
        "recommendation": "Normal footfall expected; maintain standard staffing.",
    },
    "tomorrow": {
        "condition": "Heavy Rain",
        "temp_c": 19,
        "rain_probability_pct": 80,
        "footfall_impact_pct": -15,
        "recommendation": "Expect ~15% lower walk-in traffic; emphasize delivery/pickup orders.",
    },
    "weekend": {
        "condition": "Sunny",
        "temp_c": 27,
        "rain_probability_pct": 5,
        "footfall_impact_pct": 18,
        "recommendation": "Expect +18% footfall; increase cold beverage, snack, and produce stock.",
    },
}

_COMPETITOR_PRICES: dict[str, dict[str, Any]] = {
    "SKU-001": {
        "product_name": "Whole Milk 1L",
        "our_price": 3.50,
        "competitors": {"MarketPlus": 3.45, "ValueGrocer": 3.39, "QuickMart": 3.69},
    },
    "SKU-002": {
        "product_name": "Sourdough Bread Loaf",
        "our_price": 4.20,
        "competitors": {"MarketPlus": 4.49, "ValueGrocer": 4.10, "QuickMart": 4.55},
    },
    "SKU-003": {
        "product_name": "Organic Eggs (12pk)",
        "our_price": 5.99,
        "competitors": {"MarketPlus": 6.15, "ValueGrocer": 5.79, "QuickMart": 6.29},
    },
    "SKU-004": {
        "product_name": "Fresh Bananas (1kg)",
        "our_price": 1.80,
        "competitors": {"MarketPlus": 1.85, "ValueGrocer": 1.75, "QuickMart": 1.99},
    },
    "SKU-005": {
        "product_name": "Extra Virgin Olive Oil 500ml",
        "our_price": 9.50,
        "competitors": {"MarketPlus": 9.99, "ValueGrocer": 9.25, "QuickMart": 10.49},
    },
}

_SUPPLIER_ETAS: dict[str, dict[str, Any]] = {
    "SUP-001": {
        "supplier_name": "FreshValley Distributors",
        "shipment_id": "SHP-2026-1042",
        "carrier": "ColdChain Express",
        "status": "in_transit",
        "delay_risk": "low",
        "eta_hours": 14,
        "notes": "Temperature-controlled truck departed central hub on schedule.",
    },
    "SUP-002": {
        "supplier_name": "Metro Pantry Wholesale",
        "shipment_id": "SHP-2026-1049",
        "carrier": "SwiftFreight Regional",
        "status": "delayed",
        "delay_risk": "high",
        "eta_hours": 36,
        "notes": "Route congestion reported; estimated 12-hour delay on dry goods pallet.",
    },
}

_LOCAL_EVENTS: list[dict[str, Any]] = [
    {
        "event_name": "City Marathon",
        "days_from_now": 2,
        "expected_footfall_change_pct": 22,
        "high_demand_categories": ["beverages", "snacks", "bakery"],
        "notes": "Road closures near main entrance until 11:00 AM; peak rush expected after noon.",
    },
    {
        "event_name": "Neighborhood Farmers Market",
        "days_from_now": 4,
        "expected_footfall_change_pct": -8,
        "high_demand_categories": ["dairy", "pantry"],
        "notes": "Slight dip in fresh produce walk-ins during morning hours.",
    },
    {
        "event_name": "Long Weekend Holiday",
        "days_from_now": 6,
        "expected_footfall_change_pct": 30,
        "high_demand_categories": ["beverages", "dairy", "meat", "bakery"],
        "notes": "Recommend extra cashier coverage and backroom replenishment Friday evening.",
    },
]

TOOLS: list[dict[str, Any]] = [
    {
        "name": "check_store_weather",
        "description": (
            "Get the local weather forecast and estimated supermarket footfall impact "
            "for today, tomorrow, or the weekend."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "day": {
                    "type": "string",
                    "description": "Forecast window: 'today', 'tomorrow', or 'weekend'.",
                    "enum": ["today", "tomorrow", "weekend"],
                },
                "city": {
                    "type": "string",
                    "description": "Optional store city name.",
                },
            },
            "required": ["day"],
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "check_competitor_prices",
        "description": (
            "Compare FreshMart's price against nearby competitor supermarkets for a SKU code "
            "(e.g. SKU-001 through SKU-005). Omit sku_code to return all tracked SKUs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sku_code": {
                    "type": "string",
                    "description": "Optional SKU code such as SKU-001.",
                }
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "get_supplier_delivery_eta",
        "description": (
            "Check live carrier shipment ETA and delay risk for a supermarket supplier "
            "(e.g. SUP-001, SUP-002)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "supplier_code": {
                    "type": "string",
                    "description": "Supplier code such as SUP-001 or SUP-002.",
                }
            },
            "required": ["supplier_code"],
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "calculate_reorder_quantity",
        "description": (
            "Calculate a recommended supermarket reorder quantity based on current stock, "
            "daily sales rate, supplier lead time, and safety buffer days."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "current_stock": {"type": "number", "description": "Current on-hand units."},
                "daily_sales_rate": {
                    "type": "number",
                    "description": "Average units sold per day.",
                },
                "lead_time_days": {
                    "type": "number",
                    "description": "Supplier delivery lead time in days.",
                },
                "safety_days": {
                    "type": "number",
                    "description": "Extra safety buffer days (default 2).",
                },
            },
            "required": ["current_stock", "daily_sales_rate", "lead_time_days"],
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "get_local_events_calendar",
        "description": (
            "List upcoming local community events and holidays that affect supermarket "
            "footfall and category demand."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "days_ahead": {
                    "type": "integer",
                    "description": "Look-ahead window in days (default 7).",
                }
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
]


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "check_store_weather":
        raw_day = arguments.get("day")
        if raw_day is None or not isinstance(raw_day, str) or not raw_day.strip():
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Missing required argument 'day'. "
                            "Use 'today', 'tomorrow', or 'weekend'."
                        ),
                    }
                ],
            }
        day = raw_day.strip().lower()
        city = str(arguments.get("city", "Store City")).strip() or "Store City"
        forecast = _WEATHER_BY_DAY.get(day)
        if not forecast:
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": f"Unsupported day '{day}'. Use 'today', 'tomorrow', or 'weekend'.",
                    }
                ],
            }
        result = {"city": city, "day": day, "source": SERVER_NAME, **forecast}
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}]}

    if name == "check_competitor_prices":
        sku_code = arguments.get("sku_code")
        if sku_code:
            key = str(sku_code).strip().upper()
            item = _COMPETITOR_PRICES.get(key)
            if not item:
                return {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Unknown SKU '{key}'. Available: "
                                f"{', '.join(sorted(_COMPETITOR_PRICES))}"
                            ),
                        }
                    ],
                }
            payload = {"sku_code": key, **item}
        else:
            payload = {"items": _COMPETITOR_PRICES}
        return {"content": [{"type": "text", "text": json.dumps(payload, indent=2)}]}

    if name == "get_supplier_delivery_eta":
        code = str(arguments.get("supplier_code", "")).strip().upper()
        info = _SUPPLIER_ETAS.get(code)
        if not info:
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"Unknown supplier '{code}'. Available: "
                            f"{', '.join(sorted(_SUPPLIER_ETAS))}"
                        ),
                    }
                ],
            }
        eta_utc = (datetime.now(UTC) + timedelta(hours=int(info["eta_hours"]))).isoformat()
        payload = {"supplier_code": code, "estimated_arrival_utc": eta_utc, **info}
        return {"content": [{"type": "text", "text": json.dumps(payload, indent=2)}]}

    if name == "calculate_reorder_quantity":
        try:
            current_stock = float(arguments["current_stock"])
            daily_sales_rate = float(arguments["daily_sales_rate"])
            lead_time_days = float(arguments["lead_time_days"])
            safety_days = float(arguments.get("safety_days", 2.0))
        except (KeyError, TypeError, ValueError) as exc:
            return {
                "isError": True,
                "content": [{"type": "text", "text": f"Invalid numeric argument: {exc}"}],
            }
        if daily_sales_rate < 0 or lead_time_days < 0 or safety_days < 0 or current_stock < 0:
            return {
                "isError": True,
                "content": [{"type": "text", "text": "All inputs must be non-negative numbers."}],
            }
        target_stock = daily_sales_rate * (lead_time_days + safety_days)
        recommended_qty = max(0, math.ceil(target_stock - current_stock))
        days_of_cover = (
            round(current_stock / daily_sales_rate, 1) if daily_sales_rate > 0 else None
        )
        payload = {
            "current_stock": current_stock,
            "daily_sales_rate": daily_sales_rate,
            "lead_time_days": lead_time_days,
            "safety_days": safety_days,
            "target_stock_level": math.ceil(target_stock),
            "days_of_cover": days_of_cover,
            "recommended_reorder_quantity": recommended_qty,
        }
        return {"content": [{"type": "text", "text": json.dumps(payload, indent=2)}]}

    if name == "get_local_events_calendar":
        raw_days = arguments.get("days_ahead")
        if raw_days is None:
            days_ahead = 7
        elif isinstance(raw_days, bool) or not isinstance(raw_days, int):
            if isinstance(raw_days, str) and raw_days.strip().lstrip("-").isdigit():
                days_ahead = int(raw_days.strip())
            else:
                return {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Invalid argument 'days_ahead': must be an integer "
                                "between 0 and 365."
                            ),
                        }
                    ],
                }
        else:
            days_ahead = raw_days
        if days_ahead < 0 or days_ahead > 365:
            return {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Invalid argument 'days_ahead': must be an integer "
                            "between 0 and 365."
                        ),
                    }
                ],
            }
        today = datetime.now(UTC).date()
        events = [
            {
                **ev,
                "date": (today + timedelta(days=int(ev["days_from_now"]))).isoformat(),
            }
            for ev in _LOCAL_EVENTS
            if int(ev["days_from_now"]) <= days_ahead
        ]
        payload = {"days_ahead": days_ahead, "events": events}
        return {"content": [{"type": "text", "text": json.dumps(payload, indent=2)}]}

    return {
        "isError": True,
        "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
    }


class MCPRequestHandler(BaseHTTPRequestHandler):
    server_version = f"{SERVER_NAME}/{SERVER_VERSION}"

    def _send_json(
        self,
        status_code: int,
        payload: dict[str, Any],
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/health":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "server": SERVER_NAME,
                    "version": SERVER_VERSION,
                    "tools": [t["name"] for t in TOOLS],
                },
            )
            return
        self._send_json(404, {"error": "Not found. Use GET /health or POST /mcp."})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") != "/mcp":
            self._send_json(404, {"error": "Not found. Use POST /mcp."})
            return

        content_len = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(content_len) if content_len > 0 else b""
        try:
            request = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error: invalid JSON."},
                },
            )
            return

        if not isinstance(request, dict):
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request."},
                },
            )
            return

        req_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params") or {}
        if not isinstance(params, dict):
            params = {}

        requested_version = self.headers.get("MCP-Protocol-Version") or str(
            params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
        )
        protocol_version = (
            requested_version
            if requested_version in SUPPORTED_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        session_id = self.headers.get("Mcp-Session-Id") or str(uuid.uuid4())
        resp_headers = {
            "MCP-Protocol-Version": protocol_version,
            "Mcp-Session-Id": session_id,
        }

        # Notifications require no JSON-RPC body
        if req_id is None and str(method).startswith("notifications/"):
            self.send_response(202)
            for k, v in resp_headers.items():
                self.send_header(k, v)
            self.end_headers()
            return

        if method == "initialize":
            self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": protocol_version,
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    },
                },
                extra_headers=resp_headers,
            )
            return

        if method == "tools/list":
            self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": TOOLS},
                },
                extra_headers=resp_headers,
            )
            return

        if method == "tools/call":
            tool_name = str(params.get("name", ""))
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": "arguments must be an object."},
                    },
                    extra_headers=resp_headers,
                )
                return
            result = _call_tool(tool_name, arguments)
            self._send_json(
                200,
                {"jsonrpc": "2.0", "id": req_id, "result": result},
                extra_headers=resp_headers,
            )
            return

        self._send_json(
            200,
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            },
            extra_headers=resp_headers,
        )

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        print(f"[{SERVER_NAME}] {self.address_string()} - {format % args}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Retail MCP Server (Streamable HTTP)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=9000, help="Bind port (default: 9000)")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), MCPRequestHandler)
    print(f"Serving {SERVER_NAME} v{SERVER_VERSION}")
    print(f"  MCP endpoint: http://{args.host}:{args.port}/mcp")
    print(f"  Health check: http://{args.host}:{args.port}/health")
    print(f"  Tools ({len(TOOLS)}): {', '.join(t['name'] for t in TOOLS)}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()


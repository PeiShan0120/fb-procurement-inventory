"""
MCP (Model Context Protocol) server endpoint for AgriSync.

Exposes AgriSync data as MCP tools + resources, enabling Claude to call
LINE/Email/Alert actions and read order/lot/exception data — always
through DRAFT guardrail (human must approve before execution).

Tool categories:
  - agrisync.*   : internal data read tools
  - line.*       : LINE Bot send actions (DRAFT — human approval required)
  - email.*      : Email send actions (DRAFT — human approval required)
  - alert.*      : Internal alert dispatch
"""
from datetime import datetime
from fastapi import APIRouter, HTTPException
from models import MCPToolCallRequest
import state

router = APIRouter(prefix="/mcp", tags=["mcp"])

_TOOLS = [
    {
        "name": "agrisync.get_order",
        "description": "Retrieve an order by ID including status, product, quantity, and delivery date.",
        "inputSchema": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
    {
        "name": "agrisync.list_exceptions",
        "description": "List open exceptions optionally filtered by severity (CRITICAL/HIGH/MEDIUM).",
        "inputSchema": {
            "type": "object",
            "properties": {"severity": {"type": "string", "enum": ["CRITICAL", "HIGH", "MEDIUM"]}},
        },
    },
    {
        "name": "agrisync.get_lot",
        "description": "Get lot details including pesticide PPM, weight, QC status, and supplier.",
        "inputSchema": {
            "type": "object",
            "properties": {"lot_id": {"type": "string"}},
            "required": ["lot_id"],
        },
    },
    {
        "name": "agrisync.get_supplier_score",
        "description": "Get SQM supplier quality scorecard: QC pass rate, MRL compliance, delivery accuracy.",
        "inputSchema": {
            "type": "object",
            "properties": {"supplier_id": {"type": "string"}},
            "required": ["supplier_id"],
        },
    },
    {
        "name": "line.send_message",
        "description": "DRAFT: Send a LINE message to a customer. Human must approve before dispatch.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "customer_id": {"type": "string"},
                "message": {"type": "string"},
                "message_type": {"type": "string", "enum": ["confirmation", "rejection", "recall", "alert"]},
            },
            "required": ["customer_id", "message", "message_type"],
        },
    },
    {
        "name": "email.send",
        "description": "DRAFT: Send an email notification. Human must approve before dispatch.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "template": {"type": "string", "enum": ["order_confirmation", "qc_report", "recall_notice", "monthly_tfda"]},
            },
            "required": ["to", "subject", "body"],
        },
    },
    {
        "name": "alert.dispatch",
        "description": "Dispatch an internal alert (P0/P1/P2). Triggers ERP banner + LINE + email chain.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "exception_id": {"type": "string"},
                "severity": {"type": "string", "enum": ["P0", "P1", "P2"]},
                "channels": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["erp", "line", "email"]},
                },
            },
            "required": ["exception_id", "severity", "channels"],
        },
    },
]


@router.get("/tools/list")
def list_tools():
    """MCP protocol: list all available tools."""
    return {"tools": _TOOLS}


@router.post("/tools/call")
def call_tool(body: MCPToolCallRequest):
    """MCP protocol: execute a tool call. AI output is always DRAFT — human must confirm."""
    tool = next((t for t in _TOOLS if t["name"] == body.tool_name), None)
    if not tool:
        raise HTTPException(status_code=404, detail=f"Tool '{body.tool_name}' not found")

    result = _dispatch(body.tool_name, body.arguments)
    return {
        "tool": body.tool_name,
        "result": result,
        "ai_guardrail": "DRAFT only — human must approve before any action is executed",
        "called_at": datetime.utcnow().isoformat(),
    }


@router.get("/resources")
def list_resources():
    """MCP protocol: list readable AgriSync resources."""
    return {
        "resources": [
            {"uri": "agrisync://orders", "name": "Orders", "description": "All orders with status"},
            {"uri": "agrisync://lots", "name": "Lots", "description": "All inventory lots with QC status"},
            {"uri": "agrisync://exceptions", "name": "Exceptions", "description": "Open exception cases"},
            {"uri": "agrisync://ai/logs", "name": "AI Logs", "description": "AI decision audit trail"},
            {"uri": "agrisync://suppliers/scores", "name": "SQM Scores", "description": "Supplier quality scorecards"},
        ]
    }


def _dispatch(tool_name: str, args: dict) -> dict:
    if tool_name == "agrisync.get_order":
        order = state.orders.get(args.get("order_id"))
        if not order:
            return {"error": "Order not found"}
        return order

    if tool_name == "agrisync.list_exceptions":
        result = list(state.exceptions.values())
        severity = args.get("severity")
        if severity:
            result = [e for e in result if e.get("severity") == severity]
        return {"exceptions": result, "count": len(result)}

    if tool_name == "agrisync.get_lot":
        lot = state.lots.get(args.get("lot_id"))
        if not lot:
            return {"error": "Lot not found"}
        return lot

    if tool_name == "agrisync.get_supplier_score":
        score = state.supplier_scores.get(args.get("supplier_id"))
        if not score:
            return {"error": "Supplier score not found"}
        return score

    if tool_name == "line.send_message":
        customer = state.customers.get(args.get("customer_id"))
        return {
            "draft_status": "PENDING_APPROVAL",
            "customer": customer["name"] if customer else args.get("customer_id"),
            "channel": "LINE",
            "message_preview": args.get("message", "")[:200],
            "message_type": args.get("message_type"),
            "note": "Human must approve in ERP before message is dispatched to LINE Bot API",
        }

    if tool_name == "email.send":
        return {
            "draft_status": "PENDING_APPROVAL",
            "to": args.get("to"),
            "subject": args.get("subject"),
            "template": args.get("template", "custom"),
            "body_preview": args.get("body", "")[:300],
            "note": "Human must approve in ERP before email is sent via SMTP/SendGrid",
        }

    if tool_name == "alert.dispatch":
        exc = state.exceptions.get(args.get("exception_id"))
        return {
            "draft_status": "PENDING_APPROVAL",
            "exception_id": args.get("exception_id"),
            "severity": args.get("severity"),
            "channels": args.get("channels", []),
            "exception_summary": exc.get("message", "N/A") if exc else "Exception not found",
            "note": "Alert chain requires human confirmation in ERP Exception Center before dispatch",
        }

    return {"error": "Tool handler not implemented"}

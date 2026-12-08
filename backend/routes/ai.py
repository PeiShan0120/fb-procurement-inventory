import json
import os
import time
from datetime import datetime
from fastapi import APIRouter, HTTPException
from models import AIParseRequest, AIDraftRequest
import state
from config import AI_CONFIDENCE_THRESHOLD, CLAUDE_MODEL

_MAX_RETRIES = 3
_RETRY_BASE_SECONDS = 1.0

router = APIRouter(prefix="/ai", tags=["ai"])

_anthropic_client = None


def _get_client():
    global _anthropic_client
    if _anthropic_client is None:
        try:
            import anthropic
            _anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
        except Exception:
            _anthropic_client = None
    return _anthropic_client


@router.post("/parse-line")
def parse_line_message(body: AIParseRequest):
    customer = state.customers.get(body.customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")

    prompt = f"""You are an order intake assistant for an agricultural wholesale platform.
Parse the following LINE message from customer {body.customer_id} ({customer['name']}) and extract order fields.

Message: "{body.raw_message}"

Available products: {list(state.products.keys())} (LA1=美生菜, LD1=大白菜)

Return ONLY valid JSON (no explanation):
{{
  "product_code": "<code or null>",
  "quantity_kg": <number or null>,
  "delivery_date": "<YYYY-MM-DD or null>",
  "confidence": <0.0-1.0>,
  "parse_notes": "<brief note>"
}}

Rules:
- confidence reflects how complete and unambiguous the extracted fields are
- If any critical field is missing or ambiguous, set confidence < 0.90
- You are a DRAFT parser only — do NOT create orders or modify any data"""

    log_id = f"AI-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
    client = _get_client()

    if client and os.environ.get("ANTHROPIC_API_KEY"):
        parsed = _call_claude_with_retry(client, prompt, body.raw_message)
    else:
        parsed = _mock_parse(body.raw_message)

    confidence = parsed.get("confidence", 0.0)
    needs_human = confidence < AI_CONFIDENCE_THRESHOLD

    log_entry = {
        "id": log_id,
        "type": "parse_line",
        "customer_id": body.customer_id,
        "raw_message": body.raw_message,
        "parsed_result": parsed,
        "confidence": confidence,
        "needs_human_review": needs_human,
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(log_entry)

    return {
        "log_id": log_id,
        "parsed_order": parsed,
        "confidence": confidence,
        "confidence_threshold": AI_CONFIDENCE_THRESHOLD,
        "needs_human_review": needs_human,
        "ai_guardrail": "DRAFT only — human must confirm before order creation",
    }


@router.post("/draft-notification")
def draft_notification(body: AIDraftRequest):
    order = state.orders.get(body.order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    customer = state.customers.get(order["customer_id"])
    customer_name = customer["name"] if customer else order["customer_id"]

    templates = {
        "confirmation": f"【AgriSync 訂單確認】\n{customer_name} 您好，\n訂單 {body.order_id} 已確認。\n產品：{order['product_code']} {order['quantity_kg']}kg\n金額：NT${order['total_amount']:,.0f}\n預計交期：{order['delivery_date']}\n如有疑問請回覆此訊息。",
        "rejection": f"【AgriSync 訂單通知】\n{customer_name} 您好，\n訂單 {body.order_id} 因重複下單已被系統擋下 (EX-OD-001)。\n如需重新下單請等待 60 秒後再試。",
        "recall": f"【AgriSync 緊急通知】\n{customer_name} 您好，\n因食品安全檢驗未通過，相關批次已進入隔離程序。\n我們將於 15 分鐘內確認影響範圍並主動聯繫。\n聯絡電話：02-XXXX-XXXX",
    }

    draft_text = templates.get(body.draft_type, templates["confirmation"])
    log_id = f"AI-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"

    log_entry = {
        "id": log_id,
        "type": "draft_notification",
        "order_id": body.order_id,
        "draft_type": body.draft_type,
        "draft_text": draft_text,
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(log_entry)

    return {
        "log_id": log_id,
        "draft_type": body.draft_type,
        "draft_text": draft_text,
        "ai_guardrail": "DRAFT only — human must approve before sending",
    }


@router.get("/logs")
def get_ai_logs():
    return state.ai_logs


def _call_claude_with_retry(client, prompt: str, raw_message: str) -> dict:
    last_error = None
    for attempt in range(_MAX_RETRIES):
        try:
            response = client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=512,
                messages=[{"role": "user", "content": prompt}],
            )
            raw_json = response.content[0].text.strip()
            return json.loads(raw_json)
        except Exception as e:
            last_error = e
            if attempt < _MAX_RETRIES - 1:
                time.sleep(_RETRY_BASE_SECONDS * (2 ** attempt))
    parsed = _mock_parse(raw_message)
    parsed["_fallback_reason"] = str(last_error)
    return parsed


def _mock_parse(message: str) -> dict:
    msg = message.lower()
    product_code = None
    if "美生菜" in msg or "la1" in msg.lower():
        product_code = "LA1"
    elif "大白菜" in msg or "ld1" in msg.lower():
        product_code = "LD1"

    import re
    qty_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:公斤|kg|KG)", message)
    quantity_kg = float(qty_match.group(1)) if qty_match else None

    date_match = re.search(r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2})", message)
    delivery_date = date_match.group(1) if date_match else None

    filled = sum(1 for x in [product_code, quantity_kg, delivery_date] if x is not None)
    confidence = round(0.6 + (filled / 3) * 0.35, 2)

    return {
        "product_code": product_code,
        "quantity_kg": quantity_kg,
        "delivery_date": delivery_date,
        "confidence": confidence,
        "parse_notes": "mock parse (no API key)",
    }

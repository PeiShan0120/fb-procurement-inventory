"""
LINE Messaging API webhook handler.

Receives customer messages → AI-parses for orders → auto-creates DRAFT order if
gate == PASS → replies with order ID. Staff then confirms DRAFT → CONFIRMED in
the web UI, which locks price and triggers LINE notification back to customer.

Registered in main.py; /webhook/line is excluded from API key auth middleware.
"""
import hashlib
import json
from datetime import datetime, timedelta
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
import structlog

import state
import database as db
from config import settings, DEDUP_TTL_SECONDS
from services.line_notify import verify_signature, reply_text
from services.ai_agent import run_parse_pipeline

log = structlog.get_logger()
router = APIRouter(prefix="/webhook", tags=["line"])


@router.post("/line")
async def line_webhook(request: Request):
    body = await request.body()
    signature = request.headers.get("X-Line-Signature", "")

    # Return 200 even on bad signature — prevents LINE retry storms.
    if settings.LINE_CHANNEL_SECRET and not verify_signature(body, signature):
        log.warning("line_webhook_bad_signature")
        return JSONResponse(content={"status": "ignored"})

    try:
        payload = json.loads(body)
    except Exception:
        return JSONResponse(content={"status": "bad_json"})

    for event in payload.get("events", []):
        await _handle_event(event)

    return JSONResponse(content={"status": "ok"})


async def _handle_event(event: dict) -> None:
    if event.get("type") != "message":
        return
    if event["message"].get("type") != "text":
        return

    user_id = event["source"].get("userId", "")
    text = event["message"].get("text", "").strip()
    reply_token = event.get("replyToken", "")

    if not text:
        return

    customer = next(
        (c for c in state.customers.values() if c.get("line_user_id") == user_id),
        None,
    )

    if not customer:
        await reply_text(
            reply_token,
            "您好！\n您的 LINE 帳號尚未綁定系統客戶資料。\n請聯繫業務人員完成帳號綁定後即可直接下單。",
        )
        return

    result = await run_parse_pipeline(text, line_user_id=user_id)
    gate = result["gate"]
    confidence = result["confidence"]
    parsed = result.get("parsed") or {}

    log_entry = {
        "id": f"AI-LINE-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}",
        "type": "line_webhook_parse",
        "customer_id": customer["id"],
        "line_user_id": user_id,
        "raw_message": text,
        "parsed_result": parsed,
        "gate": gate,
        "gate_errors": result["gate_errors"],
        "confidence": confidence,
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(log_entry)
    db.persist_ai_log(log_entry)
    log.info("line_webhook_parsed", customer=customer["id"], gate=gate, confidence=confidence)

    if gate == "PASS":
        order_id, reply_msg = await _create_draft_order(customer, parsed, text, confidence)
        await reply_text(reply_token, reply_msg)
    elif gate == "DUPLICATE":
        await reply_text(
            reply_token,
            "【AgriSync 訂單通知】\n系統偵測到重複訂單，請稍候 60 秒後再重新傳送。",
        )
    else:
        await reply_text(
            reply_token,
            f"【AgriSync 收到訊息】\n"
            f"您好 {customer['name']}，\n"
            f"系統無法自動識別此訊息（信心指數：{confidence:.0%}）。\n"
            f"業務人員將盡快與您確認。",
        )


async def _create_draft_order(customer: dict, parsed: dict, raw_text: str, confidence: float):
    """
    Auto-create a DRAFT order from a successfully parsed LINE message.
    Returns (order_id_or_None, reply_message).
    DRAFT status means staff must confirm in the web UI before it becomes CONFIRMED.
    """
    product_code = parsed.get("product_code")
    quantity_kg = parsed.get("quantity_kg")
    delivery_date = parsed.get("delivery_date")
    product_name = parsed.get("product_name") or product_code

    product = state.products.get(product_code) if product_code else None
    if not (product_code and quantity_kg and delivery_date and product):
        return None, (
            f"【AgriSync 訂單收到】\n"
            f"您好 {customer['name']}，\n"
            f"訊息已收到，但系統無法取得完整訂單資訊。\n"
            f"業務人員將盡快與您確認。"
        )

    unit_price = product["current_price"]
    order_total = quantity_kg * unit_price

    # Gate: inventory check
    available_lot = next(
        (l for l in state.lots.values()
         if l["product_code"] == product_code and l["status"] == "available" and l["weight_kg"] >= quantity_kg),
        None,
    )
    if not available_lot:
        log.warning("line_order_no_inventory", product=product_code, qty=quantity_kg)
        return None, (
            f"【AgriSync 訂單通知】\n"
            f"您好 {customer['name']}，\n"
            f"抱歉，{product_name} 目前庫存不足（需求 {quantity_kg}kg）。\n"
            f"業務人員將盡快確認替代方案並聯繫您。"
        )

    # Gate: dedup (same hash logic as orders.py)
    dedup_raw = f"{customer['id']}:{product_code}:{quantity_kg}:{delivery_date}"
    dedup_hash = hashlib.sha256(dedup_raw.encode()).hexdigest()
    existing = state.dedup_cache.get(dedup_hash)
    if existing and datetime.utcnow() - existing["created_at"] < timedelta(seconds=DEDUP_TTL_SECONDS):
        return None, (
            "【AgriSync 訂單通知】\n"
            f"系統偵測到重複訂單（{existing['order_id']}），\n"
            "請稍候 60 秒後再重新傳送。"
        )

    # Gate: credit limit
    if customer["credit_used"] + order_total > customer["credit_limit"]:
        return None, (
            f"【AgriSync 訂單通知】\n"
            f"您好 {customer['name']}，\n"
            f"信用額度不足（尚餘 NT${customer['credit_limit'] - customer['credit_used']:,.0f}），\n"
            f"請聯繫業務人員調整額度。"
        )

    # Create DRAFT order
    order_id = state.next_order_id()
    now = datetime.utcnow().isoformat()
    order = {
        "id": order_id,
        "customer_id": customer["id"],
        "product_code": product_code,
        "quantity_kg": quantity_kg,
        "unit_price": unit_price,
        "total_amount": order_total,
        "delivery_date": delivery_date,
        "status": "DRAFT",
        "dedup_hash": dedup_hash,
        "line_message_raw": raw_text,
        "ai_confidence": confidence,
        "price_locked": False,
        "price_locked_at": None,
        "status_history": [{"status": "DRAFT", "timestamp": now}],
        "created_at": now,
        "updated_at": now,
    }
    state.orders[order_id] = order
    db.persist_order(order)
    state.customers[customer["id"]]["credit_used"] += order_total
    state.dedup_cache[dedup_hash] = {"order_id": order_id, "created_at": datetime.utcnow()}
    log.info("line_order_auto_created", order_id=order_id, customer=customer["id"],
             product=product_code, qty=quantity_kg)

    reply = (
        f"【AgriSync 訂單已建立 ✅】\n"
        f"訂單號：{order_id}\n"
        f"商品：{product_name} {quantity_kg}kg\n"
        f"金額：NT${order_total:,.0f}\n"
        f"交期：{delivery_date}\n"
        f"狀態：待確認（DRAFT）\n\n"
        f"業務人員確認後將正式出貨並通知您，感謝訂購！"
    )
    return order_id, reply

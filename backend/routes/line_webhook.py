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
from services.line_notify import (
    verify_signature, reply_text, reply_flex,
    build_order_confirm_flex, build_human_review_flex,
    build_duplicate_flex, build_error_flex, build_unbound_flex,
    build_incomplete_order_hint_flex, build_needs_sales_escalation_flex,
    build_unknown_product_flex,
    build_price_list_flex, build_my_orders_flex, build_delivery_flex,
    build_order_guide_flex, build_ai_guide_flex, build_contact_flex,
)
from services.ai_agent import run_parse_pipeline

log = structlog.get_logger()
router = APIRouter(prefix="/webhook", tags=["line"])

_MENU_COMMANDS = {
    "order", "price list", "my orders", "delivery", "ai assistant", "contact us",
}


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
        # Record this LINE ID so admin can bind it via the web UI
        existing = next((u for u in state.unbound_line_ids if u["line_user_id"] == user_id), None)
        if existing:
            existing["last_message"] = text
            existing["seen_at"] = datetime.utcnow().isoformat()
        else:
            state.unbound_line_ids.append({
                "line_user_id": user_id,
                "seen_at": datetime.utcnow().isoformat(),
                "last_message": text,
            })
        log.info("line_unbound_user", line_user_id=user_id)
        await reply_flex(reply_token, "帳號綁定提醒 — AgriSync", build_unbound_flex())
        return

    # Intercept confirm/cancel for active guided ordering sessions
    session = state.line_order_sessions.get(user_id)
    if session and session.get("step") == "confirm":
        cmd = text.strip().lower()
        if cmd in {"確認", "確定", "confirm", "yes", "好", "好的", "ok", "是"}:
            await _create_order_from_session(user_id, customer, session, reply_token)
            return
        elif cmd in {"取消", "cancel", "不要", "算了", "no", "否"}:
            state.line_order_sessions.pop(user_id, None)
            state.line_order_attempts.pop(user_id, None)
            from services.line_notify import reply_text as _reply_text
            await _reply_text(reply_token, "訂單已取消。如需重新下單，請輸入訂購訊息。")
            return

    # Rich menu button interception — short-circuit before AI pipeline
    if await _handle_menu_command(text, customer, reply_token):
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
        state.line_order_attempts.pop(user_id, None)
        order_id, flex = await _create_draft_order(customer, parsed, text, confidence)
        alt = f"訂單已建立 {order_id} ✅" if order_id else "AgriSync 訂單通知"
        await reply_flex(reply_token, alt, flex)
    elif gate == "DUPLICATE":
        orig_id = next(
            (e for e in result.get("gate_errors", []) if isinstance(e, str) and "ORD-" in e), ""
        )
        await reply_flex(reply_token, "⚠️ 重複訂單攔截 — AgriSync", build_duplicate_flex(orig_id))
    elif gate == "UNKNOWN_PRODUCT":
        attempted = parsed.get("product_name") or parsed.get("product_code") or "未知商品"
        await reply_flex(
            reply_token,
            "❌ 商品不在目錄中 — AgriSync",
            build_unknown_product_flex(attempted, state.products),
        )
    else:
        # Update guided session with any newly parsed fields
        session = _update_order_session(user_id, parsed, state.line_order_sessions.get(user_id))
        attempt = session.get("attempt", 1)

        if attempt >= 5:
            state.line_order_sessions.pop(user_id, None)
            state.line_order_attempts.pop(user_id, None)
            await reply_flex(
                reply_token,
                "👨‍💼 需要業務確認 — AgriSync",
                build_needs_sales_escalation_flex(customer_name=customer["name"]),
            )
        elif session.get("step") == "confirm":
            # All fields collected — ask for confirmation
            product = state.products.get(session["product_code"], {})
            unit_price = product.get("current_price", 0)
            total = session["quantity_kg"] * unit_price
            from services.line_notify import reply_text as _reply_text
            await _reply_text(
                reply_token,
                f"📋 訂單確認 — AgriSync\n\n"
                f"商品：{product.get('name', session['product_code'])}\n"
                f"數量：{session['quantity_kg']} kg\n"
                f"交貨日：{session['delivery_date']}\n"
                f"金額：NT${total:,.0f}\n\n"
                f"請回覆「確認」以建立訂單，或「取消」放棄。",
            )
        else:
            # Guide user to provide next missing field
            question = _next_session_question(session, customer["name"])
            from services.line_notify import reply_text as _reply_text
            await _reply_text(reply_token, question)


async def _handle_menu_command(text: str, customer: dict, reply_token: str) -> bool:
    """Dispatch rich menu button presses. Returns True if handled."""
    cmd = text.strip().lower()
    if cmd not in _MENU_COMMANDS:
        return False

    name = customer["name"]
    cid = customer["id"]

    if cmd == "price list":
        await reply_flex(reply_token, "💰 AgriSync 即時報價",
                         build_price_list_flex(state.products))
    elif cmd == "my orders":
        orders = sorted(
            [o for o in state.orders.values() if o["customer_id"] == cid],
            key=lambda o: o["created_at"], reverse=True,
        )
        await reply_flex(reply_token, "📦 我的訂單 — AgriSync",
                         build_my_orders_flex(orders, name))
    elif cmd == "delivery":
        orders = sorted(
            [o for o in state.orders.values() if o["customer_id"] == cid],
            key=lambda o: o["created_at"], reverse=True,
        )
        await reply_flex(reply_token, "🚚 出貨狀態 — AgriSync",
                         build_delivery_flex(orders, name))
    elif cmd == "order":
        await reply_flex(reply_token, "📝 如何下訂單 — AgriSync",
                         build_order_guide_flex())
    elif cmd == "ai assistant":
        await reply_flex(reply_token, "🤖 AI 助理 — AgriSync",
                         build_ai_guide_flex())
    elif cmd == "contact us":
        await reply_flex(reply_token, "📞 聯絡我們 — AgriSync",
                         build_contact_flex())
    return True


def _update_order_session(user_id: str, parsed: dict, existing: dict | None) -> dict:
    """Merge newly parsed fields into session, advance step, and persist."""
    if existing is None:
        existing = {
            "product_code": None,
            "quantity_kg": None,
            "delivery_date": None,
            "step": "product",
            "attempt": 0,
            "started_at": datetime.utcnow().isoformat(),
        }
    for field in ("product_code", "quantity_kg", "delivery_date"):
        val = parsed.get(field)
        if val is not None:
            existing[field] = val
    existing["attempt"] = existing.get("attempt", 0) + 1
    if not existing.get("product_code"):
        existing["step"] = "product"
    elif not existing.get("quantity_kg"):
        existing["step"] = "quantity"
    elif not existing.get("delivery_date"):
        existing["step"] = "date"
    else:
        existing["step"] = "confirm"
    state.line_order_sessions[user_id] = existing
    return existing


def _next_session_question(session: dict, customer_name: str) -> str:
    step = session.get("step", "product")

    # Build a summary of already-collected fields
    summary_lines = []
    if session.get("product_code"):
        product = state.products.get(session["product_code"], {})
        pname = product.get("name", session["product_code"])
        price = product.get("current_price", 0)
        summary_lines.append(f"✅ 商品：{pname}（NT${price}/kg）")
    if session.get("quantity_kg"):
        summary_lines.append(f"✅ 數量：{session['quantity_kg']} kg")
    if session.get("delivery_date"):
        summary_lines.append(f"✅ 交貨日：{session['delivery_date']}")
    summary = "\n".join(summary_lines)
    prefix = f"{summary}\n\n" if summary else ""

    if step == "product":
        active = [p for p in state.products.values() if p.get("status") == "active"]
        opts = "、".join(f"{p['name']}({p['code']})" for p in active)
        return f"您好 {customer_name}！請問要訂購哪項商品？\n可選：{opts}"
    elif step == "quantity":
        product = state.products.get(session.get("product_code", ""), {})
        name = product.get("name", session.get("product_code", ""))
        price = product.get("current_price", 0)
        return f"{prefix}❓ 請問需要多少公斤的{name}？\n（目前報價：NT${price}/kg）"
    elif step == "date":
        return f"{prefix}❓ 請問交貨日期是哪一天？\n（例如：2026-12-25 或 12月25日）"
    return "請確認訂單資訊。"


async def _create_order_from_session(user_id: str, customer: dict, session: dict, reply_token: str) -> None:
    state.line_order_sessions.pop(user_id, None)
    state.line_order_attempts.pop(user_id, None)
    order_id, flex = await _create_draft_order(customer, session, "[guided-order]", 0.98)
    alt = f"訂單已建立 {order_id} ✅" if order_id else "AgriSync 訂單通知"
    await reply_flex(reply_token, alt, flex)


def _analyze_missing_fields(parsed: dict) -> list:
    """Return keys that are absent or falsy in the parsed order result."""
    missing = []
    if not parsed.get("product_code") and not parsed.get("product_name"):
        missing.append("product_code")
    if not parsed.get("quantity_kg"):
        missing.append("quantity_kg")
    if not parsed.get("delivery_date"):
        missing.append("delivery_date")
    return missing


async def _create_draft_order(customer: dict, parsed: dict, raw_text: str, confidence: float):
    """
    Auto-create a DRAFT order from a successfully parsed LINE message.
    Returns (order_id_or_None, flex_content_dict).
    DRAFT status means staff must confirm in the web UI before it becomes CONFIRMED.
    """
    product_code = parsed.get("product_code")
    quantity_kg = parsed.get("quantity_kg")
    delivery_date = parsed.get("delivery_date")
    product_name = parsed.get("product_name") or product_code

    product = state.products.get(product_code) if product_code else None
    if not (product_code and quantity_kg and delivery_date and product):
        return None, build_error_flex(
            title="❌  訂單資訊不完整",
            message=f"您好 {customer['name']}，訊息已收到，但系統無法取得完整訂單資訊。",
            hint="業務人員將盡快與您確認。",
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
        return None, build_error_flex(
            title="❌  庫存不足",
            message=f"抱歉，{product_name} 目前庫存不足（需求 {quantity_kg}kg）。",
            hint="業務人員將盡快確認替代方案並聯繫您。",
        )

    # Gate: dedup (same hash logic as orders.py)
    dedup_raw = f"{customer['id']}:{product_code}:{quantity_kg}:{delivery_date}"
    dedup_hash = hashlib.sha256(dedup_raw.encode()).hexdigest()
    existing = state.dedup_cache.get(dedup_hash)
    if existing and datetime.utcnow() - existing["created_at"] < timedelta(seconds=DEDUP_TTL_SECONDS):
        return None, build_duplicate_flex(existing["order_id"])

    # Gate: credit limit
    remaining = customer["credit_limit"] - customer["credit_used"]
    if customer["credit_used"] + order_total > customer["credit_limit"]:
        return None, build_error_flex(
            title="❌  信用額度不足",
            message=f"您好 {customer['name']}，信用額度不足（尚餘 NT${remaining:,.0f}）。",
            hint="請聯繫業務人員調整額度。",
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

    return order_id, build_order_confirm_flex(
        order_id=order_id,
        product_name=str(product_name),
        product_code=product_code,
        quantity_kg=quantity_kg,
        total_amount=order_total,
        delivery_date=delivery_date,
        confidence=confidence,
    )

"""
LINE Messaging API webhook handler.

Receives customer messages → AI-parses for orders → replies with result.
Registered in main.py; /webhook/line is excluded from API key auth middleware.
"""
import json
from datetime import datetime
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import state
import database as db
from config import settings, AI_CONFIDENCE_THRESHOLD
from services.line_notify import verify_signature, reply_text

router = APIRouter(prefix="/webhook", tags=["line"])


@router.post("/line")
async def line_webhook(request: Request):
    body = await request.body()
    signature = request.headers.get("X-Line-Signature", "")

    # Return 200 even on bad signature — prevents LINE retry storms.
    if settings.LINE_CHANNEL_SECRET and not verify_signature(body, signature):
        print("[LINE] Invalid X-Line-Signature — ignoring event")
        return JSONResponse(content={"status": "ignored"})

    try:
        payload = json.loads(body)
    except Exception:
        return JSONResponse(content={"status": "bad_json"})

    for event in payload.get("events", []):
        _handle_event(event)

    return JSONResponse(content={"status": "ok"})


def _handle_event(event: dict) -> None:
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
        reply_text(
            reply_token,
            "您好！\n您的 LINE 帳號尚未綁定系統客戶資料。\n請聯繫業務人員完成帳號綁定後即可直接下單。",
        )
        return

    from routes.ai import parse_message_core
    parsed = parse_message_core(customer["id"], text)
    confidence = parsed.get("confidence", 0.0)

    log_entry = {
        "id": f"AI-LINE-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}",
        "type": "line_webhook_parse",
        "customer_id": customer["id"],
        "line_user_id": user_id,
        "raw_message": text,
        "parsed_result": parsed,
        "confidence": confidence,
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(log_entry)
    db.persist_ai_log(log_entry)

    if confidence >= AI_CONFIDENCE_THRESHOLD:
        reply_text(
            reply_token,
            f"【AgriSync 訂單解析成功】\n"
            f"商品：{parsed.get('product_code', '')}\n"
            f"數量：{parsed.get('quantity_kg', '')}kg\n"
            f"交期：{parsed.get('delivery_date', '')}\n"
            f"信心指數：{confidence:.0%}\n\n"
            f"業務人員將確認後正式建立訂單，確認後再通知您。",
        )
    else:
        reply_text(
            reply_token,
            f"【AgriSync 收到訊息】\n"
            f"您好 {customer['name']}，\n"
            f"系統無法自動識別此訂單（信心指數：{confidence:.0%}）。\n"
            f"業務人員將盡快與您確認。\n"
            f"備注：{parsed.get('parse_notes', '')}",
        )

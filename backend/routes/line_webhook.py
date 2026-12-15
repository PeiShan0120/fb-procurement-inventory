"""
LINE Messaging API webhook handler.

Receives customer messages → AI-parses for orders → replies with result.
Registered in main.py; /webhook/line is excluded from API key auth middleware.
"""
import json
from datetime import datetime
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
import structlog

import state
import database as db
from config import settings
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
        await reply_text(
            reply_token,
            f"【AgriSync 訂單解析成功】\n"
            f"商品：{parsed.get('product_code', '')} {parsed.get('product_name', '')}\n"
            f"數量：{parsed.get('quantity_kg', '')}kg\n"
            f"交期：{parsed.get('delivery_date', '')}\n"
            f"信心指數：{confidence:.0%}\n\n"
            f"業務人員將確認後正式建立訂單，確認後再通知您。",
        )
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

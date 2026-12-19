from datetime import datetime
from fastapi import APIRouter, HTTPException
import structlog

import anthropic as _anthropic
from openai import AsyncOpenAI
from models import AIParseRequest, AIDraftRequest, AIQueryRequest, AISendNotificationRequest
import state
import database as db
from config import AI_CONFIDENCE_THRESHOLD, CLAUDE_MODEL, settings
from services.ai_agent import run_parse_pipeline
from services.line_notify import push_text

log = structlog.get_logger()
router = APIRouter(prefix="/api/v1/ai", tags=["ai"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


@router.post("/parse-line")
async def parse_line_message(body: AIParseRequest):
    customer = state.customers.get(body.customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")

    result = await run_parse_pipeline(body.raw_message)

    gate = result["gate"]
    confidence = result["confidence"]
    log_id = f"AI-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
    log_entry = {
        "id": log_id,
        "type": "parse_line",
        "customer_id": body.customer_id,
        "raw_message": body.raw_message,
        "parsed_result": result.get("parsed"),
        "gate": gate,
        "gate_errors": result["gate_errors"],
        "confidence": confidence,
        "needs_human_review": gate != "PASS",
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(log_entry)
    db.persist_ai_log(log_entry)
    log.info("parse_line", customer=body.customer_id, gate=gate, confidence=confidence)

    raw = result.get("parsed") or {}
    parsed_order = {
        "product_code": raw.get("product_code"),
        "product_name": raw.get("product_name"),
        "quantity_kg": raw.get("quantity_kg"),
        "delivery_date": raw.get("delivery_date"),
        "confidence": raw.get("confidence", confidence),
        "parse_notes": raw.get("notes") or raw.get("parse_notes"),
    }
    return _envelope({
        "log_id": log_id,
        "parsed_order": parsed_order,
        "draft_order": result.get("draft_order"),
        "gate": gate,
        "gate_errors": result["gate_errors"],
        "confidence": confidence,
        "confidence_threshold": AI_CONFIDENCE_THRESHOLD,
        "needs_human_review": gate != "PASS",
        "from_cache": False,
        "ai_guardrail": "DRAFT only — human must confirm before order creation",
    })


@router.post("/draft-notification")
def draft_notification(body: AIDraftRequest):
    order = state.orders.get(body.order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    customer = state.customers.get(order["customer_id"])
    customer_name = customer["name"] if customer else order["customer_id"]

    supplier_name = next(
        (s["name"] for s in state.supplier_scores.values()
         if order.get("supplier_id") and s.get("supplier_id") == order.get("supplier_id")),
        "供應商",
    )
    templates = {
        "confirmation": (
            f"【AgriSync 訂單確認】\n{customer_name} 您好，\n"
            f"訂單 {body.order_id} 已確認。\n"
            f"產品：{order['product_code']} {order['quantity_kg']}kg\n"
            f"金額：NT${order['total_amount']:,.0f}\n"
            f"預計交期：{order['delivery_date']}\n"
            f"如有疑問請回覆此訊息。"
        ),
        "rejection": (
            f"【AgriSync 訂單通知】\n{customer_name} 您好，\n"
            f"訂單 {body.order_id} 因重複下單已被系統擋下 (EX-OD-001)。\n"
            f"如需重新下單請等待 60 秒後再試。"
        ),
        # Customer-facing: soft delivery-delay notice, no food-safety details
        "recall": (
            f"【AgriSync 出貨通知】\n{customer_name} 您好，\n"
            f"因部分進貨調整，訂單 {body.order_id} 的出貨時間可能稍有延後。\n"
            f"業務人員將於 24 小時內主動聯繫您確認最新交期。\n"
            f"造成不便敬請見諒，如有急需歡迎來電：02-2345-6789"
        ),
        # Supplier-facing: P0 food-safety alert with full details
        "recall_supplier": (
            f"【AgriSync 緊急通知 — P0 食安警報】\n{supplier_name} 您好，\n"
            f"訂單 {body.order_id} 相關批次農藥殘留檢測超標，已進入隔離程序。\n"
            f"請立即停止同批次出貨，並於 15 分鐘內聯絡 AgriSync 品管部門說明來源與處置方案。\n"
            f"聯絡電話：02-2345-6789"
        ),
    }

    draft_text = templates.get(body.draft_type, templates["confirmation"])
    log_id = f"AI-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
    draft_log = {
        "id": log_id, "type": "draft_notification",
        "order_id": body.order_id, "draft_type": body.draft_type,
        "draft_text": draft_text, "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(draft_log)
    db.persist_ai_log(draft_log)

    return _envelope({"log_id": log_id, "draft_type": body.draft_type, "draft_text": draft_text,
                      "ai_guardrail": "DRAFT only — human must approve before sending"})


@router.post("/send-notification")
async def send_notification(body: AISendNotificationRequest):
    log_entry = next((l for l in state.ai_logs if l["id"] == body.log_id), None)
    if not log_entry:
        raise HTTPException(status_code=404, detail="AI log entry not found")
    if log_entry.get("type") != "draft_notification":
        raise HTTPException(status_code=400, detail="Log entry is not a draft_notification")

    draft_text = log_entry.get("draft_text", "")
    if not draft_text:
        raise HTTPException(status_code=400, detail="No draft text found in log entry")

    order_id = log_entry.get("order_id")
    order = state.orders.get(order_id) if order_id else None
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    customer = state.customers.get(order["customer_id"])
    line_user_id = customer.get("line_user_id") if customer else None
    if not line_user_id:
        raise HTTPException(
            status_code=400,
            detail=f"客戶 {order['customer_id']} 尚未綁定 LINE 帳號，請先在客戶頁面完成綁定。"
        )

    success = await push_text(line_user_id, draft_text)
    if not success:
        raise HTTPException(status_code=502, detail="LINE 訊息發送失敗，請確認 LINE Channel Access Token 設定。")

    send_log = {
        "id": f"AI-SEND-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}",
        "type": "send_notification",
        "order_id": order_id,
        "log_id": body.log_id,
        "line_user_id": line_user_id,
        "draft_text": draft_text,
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(send_log)
    db.persist_ai_log(send_log)
    log.info("send_notification_ok", order_id=order_id, customer=order["customer_id"])

    return _envelope({"sent": True, "log_id": send_log["id"], "customer_id": order["customer_id"]})


@router.post("/query")
async def rag_query(body: AIQueryRequest):
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question is required")

    keywords = set(question.lower().split()) - {
        "的", "有", "請", "幫我", "我", "要", "是", "嗎", "什麼",
        "how", "many", "what", "is", "are", "the", "a", "an",
    }

    def _score(text: str) -> int:
        return sum(1 for k in keywords if k in text.lower())

    top_orders = sorted(state.orders.values(), key=lambda o: -_score(
        f"{o.get('id')} {o.get('customer_id')} {o.get('product_code')} {o.get('status')} {o.get('delivery_date')}"
    ))[:body.top_k]
    top_lots = sorted(state.lots.values(), key=lambda l: -_score(
        f"{l.get('id')} {l.get('product_code')} {l.get('status')} {l.get('pesticide_ppm')}"
    ))[:body.top_k]
    top_excs = sorted(state.exceptions.values(), key=lambda e: -_score(
        f"{e.get('id')} {e.get('code')} {e.get('severity')} {e.get('status')} {e.get('description')}"
    ))[:body.top_k]

    ctx_parts = []
    if top_orders:
        ctx_parts.append("【訂單資料】\n" + "\n".join(
            f"- {o['id']}: {o.get('customer_id')} / {o.get('product_code')} {o.get('quantity_kg')}kg "
            f"/ 狀態:{o.get('status')} / 交期:{o.get('delivery_date')} / 金額:NT${o.get('total_amount', 0):,.0f}"
            for o in top_orders))
    if top_lots:
        ctx_parts.append("【批次庫存】\n" + "\n".join(
            f"- {l['id']}: {l.get('product_code')} {l.get('weight_kg')}kg / 狀態:{l.get('status')} "
            f"/ 農藥:{l.get('pesticide_ppm', '未檢')}ppm"
            for l in top_lots))
    if top_excs:
        ctx_parts.append("【異常記錄】\n" + "\n".join(
            f"- {e['id']}: [{e.get('severity')}] {e.get('description')} / 狀態:{e.get('status')}"
            for e in top_excs))

    summary = (f"系統概況：訂單 {len(state.orders)} 筆，批次 {len(state.lots)} 筆，"
               f"開放異常 {sum(1 for e in state.exceptions.values() if e.get('status') == 'OPEN')} 件")
    context_text = summary + ("\n\n" + "\n\n".join(ctx_parts) if ctx_parts else "")
    rag_prompt = (f"你是 AgriSync 農產批發管理系統的 AI 知識助理。根據以下系統資料回答使用者問題，"
                  f"回答請簡潔、直接、使用繁體中文。如果資料不足以回答，請直接說明。\n\n"
                  f"{context_text}\n\n使用者問題：{question}")

    log_id = f"AI-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
    if settings.GROQ_API_KEY:
        try:
            groq = AsyncOpenAI(
                base_url="https://api.groq.com/openai/v1",
                api_key=settings.GROQ_API_KEY,
            )
            resp = await groq.chat.completions.create(
                model=settings.GROQ_MODEL, max_tokens=1024,
                messages=[{"role": "user", "content": rag_prompt}],
            )
            answer = resp.choices[0].message.content.strip()
        except Exception as e:
            log.error("rag_groq_error", error=str(e))
            answer = f"AI 暫時無法回應：{str(e)[:100]}"
    elif settings.ANTHROPIC_API_KEY:
        try:
            client = _anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
            response = await client.messages.create(
                model=CLAUDE_MODEL, max_tokens=1024,
                messages=[{"role": "user", "content": rag_prompt}],
            )
            answer = response.content[0].text.strip()
        except Exception as e:
            log.error("rag_anthropic_error", error=str(e))
            answer = f"AI 暫時無法回應：{str(e)[:100]}"
    else:
        answer = f"（模擬回答）{context_text[:200]}…"

    rag_log = {
        "id": log_id, "type": "rag_query", "question": question, "answer": answer,
        "sources": {"orders_count": len(top_orders), "lots_count": len(top_lots), "exceptions_count": len(top_excs)},
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(rag_log)
    db.persist_ai_log(rag_log)
    log.info("rag_query", question=question[:60])

    return _envelope({
        "log_id": log_id, "question": question, "answer": answer,
        "sources": {"orders": [o["id"] for o in top_orders], "lots": [l["id"] for l in top_lots],
                    "exceptions": [e["id"] for e in top_excs]},
        "context_used": context_text,
    })


@router.get("/logs")
def get_ai_logs():
    return _envelope(list(state.ai_logs), {"total": len(state.ai_logs)})

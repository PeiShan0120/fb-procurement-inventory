import hashlib
import json
import re
import time
from datetime import datetime
from fastapi import APIRouter, HTTPException
from models import AIParseRequest, AIDraftRequest, AIQueryRequest
import state
import database as db
from config import AI_CONFIDENCE_THRESHOLD, CLAUDE_MODEL, settings

router = APIRouter(prefix="/ai", tags=["ai"])

_MAX_RETRIES = 3
_RETRY_BASE_SECONDS = 1.0

_anthropic_client = None

# Parse response cache: SHA256(customer_id:message) → {value, ts}
_parse_cache: dict = {}
_PARSE_CACHE_TTL = 300  # 5 minutes — avoids burning API credits on retries


def _get_client():
    global _anthropic_client
    if _anthropic_client is None:
        try:
            import anthropic
            _anthropic_client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
        except Exception:
            _anthropic_client = None
    return _anthropic_client


def _cache_key(customer_id: str, message: str) -> str:
    return hashlib.sha256(f"{customer_id}:{message}".encode()).hexdigest()


def _cache_get(key: str) -> dict | None:
    entry = _parse_cache.get(key)
    if entry and time.time() - entry["ts"] < _PARSE_CACHE_TTL:
        return entry["value"]
    return None


def _cache_set(key: str, value: dict) -> None:
    _parse_cache[key] = {"value": value, "ts": time.time()}


def _build_prompt(customer_id: str, customer_name: str, message: str) -> str:
    products = list(state.products.keys())
    return f"""【角色】農產品批發採購系統訂單解析助手。

【絕對規則】
1. 輸出純 JSON，禁止任何開場白、結語、說明文字、表情符號
2. confidence 反映欄位完整度（0.0–1.0）；任一必填欄位缺失或模糊則 confidence < 0.90
3. 你是 DRAFT 解析器——禁止建立訂單、修改庫存或任何資料操作

【輸入】
客戶：{customer_id}（{customer_name}）
訊息："{message}"
可用商品：{products}（LA1=美生菜, LD1=大白菜）

【輸出格式】僅輸出以下 JSON，不得有其他文字：
{{
  "product_code": "<代碼或 null>",
  "quantity_kg": <數字或 null>,
  "delivery_date": "<YYYY-MM-DD 或 null>",
  "confidence": <0.0-1.0>,
  "parse_notes": "<單行說明>"
}}"""


def parse_message_core(customer_id: str, raw_message: str) -> dict:
    """Shared parsing logic used by both /ai/parse-line and LINE webhook."""
    customer = state.customers.get(customer_id)
    customer_name = customer["name"] if customer else customer_id
    key = _cache_key(customer_id, raw_message)
    parsed = _cache_get(key)
    if not parsed:
        client = _get_client()
        if client and settings.ANTHROPIC_API_KEY:
            prompt = _build_prompt(customer_id, customer_name, raw_message)
            parsed = _call_claude_with_retry(client, prompt, raw_message)
        else:
            parsed = _mock_parse(raw_message)
        _cache_set(key, parsed)
    return parsed


@router.post("/parse-line")
def parse_line_message(body: AIParseRequest):
    customer = state.customers.get(body.customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")

    log_id = f"AI-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
    cache_hit_before = _cache_get(_cache_key(body.customer_id, body.raw_message)) is not None
    parsed = parse_message_core(body.customer_id, body.raw_message)
    from_cache = cache_hit_before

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
        "from_cache": from_cache,
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(log_entry)
    db.persist_ai_log(log_entry)

    return {
        "log_id": log_id,
        "parsed_order": parsed,
        "confidence": confidence,
        "confidence_threshold": AI_CONFIDENCE_THRESHOLD,
        "needs_human_review": needs_human,
        "from_cache": from_cache,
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
        "recall": (
            f"【AgriSync 緊急通知】\n{customer_name} 您好，\n"
            f"因食品安全檢驗未通過，相關批次已進入隔離程序。\n"
            f"我們將於 15 分鐘內確認影響範圍並主動聯繫。\n"
            f"聯絡電話：02-XXXX-XXXX"
        ),
    }

    draft_text = templates.get(body.draft_type, templates["confirmation"])
    log_id = f"AI-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"

    draft_log = {
        "id": log_id,
        "type": "draft_notification",
        "order_id": body.order_id,
        "draft_type": body.draft_type,
        "draft_text": draft_text,
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(draft_log)
    db.persist_ai_log(draft_log)

    return {
        "log_id": log_id,
        "draft_type": body.draft_type,
        "draft_text": draft_text,
        "ai_guardrail": "DRAFT only — human must approve before sending",
    }


@router.post("/query")
def rag_query(body: AIQueryRequest):
    """RAG: Retrieve relevant business data, then answer with Claude."""
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question is required")

    # --- Retrieve relevant data (keyword-based retrieval over in-memory state) ---
    keywords = set(question.lower().split())
    stop_words = {"的", "有", "請", "幫我", "我", "要", "是", "嗎", "嗎?", "什麼", "how", "many", "what", "is", "are", "the", "a", "an"}
    keywords -= stop_words

    def _score(text: str) -> int:
        t = text.lower()
        return sum(1 for k in keywords if k in t)

    # Score orders
    scored_orders = []
    for o in list(state.orders.values()):
        txt = f"{o.get('id','')} {o.get('customer_id','')} {o.get('product_code','')} {o.get('status','')} {o.get('delivery_date','')}"
        s = _score(txt)
        if s > 0 or len(state.orders) <= 3:
            scored_orders.append((s, o))
    scored_orders.sort(key=lambda x: -x[0])
    top_orders = [o for _, o in scored_orders[:body.top_k]]

    # Score lots
    scored_lots = []
    for l in list(state.lots.values()):
        txt = f"{l.get('id','')} {l.get('product_code','')} {l.get('status','')} ppm:{l.get('pesticide_ppm','')}"
        s = _score(txt)
        if s > 0 or len(state.lots) <= 3:
            scored_lots.append((s, l))
    scored_lots.sort(key=lambda x: -x[0])
    top_lots = [l for _, l in scored_lots[:body.top_k]]

    # Score exceptions
    scored_excs = []
    for e in list(state.exceptions.values()):
        txt = f"{e.get('id','')} {e.get('code','')} {e.get('severity','')} {e.get('status','')} {e.get('description','')}"
        s = _score(txt)
        if s > 0 or len(state.exceptions) <= 3:
            scored_excs.append((s, e))
    scored_excs.sort(key=lambda x: -x[0])
    top_excs = [e for _, e in scored_excs[:body.top_k]]

    # --- Build context string ---
    ctx_parts = []
    if top_orders:
        ctx_parts.append("【訂單資料】\n" + "\n".join(
            f"- {o['id']}: {o.get('customer_id')} / {o.get('product_code')} {o.get('quantity_kg')}kg "
            f"/ 狀態:{o.get('status')} / 交期:{o.get('delivery_date')} / 金額:NT${o.get('total_amount',0):,.0f}"
            for o in top_orders
        ))
    if top_lots:
        ctx_parts.append("【批次庫存】\n" + "\n".join(
            f"- {l['id']}: {l.get('product_code')} {l.get('weight_kg')}kg / 狀態:{l.get('status')} "
            f"/ 農藥:{l.get('pesticide_ppm','未檢')}ppm"
            for l in top_lots
        ))
    if top_excs:
        ctx_parts.append("【異常記錄】\n" + "\n".join(
            f"- {e['id']}: [{e.get('severity')}] {e.get('description')} / 狀態:{e.get('status')}"
            for e in top_excs
        ))

    summary_stats = (
        f"系統概況：訂單 {len(state.orders)} 筆，"
        f"批次 {len(state.lots)} 筆，"
        f"開放異常 {sum(1 for e in state.exceptions.values() if e.get('status')=='OPEN')} 件"
    )

    context_text = summary_stats + "\n\n" + "\n\n".join(ctx_parts) if ctx_parts else summary_stats

    rag_prompt = f"""你是 AgriSync 農產批發管理系統的 AI 知識助理。
根據以下系統資料回答使用者問題，回答請簡潔、直接、使用繁體中文。
如果資料不足以回答，請直接說明。

{context_text}

使用者問題：{question}"""

    # --- Call Claude or mock ---
    log_id = f"AI-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
    client = _get_client()
    if client and settings.ANTHROPIC_API_KEY:
        try:
            response = client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=1024,
                messages=[{"role": "user", "content": rag_prompt}],
            )
            answer = response.content[0].text.strip()
        except Exception as e:
            answer = f"AI 暫時無法回應：{str(e)[:100]}"
    else:
        answer = f"（模擬回答）根據系統資料：{context_text[:200]}… 如需完整分析，請設定 ANTHROPIC_API_KEY。"

    rag_log = {
        "id": log_id,
        "type": "rag_query",
        "question": question,
        "answer": answer,
        "sources": {
            "orders_count": len(top_orders),
            "lots_count": len(top_lots),
            "exceptions_count": len(top_excs),
        },
        "created_at": datetime.utcnow().isoformat(),
    }
    state.ai_logs.append(rag_log)
    db.persist_ai_log(rag_log)

    return {
        "log_id": log_id,
        "question": question,
        "answer": answer,
        "sources": {
            "orders": [o["id"] for o in top_orders],
            "lots": [l["id"] for l in top_lots],
            "exceptions": [e["id"] for e in top_excs],
        },
        "context_used": context_text,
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
    result = _mock_parse(raw_message)
    result["_fallback_reason"] = str(last_error)
    return result


def _mock_parse(message: str) -> dict:
    msg = message.lower()
    product_code = None
    if "美生菜" in msg or "la1" in msg:
        product_code = "LA1"
    elif "大白菜" in msg or "ld1" in msg:
        product_code = "LD1"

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

"""
N1–N6 order-parse pipeline (LangGraph-compatible sequential implementation).

N1 InputValidate → N2 ClauseParse → N3 ConfidenceGate
  → N4 DedupCheck → N5 GateValidate → N6 HumanReview (DRAFT)

Called from routes/ai.py and routes/line_webhook.py.
Uses state.dedup_cache (in-memory dict) instead of Redis.
"""
import hashlib
import json
import time
from datetime import datetime, timedelta
from typing import Optional
from typing import TypedDict

import anthropic
from openai import AsyncOpenAI
import structlog

import state as app_state
from config import settings, DEDUP_TTL_SECONDS, AI_CONFIDENCE_THRESHOLD

log = structlog.get_logger()

def _build_system_prompt() -> str:
    now = datetime.utcnow()
    today = now.strftime("%Y-%m-%d")
    tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    day_after = (now + timedelta(days=2)).strftime("%Y-%m-%d")
    days_to_monday = (7 - now.weekday()) % 7 or 7
    next_monday = (now + timedelta(days=days_to_monday)).strftime("%Y-%m-%d")

    catalog_lines = [
        f"  {code}={prod['name']} (NT${prod['current_price']}/{prod.get('unit','kg')})"
        for code, prod in app_state.products.items()
        if prod.get("status") == "active"
    ]
    catalog = "\n".join(catalog_lines) or "  (no active products)"

    return f"""You are an order parser for an agricultural wholesale system (AgriSync).
Extract order details from the user's message and return ONLY valid JSON.

Today's date is {today} (UTC+8 Taiwan time). Use this to resolve relative dates:
- "明天" = {tomorrow}
- "後天" = {day_after}
- "下週" / "下禮拜" = {next_monday}

JSON schema:
{{
  "product_code": string or null,
  "product_name": string or null,
  "quantity_kg": number or null,
  "delivery_date": "YYYY-MM-DD" or null,
  "confidence": float between 0 and 1,
  "notes": string or null
}}

Available products (ONLY use these codes — if the product is not in this list, set product_code to null):
{catalog}

Rules:
- confidence reflects how complete and unambiguous the order is (0.0–1.0)
- If quantity is missing or unclear, set confidence below 0.5
- If only the product is mentioned with no quantity/date, set confidence to 0.3
- Always resolve relative date expressions to YYYY-MM-DD using today's date above
- If the customer mentions a product NOT in the catalog, still capture the product_name but set product_code to null
- Output ONLY the JSON object, no other text"""


class PipelineState(TypedDict):
    raw_text: str
    line_user_id: Optional[str]
    parsed: Optional[dict]
    confidence: float
    dedup_key: Optional[str]
    gate: str          # PENDING | PASS | FAIL | LOW_CONFIDENCE | DUPLICATE | INVALID
    gate_errors: list


def _sha(text: str) -> str:
    return hashlib.sha256(text.strip().lower().encode()).hexdigest()[:16]


# ── N1: InputValidate ──────────────────────────────────────────────────────────

async def n1_input_validate(state: PipelineState) -> PipelineState:
    text = state["raw_text"].strip()
    if len(text) < 2 or len(text) > 500:
        return {**state, "gate": "INVALID", "gate_errors": ["Input length out of range (2–500 chars)"]}
    base_keywords = ["訂", "要", "kg", "公斤", "order", "買", "purchase"]
    product_keywords = [
        kw for prod in app_state.products.values()
        for kw in (prod.get("code", "").lower(), prod.get("name", "").lower())
        if kw
    ]
    keywords = base_keywords + product_keywords
    if not any(k.lower() in text.lower() for k in keywords):
        return {**state, "gate": "INVALID", "gate_errors": ["Text does not appear to be an order message"]}
    return {**state, "gate": "PENDING", "gate_errors": []}


# ── N2: ClauseParse ────────────────────────────────────────────────────────────

async def n2_clause_parse(state: PipelineState) -> PipelineState:
    if state["gate"] != "PENDING":
        return state

    if not settings.GROQ_API_KEY and not settings.ANTHROPIC_API_KEY:
        return {**state, "parsed": None, "confidence": 0.0,
                "gate": "LOW_CONFIDENCE", "gate_errors": ["No AI API key configured (GROQ_API_KEY or ANTHROPIC_API_KEY)"]}

    try:
        if settings.GROQ_API_KEY:
            client = AsyncOpenAI(
                base_url="https://api.groq.com/openai/v1",
                api_key=settings.GROQ_API_KEY,
            )
            resp = await client.chat.completions.create(
                model=settings.GROQ_MODEL,
                max_tokens=256,
                temperature=0,
                messages=[
                    {"role": "system", "content": _build_system_prompt()},
                    {"role": "user", "content": state["raw_text"]},
                ],
            )
            raw_text = resp.choices[0].message.content.strip()
        else:
            ac = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
            msg = await ac.messages.create(
                model=settings.CLAUDE_MODEL,
                max_tokens=256,
                system=_build_system_prompt(),
                messages=[{"role": "user", "content": state["raw_text"]}],
            )
            raw_text = msg.content[0].text.strip()

        parsed = json.loads(raw_text)
        return {**state, "parsed": parsed, "confidence": float(parsed.get("confidence", 0.0))}
    except (json.JSONDecodeError, KeyError, IndexError) as e:
        log.warning("n2_parse_failed", error=str(e))
        return {**state, "parsed": None, "confidence": 0.0,
                "gate": "LOW_CONFIDENCE", "gate_errors": [f"AI response unparseable: {e}"]}
    except Exception as e:
        log.error("n2_ai_error", error=str(e))
        return {**state, "parsed": None, "confidence": 0.0,
                "gate": "LOW_CONFIDENCE", "gate_errors": [f"AI API error: {str(e)[:80]}"]}


# ── N3: ConfidenceGate ─────────────────────────────────────────────────────────

async def n3_confidence_gate(state: PipelineState) -> PipelineState:
    if state["gate"] != "PENDING":
        return state
    if state["confidence"] < AI_CONFIDENCE_THRESHOLD:
        return {**state, "gate": "LOW_CONFIDENCE",
                "gate_errors": [f"Confidence {state['confidence']:.2f} < {AI_CONFIDENCE_THRESHOLD} threshold"]}
    return state


# ── N4: DedupCheck (in-memory, replaces Redis) ─────────────────────────────────

async def n4_dedup_check(state: PipelineState) -> PipelineState:
    if state["gate"] != "PENDING":
        return state
    key = _sha(state["raw_text"])
    existing = app_state.dedup_cache.get(key)
    if existing and time.time() - existing.get("ts", 0) < DEDUP_TTL_SECONDS:
        return {**state, "gate": "DUPLICATE", "dedup_key": key,
                "gate_errors": [f"Duplicate order detected within {DEDUP_TTL_SECONDS}s window"]}
    app_state.dedup_cache[key] = {"ts": time.time()}
    return {**state, "dedup_key": key}


# ── N5: GateValidate ──────────────────────────────────────────────────────────

async def n5_gate_validate(state: PipelineState) -> PipelineState:
    if state["gate"] != "PENDING":
        return state
    p = state.get("parsed") or {}

    # Resolve product_code from name if the AI only returned a name
    pc = p.get("product_code")
    pname = p.get("product_name") or ""
    if not pc and pname:
        pc = next(
            (code for code, prod in app_state.products.items() if prod.get("name") == pname),
            None,
        )
        if pc:
            p = {**p, "product_code": pc}
            state = {**state, "parsed": p}

    # Unknown product check — takes priority so customer gets the right message
    if pc and pc not in app_state.products:
        return {**state, "gate": "UNKNOWN_PRODUCT", "gate_errors": [f"商品代碼「{pc}」不在目錄中"]}
    if pname and not pc:
        return {**state, "gate": "UNKNOWN_PRODUCT", "gate_errors": [f"商品「{pname}」不在目錄中"]}

    errors = []
    qty = p.get("quantity_kg") or 0
    if qty <= 0:
        errors.append("quantity_kg must be > 0")
    if qty > 10_000:
        errors.append(f"quantity_kg {qty} exceeds max 10,000 kg")
    if 0 < qty < 0.5:
        errors.append(f"quantity_kg {qty} below minimum 0.5 kg")
    if not p.get("product_name") and not p.get("product_code"):
        errors.append("product_name or product_code is required")
    if errors:
        return {**state, "gate": "FAIL", "gate_errors": errors}
    return state


# ── N6: HumanReview (DRAFT) ────────────────────────────────────────────────────

async def n6_human_review(state: PipelineState) -> PipelineState:
    if state["gate"] != "PENDING":
        return state
    p = state.get("parsed") or {}
    draft = {
        "product_code": p.get("product_code"),
        "product_name": p.get("product_name"),
        "quantity_kg": p.get("quantity_kg"),
        "delivery_date": p.get("delivery_date"),
        "notes": p.get("notes"),
        "line_user_id": state.get("line_user_id"),
        "ai_draft": True,
        "requires_human_approval": True,
    }
    return {**state, "gate": "PASS", "draft_order": draft}


# ── Sequential pipeline runner (replaces LangGraph StateGraph) ─────────────────
# Identical behavior: each node runs in order; if gate leaves PENDING, pipeline
# short-circuits early — the same conditional-edge logic LangGraph would apply.

_NODES = [
    n1_input_validate,
    n2_clause_parse,
    n3_confidence_gate,
    n4_dedup_check,
    n5_gate_validate,
    n6_human_review,
]


async def run_parse_pipeline(raw_text: str, line_user_id: Optional[str] = None) -> dict:
    """Run the full N1–N6 parse pipeline and return a result dict."""
    state: PipelineState = {
        "raw_text": raw_text,
        "line_user_id": line_user_id,
        "parsed": None,
        "confidence": 0.0,
        "dedup_key": None,
        "gate": "PENDING",
        "gate_errors": [],
    }
    for node in _NODES:
        state = await node(state)
        if state["gate"] != "PENDING":
            break
    log.info("pipeline_complete", gate=state["gate"], confidence=state["confidence"])
    return {
        "gate": state["gate"],
        "confidence": state["confidence"],
        "gate_errors": state["gate_errors"],
        "draft_order": state.get("draft_order"),
        "parsed": state.get("parsed"),
    }

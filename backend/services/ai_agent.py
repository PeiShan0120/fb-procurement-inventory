"""
LangGraph N1–N6 order-parse pipeline.

N1 InputValidate → N2 ClauseParse → N3 ConfidenceGate
  → N4 DedupCheck → N5 GateValidate → N6 HumanReview (DRAFT)

Called from routes/ai.py and routes/line_webhook.py.
Uses state.dedup_cache (in-memory dict) instead of Redis.
"""
import hashlib
import json
import time
from typing import Optional

import anthropic
import structlog
from langgraph.graph import StateGraph, END
from typing_extensions import TypedDict

import state as app_state
from config import settings, DEDUP_TTL_SECONDS, AI_CONFIDENCE_THRESHOLD

log = structlog.get_logger()

_SYSTEM_PROMPT = """You are an order parser for an agricultural wholesale system (AgriSync).
Extract order details from the user's message and return ONLY valid JSON.

JSON schema:
{
  "product_code": string or null,
  "product_name": string,
  "quantity_kg": number,
  "delivery_date": "YYYY-MM-DD" or null,
  "confidence": float between 0 and 1,
  "notes": string or null
}

Known product codes: LA1=美生菜, LD1=大白菜, LB1=青花菜.

Rules:
- confidence reflects how complete and unambiguous the order is (0.0–1.0)
- If quantity is missing or unclear, set confidence below 0.5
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
    if len(text) < 4 or len(text) > 500:
        return {**state, "gate": "INVALID", "gate_errors": ["Input length out of range (4–500 chars)"]}
    keywords = ["訂", "要", "kg", "公斤", "order", "買", "purchase", "美生菜", "大白菜", "青花菜"]
    if not any(k.lower() in text.lower() for k in keywords):
        return {**state, "gate": "INVALID", "gate_errors": ["Text does not appear to be an order message"]}
    return {**state, "gate": "PENDING", "gate_errors": []}


# ── N2: ClauseParse ────────────────────────────────────────────────────────────

async def n2_clause_parse(state: PipelineState) -> PipelineState:
    if state["gate"] != "PENDING":
        return state
    if not settings.ANTHROPIC_API_KEY:
        return {**state, "parsed": None, "confidence": 0.0,
                "gate": "LOW_CONFIDENCE", "gate_errors": ["ANTHROPIC_API_KEY not configured"]}
    try:
        client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        msg = await client.messages.create(
            model=settings.CLAUDE_MODEL,
            max_tokens=256,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": state["raw_text"]}],
        )
        parsed = json.loads(msg.content[0].text.strip())
        return {**state, "parsed": parsed, "confidence": float(parsed.get("confidence", 0.0))}
    except (json.JSONDecodeError, KeyError, IndexError) as e:
        log.warning("n2_parse_failed", error=str(e))
        return {**state, "parsed": None, "confidence": 0.0,
                "gate": "LOW_CONFIDENCE", "gate_errors": [f"Claude response unparseable: {e}"]}
    except Exception as e:
        log.error("n2_claude_error", error=str(e))
        return {**state, "parsed": None, "confidence": 0.0,
                "gate": "LOW_CONFIDENCE", "gate_errors": [f"Claude API error: {str(e)[:80]}"]}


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


# ── Graph ──────────────────────────────────────────────────────────────────────

def _should_continue(state: PipelineState) -> str:
    return "end" if state["gate"] != "PENDING" else "continue"


_graph = StateGraph(PipelineState)
_graph.add_node("n1", n1_input_validate)
_graph.add_node("n2", n2_clause_parse)
_graph.add_node("n3", n3_confidence_gate)
_graph.add_node("n4", n4_dedup_check)
_graph.add_node("n5", n5_gate_validate)
_graph.add_node("n6", n6_human_review)

_graph.set_entry_point("n1")
for src, nxt in [("n1", "n2"), ("n2", "n3"), ("n3", "n4"), ("n4", "n5"), ("n5", "n6")]:
    _graph.add_conditional_edges(src, _should_continue, {"end": END, "continue": nxt})
_graph.add_edge("n6", END)

pipeline = _graph.compile()


async def run_parse_pipeline(raw_text: str, line_user_id: Optional[str] = None) -> dict:
    """Run the full N1–N6 LangGraph parse pipeline and return a result dict."""
    initial: PipelineState = {
        "raw_text": raw_text,
        "line_user_id": line_user_id,
        "parsed": None,
        "confidence": 0.0,
        "dedup_key": None,
        "gate": "PENDING",
        "gate_errors": [],
    }
    result = await pipeline.ainvoke(initial)
    log.info("pipeline_complete", gate=result["gate"], confidence=result["confidence"])
    return {
        "gate": result["gate"],
        "confidence": result["confidence"],
        "gate_errors": result["gate_errors"],
        "draft_order": result.get("draft_order"),
        "parsed": result.get("parsed"),
    }

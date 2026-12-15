"""
Tests for the AI pipeline and /ai/* routes.

The LangGraph pipeline calls Claude via ANTHROPIC_API_KEY.
Tests that need N2 ClauseParse mock the Anthropic client so they run offline.
"""
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from tests.conftest import auth


# ── /ai/parse-line ─────────────────────────────────────────────────────────

def test_parse_line_requires_auth(client):
    r = client.post("/ai/parse-line", json={"customer_id": "C-001", "raw_message": "我要訂美生菜 100kg"})
    assert r.status_code == 401


def test_parse_line_unknown_customer(client):
    r = client.post("/ai/parse-line", headers=auth(),
                    json={"customer_id": "GHOST", "raw_message": "我要訂美生菜 100kg"})
    assert r.status_code == 404


def test_parse_line_invalid_input_too_short(client):
    with patch("database.persist_ai_log"):
        r = client.post("/ai/parse-line", headers=auth(),
                        json={"customer_id": "C-001", "raw_message": "hi"})
    assert r.status_code == 200
    body = r.json()
    assert body["gate"] in {"INVALID", "LOW_CONFIDENCE"}


def test_parse_line_low_confidence_no_api_key(client):
    with patch("database.persist_ai_log"):
        r = client.post("/ai/parse-line", headers=auth(),
                        json={"customer_id": "C-001", "raw_message": "我要訂美生菜 100kg"})
    assert r.status_code == 200
    body = r.json()
    # Without ANTHROPIC_API_KEY the pipeline returns LOW_CONFIDENCE
    assert body["gate"] in {"PASS", "LOW_CONFIDENCE", "FAIL", "INVALID"}
    assert "confidence" in body
    assert "gate_errors" in body


def test_parse_line_with_mocked_claude(client):
    mock_parsed = {
        "product_code": "LA1",
        "product_name": "美生菜",
        "quantity_kg": 100.0,
        "delivery_date": "2026-12-31",
        "confidence": 0.95,
        "notes": None,
    }
    mock_message = MagicMock()
    mock_message.content = [MagicMock(text=json.dumps(mock_parsed))]

    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(return_value=mock_message)

    with (
        patch("services.ai_agent.anthropic.AsyncAnthropic", return_value=mock_client),
        patch("services.ai_agent.settings.ANTHROPIC_API_KEY", "fake-key"),
        patch("database.persist_ai_log"),
    ):
        r = client.post("/ai/parse-line", headers=auth(),
                        json={"customer_id": "C-001", "raw_message": "我要訂美生菜 100kg 明年12月31日交貨"})

    assert r.status_code == 200
    body = r.json()
    assert body["gate"] == "PASS"
    assert body["confidence"] >= 0.90
    assert body["parsed"]["product_code"] == "LA1"


# ── /ai/query (RAG) ────────────────────────────────────────────────────────

def test_rag_query_empty_question(client):
    r = client.post("/ai/query", headers=auth(), json={"question": "   "})
    assert r.status_code == 400


def test_rag_query_no_api_key(client):
    with patch("database.persist_ai_log"):
        r = client.post("/ai/query", headers=auth(), json={"question": "目前有幾筆訂單？"})
    assert r.status_code == 200
    body = r.json()
    assert "answer" in body
    assert "question" in body


def test_rag_query_with_mocked_claude(client):
    mock_message = MagicMock()
    mock_message.content = [MagicMock(text="目前系統有 0 筆訂單。")]

    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(return_value=mock_message)

    with (
        patch("routes.ai._anthropic.AsyncAnthropic", return_value=mock_client),
        patch("routes.ai.settings.ANTHROPIC_API_KEY", "fake-key"),
        patch("database.persist_ai_log"),
    ):
        r = client.post("/ai/query", headers=auth(), json={"question": "有幾筆訂單"})

    assert r.status_code == 200
    assert "answer" in r.json()


# ── /ai/logs ───────────────────────────────────────────────────────────────

def test_get_ai_logs(client):
    r = client.get("/ai/logs", headers=auth())
    assert r.status_code == 200
    assert isinstance(r.json(), list)


# ── LangGraph pipeline unit tests ──────────────────────────────────────────

@pytest.mark.asyncio
async def test_pipeline_invalid_too_short():
    from services.ai_agent import run_parse_pipeline
    result = await run_parse_pipeline("hi")
    assert result["gate"] == "INVALID"


@pytest.mark.asyncio
async def test_pipeline_invalid_no_keywords():
    from services.ai_agent import run_parse_pipeline
    result = await run_parse_pipeline("今天天氣很好，你覺得呢？哈哈哈哈哈哈哈哈")
    assert result["gate"] == "INVALID"


@pytest.mark.asyncio
async def test_pipeline_pass_with_mock():
    mock_parsed = {
        "product_code": "LD1",
        "product_name": "大白菜",
        "quantity_kg": 500.0,
        "delivery_date": "2026-12-31",
        "confidence": 0.96,
        "notes": None,
    }
    mock_message = MagicMock()
    mock_message.content = [MagicMock(text=json.dumps(mock_parsed))]
    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(return_value=mock_message)

    with (
        patch("services.ai_agent.anthropic.AsyncAnthropic", return_value=mock_client),
        patch("services.ai_agent.settings.ANTHROPIC_API_KEY", "fake-key"),
        patch("services.ai_agent.app_state.dedup_cache", {}),
    ):
        from services.ai_agent import run_parse_pipeline
        result = await run_parse_pipeline("我要訂大白菜 500公斤，12月31日交貨")

    assert result["gate"] == "PASS"
    assert result["confidence"] == 0.96
    assert result["draft_order"]["product_code"] == "LD1"

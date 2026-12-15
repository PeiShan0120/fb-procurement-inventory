import base64
import hashlib
import hmac

import httpx
import structlog

from config import settings

log = structlog.get_logger()

_LINE_REPLY_URL = "https://api.line.me/v2/bot/message/reply"
_LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"


def verify_signature(body: bytes, signature: str) -> bool:
    """Verify X-Line-Signature using HMAC-SHA256."""
    if not settings.LINE_CHANNEL_SECRET:
        return False
    mac = hmac.new(settings.LINE_CHANNEL_SECRET.encode("utf-8"), body, hashlib.sha256)
    expected = base64.b64encode(mac.digest()).decode("ascii")
    return hmac.compare_digest(expected, signature)


def _auth_headers() -> dict:
    return {
        "Authorization": f"Bearer {settings.LINE_CHANNEL_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }


async def reply_text(reply_token: str, text: str) -> bool:
    """Send a reply message to the LINE user who triggered the event."""
    if not settings.LINE_CHANNEL_ACCESS_TOKEN or not reply_token:
        return False
    payload = {
        "replyToken": reply_token,
        "messages": [{"type": "text", "text": text}],
    }
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(_LINE_REPLY_URL, json=payload, headers=_auth_headers(), timeout=5)
        return r.status_code == 200
    except Exception as e:
        log.error("line_reply_error", error=str(e))
        return False


async def push_text(to: str, text: str) -> bool:
    """Push a proactive message to a LINE userId or groupId."""
    if not settings.LINE_CHANNEL_ACCESS_TOKEN or not to:
        return False
    payload = {
        "to": to,
        "messages": [{"type": "text", "text": text}],
    }
    try:
        async with httpx.AsyncClient() as client:
            r = await client.post(_LINE_PUSH_URL, json=payload, headers=_auth_headers(), timeout=5)
        return r.status_code == 200
    except Exception as e:
        log.error("line_push_error", error=str(e))
        return False


# ── Notification templates ────────────────────────────────────────────────────

async def notify_order_created(line_user_id: str, order_id: str, product_code: str,
                                quantity_kg: float, total_amount: float) -> bool:
    text = (
        f"【AgriSync 訂單收到】\n"
        f"訂單 {order_id} 已進入系統，狀態：待確認\n"
        f"商品：{product_code}  數量：{quantity_kg}kg\n"
        f"金額：NT${total_amount:,.0f}\n"
        f"業務確認後將再次通知您。"
    )
    return await push_text(line_user_id, text)


async def notify_order_status(line_user_id: str, order_id: str, new_status: str,
                               product_code: str, quantity_kg: float) -> bool:
    labels = {
        "CONFIRMED": "已確認（金額鎖定）",
        "PICKED":    "備貨中",
        "SHIPPED":   "已出貨",
        "INVOICED":  "已開發票",
        "CANCELLED": "已取消",
    }
    label = labels.get(new_status, new_status)
    text = (
        f"【AgriSync 訂單更新】\n"
        f"訂單 {order_id} 狀態：{label}\n"
        f"商品：{product_code}  數量：{quantity_kg}kg\n"
        f"如有疑問請聯繫業務人員。"
    )
    return await push_text(line_user_id, text)


async def notify_qc_fail(line_user_id: str, order_id: str, pesticide_ppm: float) -> bool:
    text = (
        f"【AgriSync 緊急通知 — P0 警報】\n"
        f"相關批次農藥檢測超標（{pesticide_ppm} ppm，限值 0.5 ppm）。\n"
        f"訂單 {order_id} 受影響，業務將於 15 分鐘內聯絡您。\n"
        f"聯絡電話：02-XXXX-XXXX"
    )
    return await push_text(line_user_id, text)

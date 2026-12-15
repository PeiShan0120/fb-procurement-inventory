"""
LINE Pay v3 integration (Taiwan).

Sandbox:    https://sandbox-api-pay.line.me
Production: https://api-pay.line.me

Called from routes/payment.py.
Credentials: LINE_PAY_CHANNEL_ID, LINE_PAY_CHANNEL_SECRET, LINE_PAY_SANDBOX in Railway env vars.
"""
import base64
import hashlib
import hmac
import json
import uuid

import httpx
import structlog

from config import settings

log = structlog.get_logger()

_SANDBOX = "https://sandbox-api-pay.line.me"
_PROD = "https://api-pay.line.me"


def _host() -> str:
    return _SANDBOX if settings.LINE_PAY_SANDBOX else _PROD


def _sign(uri: str, body: str, nonce: str) -> str:
    secret = settings.LINE_PAY_CHANNEL_SECRET
    message = secret + uri + body + nonce
    digest = hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def _headers(uri: str, body: str) -> dict:
    nonce = str(uuid.uuid4())
    return {
        "Content-Type": "application/json",
        "X-LINE-ChannelId": settings.LINE_PAY_CHANNEL_ID,
        "X-LINE-Authorization-Nonce": nonce,
        "X-LINE-Authorization": _sign(uri, body, nonce),
    }


async def create_payment_request(
    order_id: str,
    amount: int,
    product_name: str,
    return_url: str,
    cancel_url: str,
) -> dict:
    if not settings.LINE_PAY_CHANNEL_ID or not settings.LINE_PAY_CHANNEL_SECRET:
        return {"error": "LINE_PAY_CHANNEL_ID or LINE_PAY_CHANNEL_SECRET not configured"}

    uri = "/v3/payments/request"
    payload = {
        "amount": amount,
        "currency": "TWD",
        "orderId": order_id,
        "packages": [
            {
                "id": order_id,
                "amount": amount,
                "name": "AgriSync Order",
                "products": [{"name": product_name, "quantity": 1, "price": amount}],
            }
        ],
        "redirectUrls": {"confirmUrl": return_url, "cancelUrl": cancel_url},
    }
    body = json.dumps(payload, separators=(",", ":"))
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{_host()}{uri}", content=body, headers=_headers(uri, body), timeout=10
            )
        data = resp.json()
        log.info("line_pay_request", order_id=order_id, return_code=data.get("returnCode"))
        return data
    except Exception as e:
        log.error("line_pay_request_error", error=str(e))
        return {"error": str(e)}


async def confirm_payment(transaction_id: str, amount: int) -> dict:
    if not settings.LINE_PAY_CHANNEL_ID or not settings.LINE_PAY_CHANNEL_SECRET:
        return {"error": "LINE Pay not configured"}

    uri = f"/v3/payments/{transaction_id}/confirm"
    payload = {"amount": amount, "currency": "TWD"}
    body = json.dumps(payload, separators=(",", ":"))
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{_host()}{uri}", content=body, headers=_headers(uri, body), timeout=10
            )
        data = resp.json()
        log.info("line_pay_confirm", transaction_id=transaction_id, return_code=data.get("returnCode"))
        return data
    except Exception as e:
        log.error("line_pay_confirm_error", error=str(e))
        return {"error": str(e)}

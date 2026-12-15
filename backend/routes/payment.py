"""
LINE Pay v3 payment routes.

POST /payment/line-pay/request  — create a payment request (returns LINE Pay URL)
GET  /payment/line-pay/confirm  — confirm after LINE redirects the user back

Called from main.py (app.include_router(payment_router)).
No existing file contains FastAPI payment endpoints — services/payment_service.py
is a pure HTTP client helper with no routes.

Reads: state.orders[order_id] (total_amount, product_code, quantity_kg).
Writes: order["status"], order["payment_transaction_id"], then db.persist_order().
"""
import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import database as db
import state
from config import settings
from services.payment_service import confirm_payment, create_payment_request

log = structlog.get_logger()
router = APIRouter(prefix="/api/v1/payment", tags=["payment"])


class LinePayRequestBody(BaseModel):
    order_id: str


@router.post("/line-pay/request")
async def request_line_pay(body: LinePayRequestBody):
    order = state.orders.get(body.order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    amount = int(order.get("total_amount", 0))
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Order total_amount must be > 0")

    product_name = f"{order.get('product_code', 'Product')} {order.get('quantity_kg', 0)}kg"
    return_url = f"{settings.FRONTEND_URL}/payment/confirm"
    cancel_url = f"{settings.FRONTEND_URL}/payment/cancel"

    result = await create_payment_request(
        order_id=body.order_id,
        amount=amount,
        product_name=product_name,
        return_url=return_url,
        cancel_url=cancel_url,
    )

    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])

    log.info("line_pay_request_ok", order_id=body.order_id, return_code=result.get("returnCode"))
    return result


@router.get("/line-pay/confirm")
async def confirm_line_pay(transactionId: str, orderId: str):
    order = state.orders.get(orderId)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    amount = int(order.get("total_amount", 0))
    result = await confirm_payment(transaction_id=transactionId, amount=amount)

    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])

    if result.get("returnCode") == "0000":
        order["status"] = "CONFIRMED"
        order["payment_transaction_id"] = transactionId
        db.persist_order(order)
        log.info("line_pay_confirmed", order_id=orderId, transaction_id=transactionId)

    return result

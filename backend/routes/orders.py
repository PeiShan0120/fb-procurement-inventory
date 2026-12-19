import hashlib
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException
from models import OrderCreate, OrderStatusUpdate
import state
import database as db
from config import DEDUP_TTL_SECONDS, VALID_ORDER_STATUSES

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


def _make_dedup_hash(body: OrderCreate) -> str:
    raw = f"{body.customer_id}:{body.product_code}:{body.quantity_kg}:{body.delivery_date}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _dedup_expired(entry: dict) -> bool:
    return datetime.utcnow() - entry["created_at"] > timedelta(seconds=DEDUP_TTL_SECONDS)


@router.post("", status_code=201)
async def create_order(body: OrderCreate):
    # Gate 1 — customer auth
    customer = state.customers.get(body.customer_id)
    if not customer or customer["status"] != "active":
        raise HTTPException(status_code=403, detail="EX-AUTH-001: customer not found or inactive")

    # Gate 2 — product version
    product = state.products.get(body.product_code)
    if not product or product["status"] != "active":
        raise HTTPException(status_code=404, detail="EX-PRD-001: product not found or inactive")

    # Gate 3 — inventory
    available_lot = next(
        (l for l in state.lots.values()
         if l["product_code"] == body.product_code and l["status"] == "available" and l["weight_kg"] >= body.quantity_kg),
        None,
    )
    if not available_lot:
        raise HTTPException(status_code=422, detail="EX-INV-001: insufficient inventory")

    # Gate 4 — Redis dedup (SHA256 hash, 60s TTL)
    dedup_hash = _make_dedup_hash(body)
    existing = state.dedup_cache.get(dedup_hash)
    if existing and not _dedup_expired(existing):
        exc_id = state.next_exception_id("P1")
        exc = {
            "id": exc_id,
            "code": "EX-OD-001",
            "severity": "P1",
            "description": f"Duplicate order blocked: same customer/product/qty/date within 60s (original: {existing['order_id']})",
            "lot_id": None,
            "affected_orders": [existing["order_id"]],
            "original_order_id": existing["order_id"],
            "dedup_hash": dedup_hash,
            "status": "OPEN",
            "sla_deadline": None,
            "resolved_by": None,
            "resolved_at": None,
            "resolution_note": None,
            "created_at": datetime.utcnow().isoformat(),
        }
        state.exceptions[exc_id] = exc
        db.persist_exception(exc)
        raise HTTPException(
            status_code=409,
            detail={
                "error_code": "EX-OD-001",
                "message": "Duplicate order detected within 60-second window",
                "original_order_id": existing["order_id"],
                "dedup_hash": dedup_hash[:16] + "...",
                "exception_id": exc_id,
            },
        )

    # Gate 5 — credit limit
    order_total = body.quantity_kg * body.unit_price
    if customer["credit_used"] + order_total > customer["credit_limit"]:
        raise HTTPException(status_code=422, detail="EX-CR-001: credit limit exceeded")

    # Create order as DRAFT (SDD §3.1 — business confirms → CONFIRMED)
    order_id = state.next_order_id()
    now = datetime.utcnow().isoformat()
    order = {
        "id": order_id,
        "customer_id": body.customer_id,
        "product_code": body.product_code,
        "quantity_kg": body.quantity_kg,
        "unit_price": body.unit_price,
        "total_amount": order_total,
        "delivery_date": body.delivery_date,
        "status": "DRAFT",
        "dedup_hash": dedup_hash,
        "line_message_raw": body.line_message_raw,
        "ai_confidence": body.ai_confidence,
        "price_locked": False,
        "price_locked_at": None,
        "status_history": [{"status": "DRAFT", "timestamp": now}],
        "created_at": now,
        "updated_at": now,
    }
    state.orders[order_id] = order
    db.persist_order(order)

    state.customers[body.customer_id]["credit_used"] += order_total
    state.dedup_cache[dedup_hash] = {"order_id": order_id, "created_at": datetime.utcnow()}

    # Notify customer via LINE that order is received and pending confirmation
    line_uid = customer.get("line_user_id") if customer else None
    if line_uid:
        from services.line_notify import push_text
        await push_text(
            line_uid,
            f"【AgriSync 訂單已建立】\n"
            f"訂單 {order_id} 已進入系統，狀態：待業務確認（DRAFT）\n"
            f"品項：{body.product_code}  數量：{body.quantity_kg}kg\n"
            f"金額：NT${order_total:,.0f}\n"
            f"業務確認後將再次通知您，感謝訂購！",
        )

    return _envelope({
        "order_id": order_id,
        "status": "DRAFT",
        "total_amount": order_total,
        "dedup_hash": dedup_hash[:16] + "...",
        "message": "Order created as DRAFT — confirm to lock price",
    })


@router.get("/{order_id}")
def get_order(order_id: str):
    order = state.orders.get(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return _envelope(order)


_NEXT_STATUSES: dict[str, list[str]] = {
    "DRAFT":     ["CONFIRMED", "CANCELLED"],
    "PENDING":   ["CONFIRMED", "CANCELLED"],
    "CONFIRMED": ["PICKED",    "CANCELLED"],
    "PICKED":    ["SHIPPED",   "CANCELLED"],
    "SHIPPED":   ["INVOICED",  "CANCELLED"],
    "INVOICED":  [],
    "CANCELLED": [],
    "PAID":      [],
}


@router.patch("/{order_id}/status")
async def update_order_status(order_id: str, body: OrderStatusUpdate):
    order = state.orders.get(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if body.status not in VALID_ORDER_STATUSES:
        raise HTTPException(status_code=422, detail=f"Invalid status: {body.status}")

    old_status = order["status"]
    allowed = _NEXT_STATUSES.get(old_status, [])
    if body.status not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"EX-ORD-004: 狀態轉換不合法 — {old_status} → {body.status} 不被允許。允許的下一步：{allowed or ['（終態）']}",
        )
    now = datetime.utcnow().isoformat()
    order["status"] = body.status
    order["updated_at"] = now
    order["status_history"].append({"status": body.status, "timestamp": now})

    # Lock price on first CONFIRMED transition (SDD VG-4)
    if body.status == "CONFIRMED" and not order["price_locked"]:
        order["price_locked"] = True
        order["price_locked_at"] = now

    if body.note:
        order["status_note"] = body.note

    db.persist_order(order)

    # Auto-create AR invoice on INVOICED (SC-02 應收應付)
    if body.status == "INVOICED" and old_status != "INVOICED":
        invoice_id = state.next_invoice_id()
        due_date = (datetime.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d")
        invoice = {
            "id": invoice_id,
            "order_id": order_id,
            "customer_id": order["customer_id"],
            "amount": order["total_amount"],
            "due_date": due_date,
            "status": "UNPAID",
            "paid_at": None,
            "transaction_id": None,
            "note": None,
            "created_at": now,
        }
        state.invoices[invoice_id] = invoice
        db.persist_invoice(invoice)

    # Reverse credit on CANCELLED
    if body.status == "CANCELLED" and old_status not in ("CANCELLED", "PAID"):
        customer = state.customers.get(order["customer_id"])
        if customer:
            customer["credit_used"] = max(0.0, customer["credit_used"] - order["total_amount"])
            db.persist_customer(customer)

    # Push LINE notification if customer has a bound LINE user ID
    customer = state.customers.get(order["customer_id"])
    line_uid = customer.get("line_user_id") if customer else None
    if line_uid:
        from services.line_notify import notify_order_status
        await notify_order_status(
            line_uid, order_id, body.status,
            order["product_code"], order["quantity_kg"],
        )

    return _envelope({
        "order_id": order_id,
        "status": body.status,
        "updated_at": now,
        "price_locked": order["price_locked"],
        "price_locked_at": order.get("price_locked_at"),
    })


@router.get("")
def list_orders():
    return _envelope(list(state.orders.values()), {"total": len(state.orders)})

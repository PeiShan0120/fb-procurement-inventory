import hashlib
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException
from models import OrderCreate, OrderStatusUpdate
import state

router = APIRouter(prefix="/orders", tags=["orders"])

DEDUP_TTL_SECONDS = 60
VALID_STATUSES = ["PENDING", "CONFIRMED", "PICKED", "SHIPPED", "INVOICED", "CANCELLED"]


def _make_dedup_hash(body: OrderCreate) -> str:
    raw = f"{body.customer_id}:{body.product_code}:{body.quantity_kg}:{body.delivery_date}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _dedup_expired(entry: dict) -> bool:
    return datetime.utcnow() - entry["created_at"] > timedelta(seconds=DEDUP_TTL_SECONDS)


@router.post("", status_code=201)
def create_order(body: OrderCreate):
    # Gate 1 — customer auth
    customer = state.customers.get(body.customer_id)
    if not customer or customer["status"] != "active":
        raise HTTPException(status_code=403, detail="EX-AUTH-001: customer not found or inactive")

    # Gate 2 — product version
    product = state.products.get(body.product_code)
    if not product or product["status"] != "active":
        raise HTTPException(status_code=404, detail="EX-PRD-001: product not found or inactive")

    # Gate 3 — inventory (simplified: check any available lot for product)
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
        exc_id = state.next_exception_id()
        state.exceptions[exc_id] = {
            "id": exc_id,
            "code": "EX-OD-001",
            "severity": "MAJOR",
            "description": "Duplicate order blocked by Redis SHA256 dedup",
            "original_order_id": existing["order_id"],
            "dedup_hash": dedup_hash,
            "status": "OPEN",
            "created_at": datetime.utcnow().isoformat(),
        }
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

    # Create order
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
        "status": "CONFIRMED",
        "dedup_hash": dedup_hash,
        "line_message_raw": body.line_message_raw,
        "created_at": now,
        "updated_at": now,
    }
    state.orders[order_id] = order

    # Update credit usage
    state.customers[body.customer_id]["credit_used"] += order_total

    # Store in dedup cache
    state.dedup_cache[dedup_hash] = {"order_id": order_id, "created_at": datetime.utcnow()}

    return {
        "order_id": order_id,
        "status": "CONFIRMED",
        "total_amount": order_total,
        "dedup_hash": dedup_hash[:16] + "...",
        "message": "Order created and confirmed",
    }


@router.get("/{order_id}")
def get_order(order_id: str):
    order = state.orders.get(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@router.patch("/{order_id}/status")
def update_order_status(order_id: str, body: OrderStatusUpdate):
    order = state.orders.get(order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if body.status not in VALID_STATUSES:
        raise HTTPException(status_code=422, detail=f"Invalid status: {body.status}")

    order["status"] = body.status
    order["updated_at"] = datetime.utcnow().isoformat()
    if body.note:
        order["status_note"] = body.note
    return {"order_id": order_id, "status": body.status, "updated_at": order["updated_at"]}


@router.get("")
def list_orders():
    return list(state.orders.values())

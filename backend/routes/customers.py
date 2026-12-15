from fastapi import APIRouter, HTTPException
from models import LineBindRequest
import state
import database as db

router = APIRouter(prefix="/api/v1/customers", tags=["customers"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


@router.get("")
def list_customers():
    return _envelope(list(state.customers.values()), {"total": len(state.customers)})


@router.get("/line/pending")
def list_pending_line_ids():
    """LINE user IDs that messaged the OA but aren't bound to any customer yet."""
    return _envelope(state.unbound_line_ids, {"total": len(state.unbound_line_ids)})


@router.post("/{customer_id}/bind-line")
def bind_line_user(customer_id: str, body: LineBindRequest):
    customer = state.customers.get(customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")

    # Check not already claimed by another customer
    conflict = next(
        (c for c in state.customers.values()
         if c.get("line_user_id") == body.line_user_id and c["id"] != customer_id),
        None,
    )
    if conflict:
        raise HTTPException(
            status_code=409,
            detail=f"LINE user ID already bound to customer {conflict['id']}",
        )

    state.customers[customer_id]["line_user_id"] = body.line_user_id
    db.persist_customer(state.customers[customer_id])

    # Remove from unbound list
    state.unbound_line_ids[:] = [
        u for u in state.unbound_line_ids if u["line_user_id"] != body.line_user_id
    ]

    return _envelope({
        "customer_id": customer_id,
        "line_user_id": body.line_user_id,
        "status": "bound",
    })


@router.delete("/{customer_id}/bind-line")
def unbind_line_user(customer_id: str):
    customer = state.customers.get(customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
    state.customers[customer_id]["line_user_id"] = None
    db.persist_customer(state.customers[customer_id])
    return _envelope({"customer_id": customer_id, "status": "unbound"})

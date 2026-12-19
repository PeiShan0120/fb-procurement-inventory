from datetime import datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from models import LineBindRequest, CustomerCreate
import state
import database as db


class CustomerAuthRequest(BaseModel):
    password: str

router = APIRouter(prefix="/api/v1/customers", tags=["customers"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


@router.get("")
def list_customers():
    return _envelope(list(state.customers.values()), {"total": len(state.customers)})


@router.post("")
def create_customer(body: CustomerCreate):
    nums = []
    for cid in state.customers:
        try:
            nums.append(int(cid.split("-")[-1]))
        except (ValueError, IndexError):
            pass
    next_num = max(nums, default=0) + 1
    customer_id = f"C-{next_num:03d}"

    if customer_id in state.customers:
        raise HTTPException(status_code=409, detail=f"Customer ID {customer_id} already exists")

    customer = {
        "id": customer_id,
        "name": body.name,
        "credit_limit": body.credit_limit,
        "credit_used": body.credit_used,
        "status": body.status,
        "line_user_id": body.line_user_id,
        "password": body.password or "",
    }
    state.customers[customer_id] = customer
    db.persist_customer(customer)
    return _envelope(customer)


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


@router.post("/{customer_id}/auth")
def auth_customer(customer_id: str, body: CustomerAuthRequest):
    customer = state.customers.get(customer_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
    stored = customer.get("password") or ""
    if not stored or body.password != stored:
        raise HTTPException(status_code=401, detail="Invalid customer password")
    session = {
        "id": f"SES-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}",
        "customer_id": customer_id,
        "customer_name": customer["name"],
        "login_at": datetime.utcnow().isoformat(),
    }
    state.customer_sessions.append(session)
    if len(state.customer_sessions) > 1000:
        state.customer_sessions[:] = state.customer_sessions[-1000:]
    return _envelope({"ok": True, "customer_id": customer_id, "name": customer["name"]})


@router.get("/sessions")
def list_customer_sessions(limit: int = 200):
    sessions = state.customer_sessions[-limit:][::-1]
    return _envelope(sessions, {"total": len(state.customer_sessions)})

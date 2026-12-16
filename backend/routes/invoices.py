from datetime import datetime
from typing import Optional
from fastapi import APIRouter, HTTPException
from models import InvoiceMarkPaid
import state
import database as db

router = APIRouter(prefix="/api/v1/invoices", tags=["invoices"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


def _check_overdue(inv: dict):
    if inv["status"] == "UNPAID" and inv.get("due_date"):
        try:
            due = datetime.strptime(inv["due_date"][:10], "%Y-%m-%d")
            if datetime.utcnow() > due:
                inv["status"] = "OVERDUE"
                db.persist_invoice(inv)
        except (ValueError, TypeError):
            pass


@router.get("")
def list_invoices(customer_id: Optional[str] = None, status: Optional[str] = None):
    result = list(state.invoices.values())
    for inv in result:
        _check_overdue(inv)
    if customer_id:
        result = [i for i in result if i["customer_id"] == customer_id]
    if status:
        result = [i for i in result if i["status"] == status.upper()]
    result.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return _envelope(result, {"total": len(result)})


@router.get("/summary")
def invoice_summary():
    summaries: dict = {}
    for inv in state.invoices.values():
        _check_overdue(inv)
        cid = inv["customer_id"]
        if cid not in summaries:
            customer = state.customers.get(cid, {})
            summaries[cid] = {
                "customer_id": cid,
                "customer_name": customer.get("name", cid),
                "total_invoiced": 0.0,
                "total_paid": 0.0,
                "total_outstanding": 0.0,
                "invoice_count": 0,
                "overdue_count": 0,
            }
        s = summaries[cid]
        s["total_invoiced"] += inv["amount"]
        s["invoice_count"] += 1
        if inv["status"] == "PAID":
            s["total_paid"] += inv["amount"]
        elif inv["status"] in ("UNPAID", "OVERDUE"):
            s["total_outstanding"] += inv["amount"]
        if inv["status"] == "OVERDUE":
            s["overdue_count"] += 1
    return _envelope(list(summaries.values()), {"total": len(summaries)})


@router.get("/{invoice_id}")
def get_invoice(invoice_id: str):
    inv = state.invoices.get(invoice_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    _check_overdue(inv)
    return _envelope(inv)


@router.patch("/{invoice_id}/pay")
def mark_invoice_paid(invoice_id: str, body: InvoiceMarkPaid):
    inv = state.invoices.get(invoice_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv["status"] == "PAID":
        raise HTTPException(status_code=409, detail="Invoice already paid")
    if inv["status"] == "VOID":
        raise HTTPException(status_code=409, detail="Cannot pay a voided invoice")

    now = datetime.utcnow().isoformat()
    inv["status"] = "PAID"
    inv["paid_at"] = now
    if body.transaction_id:
        inv["transaction_id"] = body.transaction_id
    if body.note:
        inv["note"] = body.note
    db.persist_invoice(inv)

    # Advance linked order to PAID
    order = state.orders.get(inv["order_id"])
    if order and order["status"] == "INVOICED":
        order["status"] = "PAID"
        order["updated_at"] = now
        order["status_history"].append({"status": "PAID", "timestamp": now})
        db.persist_order(order)

    return _envelope(inv)


@router.patch("/{invoice_id}/void")
def void_invoice(invoice_id: str):
    inv = state.invoices.get(invoice_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv["status"] == "PAID":
        raise HTTPException(status_code=409, detail="Cannot void a paid invoice")

    inv["status"] = "VOID"
    db.persist_invoice(inv)
    return _envelope({"invoice_id": invoice_id, "status": "VOID"})

from datetime import datetime
from fastapi import APIRouter
import state
import database as db

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


def _days_overdue(due_date_str: str) -> int:
    try:
        due = datetime.strptime(due_date_str[:10], "%Y-%m-%d")
        return (datetime.utcnow() - due).days
    except (ValueError, TypeError):
        return 0


def _refresh_overdue():
    for inv in state.invoices.values():
        if inv["status"] == "UNPAID" and inv.get("due_date"):
            if _days_overdue(inv["due_date"]) > 0:
                inv["status"] = "OVERDUE"
                db.persist_invoice(inv)


@router.get("/settlement")
def settlement_report():
    _refresh_overdue()
    now = datetime.utcnow().isoformat()

    total_ar = sum(i["amount"] for i in state.invoices.values() if i["status"] != "VOID")
    total_paid = sum(i["amount"] for i in state.invoices.values() if i["status"] == "PAID")
    total_outstanding = sum(
        i["amount"] for i in state.invoices.values() if i["status"] in ("UNPAID", "OVERDUE")
    )

    summaries: dict = {}
    for inv in state.invoices.values():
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

    aging = {"current": 0.0, "overdue_30": 0.0, "overdue_60": 0.0, "critical": 0.0}
    for inv in state.invoices.values():
        if inv["status"] not in ("UNPAID", "OVERDUE"):
            continue
        days = _days_overdue(inv.get("due_date", now[:10]))
        if days <= 0:
            aging["current"] += inv["amount"]
        elif days <= 30:
            aging["overdue_30"] += inv["amount"]
        elif days <= 60:
            aging["overdue_60"] += inv["amount"]
        else:
            aging["critical"] += inv["amount"]

    invoices_sorted = sorted(
        state.invoices.values(), key=lambda x: x.get("created_at", ""), reverse=True
    )

    return _envelope({
        "generated_at": now,
        "total_ar": total_ar,
        "total_paid": total_paid,
        "total_outstanding": total_outstanding,
        "by_customer": list(summaries.values()),
        "aging": aging,
        "invoices": list(invoices_sorted),
    })


@router.get("/orders-summary")
def orders_summary():
    status_counts: dict = {}
    total_amount: dict = {}
    for order in state.orders.values():
        s = order["status"]
        status_counts[s] = status_counts.get(s, 0) + 1
        total_amount[s] = total_amount.get(s, 0.0) + order.get("total_amount", 0.0)

    return _envelope({
        "generated_at": datetime.utcnow().isoformat(),
        "total_orders": len(state.orders),
        "by_status": [
            {"status": s, "count": status_counts[s], "total_amount": total_amount[s]}
            for s in sorted(status_counts)
        ],
    })

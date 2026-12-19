from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException
from models import QualityCheckRequest
import state
import database as db
from config import PESTICIDE_HARD_LIMIT_PPM, QC_P0_SLA_MINUTES

router = APIRouter(prefix="/api/v1/lots", tags=["lots"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


def _enrich(lot: dict) -> dict:
    supplier = state.supplier_scores.get(lot.get("supplier_id", ""), {})
    return {**lot, "supplier_name": supplier.get("name", "")}


@router.post("/{lot_id}/quality-checks", status_code=200)
async def quality_check(lot_id: str, body: QualityCheckRequest):
    lot = state.lots.get(lot_id)
    if not lot:
        raise HTTPException(status_code=404, detail="Lot not found")
    if lot["status"] not in ("available", "pending_qc"):
        raise HTTPException(status_code=409, detail=f"Lot status is {lot['status']}, QC not applicable")

    now = datetime.utcnow().isoformat()
    original_weight_kg = lot["weight_kg"]
    lot["pesticide_ppm"] = body.pesticide_ppm
    lot["weight_kg"] = body.weight_kg

    # HARD RULE — no LLM involved, Rule Engine decision
    if body.pesticide_ppm > PESTICIDE_HARD_LIMIT_PPM:
        lot["status"] = "QUARANTINED"

        # Find orders affected by this lot's product that haven't shipped yet
        pre_ship = {"DRAFT", "PENDING", "CONFIRMED", "PICKED"}
        affected_orders = [
            o["id"] for o in state.orders.values()
            if o["product_code"] == lot["product_code"] and o["status"] in pre_ship
        ]

        exc_id = state.next_exception_id("P0")
        exc = {
            "id": exc_id,
            "code": "EX-WH-002",
            "severity": "P0",
            "description": f"Food safety QC fail: pesticide {body.pesticide_ppm} ppm exceeds limit {PESTICIDE_HARD_LIMIT_PPM} ppm",
            "lot_id": lot_id,
            "pesticide_ppm": body.pesticide_ppm,
            "hard_limit_ppm": PESTICIDE_HARD_LIMIT_PPM,
            "affected_orders": affected_orders,
            "status": "OPEN",
            "resolved_by": None,
            "resolved_at": None,
            "resolution_note": None,
            "created_at": now,
            "sla_deadline": _add_minutes(now, QC_P0_SLA_MINUTES),
        }
        state.exceptions[exc_id] = exc
        db.persist_lot(lot)
        db.persist_exception(exc)

        # Notify affected customers via LINE — soft delivery-delay message only
        from services.line_notify import notify_qc_fail_customer
        notified_customers = set()
        for oid in affected_orders:
            order = state.orders.get(oid)
            if not order:
                continue
            customer = state.customers.get(order["customer_id"])
            line_uid = customer.get("line_user_id") if customer else None
            if line_uid and order["customer_id"] not in notified_customers:
                await notify_qc_fail_customer(line_uid, oid)
                notified_customers.add(order["customer_id"])

        return _envelope({
            "lot_id": lot_id,
            "qc_result": "FAIL",
            "lot_status": "QUARANTINED",
            "exception_code": "EX-WH-002",
            "exception_id": exc_id,
            "pesticide_ppm": body.pesticide_ppm,
            "hard_limit_ppm": PESTICIDE_HARD_LIMIT_PPM,
            "affected_orders": affected_orders,
            "decision_engine": "RuleEngine",
            "p0_alarm": True,
            "sla_minutes": QC_P0_SLA_MINUTES,
            "message": f"QUARANTINED — P0 alarm triggered, human review required within {QC_P0_SLA_MINUTES} minutes",
        })

    lot["status"] = "qc_passed"
    db.persist_lot(lot)

    # Partial QC: if inspector weighed less than the original lot, create a remainder lot
    remainder_weight = round(original_weight_kg - body.weight_kg, 3)
    remainder_lot_id = None
    if remainder_weight > 0:
        remainder_lot_id = f"{lot_id}-R"
        remainder_lot = {
            "id": remainder_lot_id,
            "product_code": lot["product_code"],
            "weight_kg": remainder_weight,
            "status": "pending_qc",
            "pesticide_ppm": None,
            "supplier_id": lot.get("supplier_id"),
            "created_at": now,
        }
        state.lots[remainder_lot_id] = remainder_lot
        db.persist_lot(remainder_lot)

    return _envelope({
        "lot_id": lot_id,
        "qc_result": "PASS",
        "lot_status": "qc_passed",
        "pesticide_ppm": body.pesticide_ppm,
        "hard_limit_ppm": PESTICIDE_HARD_LIMIT_PPM,
        "decision_engine": "RuleEngine",
        "p0_alarm": False,
        "remainder_lot_id": remainder_lot_id,
        "remainder_weight_kg": remainder_weight if remainder_weight > 0 else None,
        "message": "QC passed — lot available for picking"
            + (f"；剩餘 {remainder_weight} kg 已建立新批次 {remainder_lot_id}（待QC）" if remainder_lot_id else ""),
    })


@router.get("/{lot_id}")
def get_lot(lot_id: str):
    lot = state.lots.get(lot_id)
    if not lot:
        raise HTTPException(status_code=404, detail="Lot not found")
    return _envelope(_enrich(lot))


@router.get("")
def list_lots():
    enriched = [_enrich(l) for l in state.lots.values()]
    return _envelope(enriched, {"total": len(state.lots)})


def _add_minutes(iso_str: str, minutes: int) -> str:
    dt = datetime.fromisoformat(iso_str)
    return (dt + timedelta(minutes=minutes)).isoformat()

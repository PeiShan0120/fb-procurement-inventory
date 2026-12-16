from datetime import datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import state
import database as db

router = APIRouter(prefix="/api/v1/suppliers", tags=["suppliers"])


class InboundLotCreate(BaseModel):
    product_code: str
    weight_kg: float
    notes: str | None = None


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


@router.get("")
def list_suppliers():
    return _envelope(list(state.supplier_scores.values()), {"total": len(state.supplier_scores)})


@router.get("/{supplier_id}")
def get_supplier(supplier_id: str):
    supplier = state.supplier_scores.get(supplier_id)
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")
    lots = [l for l in state.lots.values() if l.get("supplier_id") == supplier_id]
    return _envelope({**supplier, "lots": lots, "lot_count": len(lots)})


@router.post("/{supplier_id}/lots", status_code=201)
def declare_inbound_lot(supplier_id: str, body: InboundLotCreate):
    if supplier_id not in state.supplier_scores:
        raise HTTPException(status_code=404, detail="Supplier not found")
    product = state.products.get(body.product_code)
    if not product or product["status"] != "active":
        raise HTTPException(status_code=404, detail="EX-PRD-001: product not found or inactive")

    now = datetime.utcnow()
    date_prefix = f"L-{now.strftime('%Y%m%d')}"
    existing_today = [lid for lid in state.lots if lid.startswith(date_prefix)]
    seq = len(existing_today) + 1
    lot_id = f"{date_prefix}-{seq:03d}"

    lot = {
        "id": lot_id,
        "product_code": body.product_code,
        "weight_kg": body.weight_kg,
        "status": "pending_qc",
        "pesticide_ppm": None,
        "supplier_id": supplier_id,
        "created_at": now.isoformat(),
        "notes": body.notes,
    }
    state.lots[lot_id] = lot
    db.persist_lot(lot)
    return _envelope({
        "lot_id": lot_id,
        "status": "pending_qc",
        "supplier_id": supplier_id,
        "product_code": body.product_code,
        "weight_kg": body.weight_kg,
        "message": "Lot declared — awaiting QC inspection",
    })

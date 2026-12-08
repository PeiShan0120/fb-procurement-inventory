from datetime import datetime
from fastapi import APIRouter, HTTPException
from models import QualityCheckRequest
import state
from config import PESTICIDE_HARD_LIMIT_PPM, QC_P0_SLA_MINUTES

router = APIRouter(prefix="/lots", tags=["lots"])


@router.post("/{lot_id}/quality-checks", status_code=200)
def quality_check(lot_id: str, body: QualityCheckRequest):
    lot = state.lots.get(lot_id)
    if not lot:
        raise HTTPException(status_code=404, detail="Lot not found")
    if lot["status"] not in ("available", "pending_qc"):
        raise HTTPException(status_code=409, detail=f"Lot status is {lot['status']}, QC not applicable")

    now = datetime.utcnow().isoformat()
    lot["pesticide_ppm"] = body.pesticide_ppm
    lot["weight_kg"] = body.weight_kg

    # HARD RULE — no LLM involved, Rule Engine decision
    if body.pesticide_ppm > PESTICIDE_HARD_LIMIT_PPM:
        lot["status"] = "QUARANTINED"
        exc_id = state.next_exception_id()
        state.exceptions[exc_id] = {
            "id": exc_id,
            "code": "EX-WH-002",
            "severity": "CRITICAL",
            "description": f"Food safety QC fail: pesticide {body.pesticide_ppm} ppm exceeds limit {PESTICIDE_HARD_LIMIT_PPM} ppm",
            "lot_id": lot_id,
            "pesticide_ppm": body.pesticide_ppm,
            "hard_limit_ppm": PESTICIDE_HARD_LIMIT_PPM,
            "status": "OPEN",
            "created_at": now,
            "sla_deadline": _add_minutes(now, QC_P0_SLA_MINUTES),
        }
        return {
            "lot_id": lot_id,
            "qc_result": "FAIL",
            "lot_status": "QUARANTINED",
            "exception_code": "EX-WH-002",
            "exception_id": exc_id,
            "pesticide_ppm": body.pesticide_ppm,
            "hard_limit_ppm": PESTICIDE_HARD_LIMIT_PPM,
            "decision_engine": "RuleEngine",
            "p0_alarm": True,
            "sla_minutes": QC_P0_SLA_MINUTES,
            "message": f"QUARANTINED — P0 alarm triggered, human review required within {QC_P0_SLA_MINUTES} minutes",
        }

    lot["status"] = "qc_passed"
    return {
        "lot_id": lot_id,
        "qc_result": "PASS",
        "lot_status": "qc_passed",
        "pesticide_ppm": body.pesticide_ppm,
        "hard_limit_ppm": PESTICIDE_HARD_LIMIT_PPM,
        "decision_engine": "RuleEngine",
        "p0_alarm": False,
        "message": "QC passed — lot available for picking",
    }


@router.get("/{lot_id}")
def get_lot(lot_id: str):
    lot = state.lots.get(lot_id)
    if not lot:
        raise HTTPException(status_code=404, detail="Lot not found")
    return lot


@router.get("")
def list_lots():
    return list(state.lots.values())


def _add_minutes(iso_str: str, minutes: int) -> str:
    dt = datetime.fromisoformat(iso_str)
    from datetime import timedelta
    return (dt + timedelta(minutes=minutes)).isoformat()

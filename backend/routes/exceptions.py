from datetime import datetime
from fastapi import APIRouter, HTTPException
from models import ExceptionResolveRequest, EightDReportRequest
import state
import database as db

router = APIRouter(prefix="/api/v1/exceptions", tags=["exceptions"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


@router.get("")
def list_exceptions(severity: str = None, status: str = None):
    result = list(state.exceptions.values())
    if severity:
        result = [e for e in result if e.get("severity") == severity.upper()]
    if status:
        result = [e for e in result if e.get("status") == status.upper()]
    return _envelope(result, {"total": len(result)})


@router.get("/{exception_id}")
def get_exception(exception_id: str):
    exc = state.exceptions.get(exception_id)
    if not exc:
        raise HTTPException(status_code=404, detail="Exception not found")
    return _envelope(exc)


@router.post("/{exception_id}/resolve")
def resolve_exception(exception_id: str, body: ExceptionResolveRequest):
    exc = state.exceptions.get(exception_id)
    if not exc:
        raise HTTPException(status_code=404, detail="Exception not found")
    if exc["status"] == "RESOLVED":
        raise HTTPException(status_code=409, detail="Exception already resolved")

    now = datetime.utcnow().isoformat()
    exc["status"] = "RESOLVED"
    exc["resolved_by"] = body.resolved_by
    exc["resolution_note"] = body.resolution_note
    exc["resolved_at"] = now
    db.persist_exception(exc)

    return _envelope({
        "exception_id": exception_id,
        "status": "RESOLVED",
        "resolved_by": body.resolved_by,
        "resolved_at": now,
    })


@router.post("/{exception_id}/8d-report")
def submit_8d_report(exception_id: str, body: EightDReportRequest):
    exc = state.exceptions.get(exception_id)
    if not exc:
        raise HTTPException(status_code=404, detail="Exception not found")

    report = {
        "exception_id": exception_id,
        "report_type": "8D",
        "d1_team": body.d1_team,
        "d2_problem": body.d2_problem,
        "d3_containment": body.d3_containment,
        "d4_root_cause": body.d4_root_cause,
        "d5_corrective_action": body.d5_corrective_action,
        "d6_validation": body.d6_validation,
        "d7_prevention": body.d7_prevention,
        "d8_closure": "Pending — awaiting D6 validation completion",
        "submitted_by": body.submitted_by,
        "submitted_at": datetime.utcnow().isoformat(),
        "status": "IN_PROGRESS",
    }
    state.eight_d_reports[exception_id] = report
    db.persist_8d_report(report)

    exc["eight_d_report"] = True
    exc["eight_d_status"] = "IN_PROGRESS"

    return _envelope(report)


@router.get("/{exception_id}/8d-report")
def get_8d_report(exception_id: str):
    report = state.eight_d_reports.get(exception_id)
    if not report:
        raise HTTPException(status_code=404, detail="8D report not found for this exception")
    return _envelope(report)

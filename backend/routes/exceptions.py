from datetime import datetime
from fastapi import APIRouter, HTTPException
from models import ExceptionResolveRequest
import state

router = APIRouter(prefix="/exceptions", tags=["exceptions"])


@router.get("")
def list_exceptions(severity: str = None, status: str = None):
    result = list(state.exceptions.values())
    if severity:
        result = [e for e in result if e.get("severity") == severity.upper()]
    if status:
        result = [e for e in result if e.get("status") == status.upper()]
    return result


@router.get("/{exception_id}")
def get_exception(exception_id: str):
    exc = state.exceptions.get(exception_id)
    if not exc:
        raise HTTPException(status_code=404, detail="Exception not found")
    return exc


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

    return {
        "exception_id": exception_id,
        "status": "RESOLVED",
        "resolved_by": body.resolved_by,
        "resolved_at": now,
    }

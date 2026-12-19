from fastapi import APIRouter
import state

router = APIRouter(prefix="/api/v1/security", tags=["security"])


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


@router.get("/events")
def list_security_events(limit: int = 100):
    """Return recent security events (auth failures, injection attempts, rate abuse)."""
    events = state.security_events[-limit:][::-1]
    counts = {}
    for e in state.security_events:
        counts[e["type"]] = counts.get(e["type"], 0) + 1
    return _envelope(events, {
        "total": len(state.security_events),
        "counts_by_type": counts,
        "has_active_threats": any(e["type"] in ("INJECTION_ATTEMPT", "RATE_ABUSE") for e in state.security_events[-20:]),
    })


@router.delete("/events")
def clear_security_events():
    """Clear all security events (admin use)."""
    state.security_events.clear()
    state._rate_window.clear()
    return _envelope({"cleared": True})

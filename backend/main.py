import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
import structlog

from config import settings
from routes.orders import router as orders_router
from routes.lots import router as lots_router
from routes.ai import router as ai_router
from routes.exceptions import router as exceptions_router
from routes.products import router as products_router
from routes.customers import router as customers_router
from routes.mcp import router as mcp_router
from routes.line_webhook import router as line_router
from routes.payment import router as payment_router
from routes.invoices import router as invoices_router
from routes.reports import router as reports_router
from routes.suppliers import router as suppliers_router
from routes.security import router as security_router
import state
import database as db

log = structlog.get_logger()


_startup_error: str | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _startup_error
    # --- Startup: init DB, load persisted state ---
    try:
        db.init_db()
        persisted = db.load_all()
    except Exception as exc:
        _startup_error = f"DB init failed: {exc}"
        log.error("startup_db_error", error=str(exc))
        # Fall through — serve from seed data in memory
        persisted = {"orders": {}, "lots": {}, "exceptions": {}, "ai_logs": [], "customers": {}, "invoices": {}, "eight_d_reports": {}}
    if persisted["orders"]:
        state.orders.update(persisted["orders"])
    if persisted["lots"]:
        # Merge: DB lots override seed lots; keep seed lots not yet in DB
        for lid, lot in persisted["lots"].items():
            state.lots[lid] = lot
    if persisted["exceptions"]:
        state.exceptions.update(persisted["exceptions"])
    if persisted["ai_logs"]:
        state.ai_logs.extend(persisted["ai_logs"])
    # Restore persisted customer data (LINE IDs + passwords override seed defaults)
    for cid, cdata in persisted.get("customers", {}).items():
        if cid in state.customers:
            state.customers[cid]["line_user_id"] = cdata.get("line_user_id")
            if cdata.get("password"):
                state.customers[cid]["password"] = cdata["password"]
        else:
            state.customers[cid] = dict(cdata)
    # Persist seed customers that aren't in DB yet
    for customer in state.customers.values():
        db.persist_customer(customer)
    # Load invoices
    for iid, inv in persisted.get("invoices", {}).items():
        state.invoices[iid] = inv
    inv_max = 0
    for iid in state.invoices:
        try:
            inv_max = max(inv_max, int(iid.split("-")[-1]))
        except (ValueError, IndexError):
            pass
    if inv_max + 1 > state._invoice_counter:
        state._invoice_counter = inv_max + 1
    # Load 8D reports
    for eid, report in persisted.get("eight_d_reports", {}).items():
        state.eight_d_reports[eid] = report
        if eid in state.exceptions:
            state.exceptions[eid]["eight_d_report"] = True
            state.exceptions[eid]["eight_d_status"] = report.get("status")
    # Restore sequence counters so IDs don't collide
    oc, ec = db.max_counters(state.orders, state.exceptions)
    if oc > state._order_counter:
        state._order_counter = oc
    if ec > state._exception_counter:
        state._exception_counter = ec
    # Persist seed lots that aren't in DB yet
    for lot in state.lots.values():
        db.persist_lot(lot)
    # Auto-seed demo orders and exceptions if DB is sparse (fresh deploy)
    if len(state.orders) < 8:
        for oid, order in state._SEED_ORDERS.items():
            if oid not in state.orders:
                state.orders[oid] = order
                db.persist_order(order)
    if len(state.exceptions) < 4:
        for eid, exc in state._SEED_EXCEPTIONS.items():
            if eid not in state.exceptions:
                state.exceptions[eid] = exc
                db.persist_exception(exc)
    # Recompute counters after seeding
    oc, ec = db.max_counters(state.orders, state.exceptions)
    if oc > state._order_counter:
        state._order_counter = oc
    if ec > state._exception_counter:
        state._exception_counter = ec
    log.info("startup_complete", orders=len(state.orders), lots=len(state.lots), exceptions=len(state.exceptions), startup_error=_startup_error)
    yield
    # Shutdown: nothing needed — write-through means DB is already up to date


app = FastAPI(
    title="AgriSync API",
    description="農產品批發採購與庫存管理系統 — Demo Backend (SD-C14-SDD v1.4)",
    version="1.2.0",
    lifespan=lifespan,
)

_ALLOWED_ORIGINS = [
    settings.FRONTEND_URL,
    "https://bessbear.com",
    "https://www.bessbear.com",
    "https://agrisync.bessbear.com",
    "https://agrisync-web.vercel.app",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key"],
    allow_credentials=False,
)


_SQL_PATTERNS = ("union select", "drop table", "<script", "../", "etc/passwd", "cmd.exe")


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")


def _record_security_event(event_type: str, ip: str, path: str, method: str, status: int, detail: str):
    from datetime import datetime
    evt = {
        "id": f"SEC-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}",
        "type": event_type,
        "ip": ip,
        "path": path,
        "method": method,
        "status_code": status,
        "detail": detail,
        "created_at": datetime.utcnow().isoformat(),
    }
    state.security_events.append(evt)
    if len(state.security_events) > 500:
        state.security_events[:] = state.security_events[-500:]
    log.warning("security_event", type=event_type, ip=ip, path=path, detail=detail)


@app.middleware("http")
async def api_key_auth(request: Request, call_next):
    """Reject requests missing X-API-Key when API_KEY is configured."""
    if settings.API_KEY:
        skip_paths = {"/health", "/", "/docs", "/openapi.json", "/redoc", "/webhook/line"}
        if request.method != "OPTIONS" and request.url.path not in skip_paths:
            key = request.headers.get("X-API-Key", "")
            if key != settings.API_KEY:
                ip = _get_client_ip(request)
                _record_security_event("AUTH_FAIL", ip, request.url.path, request.method, 401,
                                       "Invalid or missing API key")
                from fastapi.responses import JSONResponse
                return JSONResponse(status_code=401, content={"detail": "Invalid or missing API key"})
    return await call_next(request)


@app.middleware("http")
async def security_scan(request: Request, call_next):
    """Detect suspicious request patterns and rate abuse."""
    ip = _get_client_ip(request)
    path = request.url.path
    query = str(request.url.query).lower()
    now = time.time()

    # Detect SQL injection / path traversal patterns in URL
    combined = (path + "?" + query).lower()
    for pat in _SQL_PATTERNS:
        if pat in combined:
            _record_security_event("INJECTION_ATTEMPT", ip, path, request.method, 400,
                                   f"Suspicious pattern: {pat!r}")
            break

    # Rate limiting: >60 requests/minute from same IP triggers an event
    window = state._rate_window.setdefault(ip, [])
    window[:] = [t for t in window if now - t < 60]
    window.append(now)
    if len(window) > 60:
        _record_security_event("RATE_ABUSE", ip, path, request.method, 429,
                               f"{len(window)} requests in last 60 s")

    # Prune rate window dict when it grows large
    if len(state._rate_window) > 1000:
        cutoff = now - 60
        for k in list(state._rate_window):
            state._rate_window[k] = [t for t in state._rate_window[k] if t > cutoff]
            if not state._rate_window[k]:
                del state._rate_window[k]

    return await call_next(request)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    duration_ms = int((time.time() - start) * 1000)
    is_mutating = request.method in ("POST", "PUT", "PATCH", "DELETE")
    is_slow = duration_ms > 500
    is_error = response.status_code >= 400
    if is_mutating or is_slow or is_error:
        log.info("request", status=response.status_code, method=request.method,
                 path=request.url.path, ms=duration_ms)
    return response


app.include_router(orders_router)
app.include_router(lots_router)
app.include_router(ai_router)
app.include_router(exceptions_router)
app.include_router(products_router)
app.include_router(customers_router)
app.include_router(mcp_router)
app.include_router(line_router)
app.include_router(payment_router)
app.include_router(invoices_router)
app.include_router(reports_router)
app.include_router(suppliers_router)
app.include_router(security_router)


@app.get("/auth/validate")
def auth_validate():
    """Protected endpoint — used by the login page to verify the API key."""
    return {"valid": True, "service": "AgriSync Demo API"}


@app.get("/health")
def health():
    open_p0 = sum(
        1 for e in state.exceptions.values()
        if e.get("severity") == "P0" and e.get("status") == "OPEN"
    )
    return {
        "status": "ok",
        "service": "AgriSync Demo API",
        "version": "1.2.0",
        "ai_configured": bool(settings.ANTHROPIC_API_KEY),
        "stats": {
            "orders": len(state.orders),
            "lots": len(state.lots),
            "open_exceptions": sum(1 for e in state.exceptions.values() if e["status"] == "OPEN"),
            "open_p0_alarms": open_p0,
        },
    }


@app.get("/db/status")
def db_status():
    return db.db_stats()


@app.get("/")
def root():
    return {
        "service": "AgriSync Demo API",
        "docs": "/docs",
        "health": "/health",
        "endpoints": {
            "orders": "POST /api/v1/orders  GET /api/v1/orders  GET /api/v1/orders/{id}  PATCH /api/v1/orders/{id}/status",
            "lots": "POST /api/v1/lots/{id}/quality-checks  GET /api/v1/lots/{id}  GET /api/v1/lots",
            "ai": "POST /api/v1/ai/parse-line  POST /api/v1/ai/draft-notification  GET /api/v1/ai/logs  POST /api/v1/ai/query",
            "exceptions": "GET /api/v1/exceptions  GET /api/v1/exceptions/{id}  POST /api/v1/exceptions/{id}/resolve",
            "products": "GET /api/v1/products  GET /api/v1/products/{code}/bom  GET /api/v1/products/suppliers/scores",
            "mcp": "GET /mcp/tools/list  POST /mcp/tools/call  GET /mcp/resources",
            "line": "POST /webhook/line  (LINE Messaging API webhook — no auth required)",
            "payment": "POST /api/v1/payment/line-pay/request  GET /api/v1/payment/line-pay/confirm",
        },
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)

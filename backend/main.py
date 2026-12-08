import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from routes.orders import router as orders_router
from routes.lots import router as lots_router
from routes.ai import router as ai_router
from routes.exceptions import router as exceptions_router

load_dotenv()

app = FastAPI(
    title="AgriSync API",
    description="農產品批發採購與庫存管理系統 — Demo Backend (SD-C14-SDD v1.0)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(orders_router)
app.include_router(lots_router)
app.include_router(ai_router)
app.include_router(exceptions_router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "AgriSync Demo API", "version": "1.0.0"}


@app.get("/")
def root():
    return {
        "service": "AgriSync Demo API",
        "docs": "/docs",
        "health": "/health",
        "endpoints": {
            "orders": "POST /orders  GET /orders  GET /orders/{id}  PATCH /orders/{id}/status",
            "lots": "POST /lots/{id}/quality-checks  GET /lots/{id}  GET /lots",
            "ai": "POST /ai/parse-line  POST /ai/draft-notification  GET /ai/logs",
            "exceptions": "GET /exceptions  GET /exceptions/{id}  POST /exceptions/{id}/resolve",
        },
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)

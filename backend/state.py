from datetime import datetime

# In-memory state simulating PostgreSQL + Redis for demo purposes

customers = {
    "C-001": {
        "id": "C-001",
        "name": "全聯福利中心",
        "credit_limit": 500000,
        "credit_used": 120000,
        "status": "active",
    },
    "C-002": {
        "id": "C-002",
        "name": "家樂福量販",
        "credit_limit": 800000,
        "credit_used": 50000,
        "status": "active",
    },
}

products = {
    "LA1": {
        "code": "LA1",
        "name": "美生菜",
        "unit": "kg",
        "current_price": 45.0,
        "version": 3,
        "status": "active",
    },
    "LD1": {
        "code": "LD1",
        "name": "大白菜",
        "unit": "kg",
        "current_price": 28.0,
        "version": 2,
        "status": "active",
    },
}

lots = {
    "L-2026-1207-001": {
        "id": "L-2026-1207-001",
        "product_code": "LA1",
        "weight_kg": 500.0,
        "status": "available",
        "pesticide_ppm": None,
        "created_at": "2026-12-07T08:00:00",
    },
    "L-2026-1207-002": {
        "id": "L-2026-1207-002",
        "product_code": "LD1",
        "weight_kg": 300.0,
        "status": "available",
        "pesticide_ppm": None,
        "created_at": "2026-12-07T09:00:00",
    },
}

orders: dict = {}
exceptions: dict = {}
ai_logs: list = []
eight_d_reports: dict = {}  # exception_id -> 8D report

# Redis dedup cache: sha256_hash -> order_id, TTL 60s simulated via timestamp
dedup_cache: dict = {}  # hash -> {"order_id": str, "created_at": datetime}

# BOM: product_code -> list of {component_code, quantity_kg, unit}
product_bom: dict = {
    "BOX-VEG-01": [
        {"component_code": "LA1", "quantity_kg": 0.5, "unit": "kg"},
        {"component_code": "LD1", "quantity_kg": 0.5, "unit": "kg"},
    ]
}

# SQM: supplier_id -> scorecard
supplier_scores: dict = {
    "F-001": {
        "supplier_id": "F-001",
        "name": "台中有機農場",
        "qc_pass_rate": 0.98,
        "mrl_compliance_rate": 1.0,
        "delivery_accuracy": 0.95,
        "total_lots": 52,
        "quarantined_lots": 1,
        "last_updated": "2026-12-07T00:00:00",
    },
    "F-002": {
        "supplier_id": "F-002",
        "name": "彰化生鮮農業",
        "qc_pass_rate": 0.94,
        "mrl_compliance_rate": 0.97,
        "delivery_accuracy": 0.91,
        "total_lots": 38,
        "quarantined_lots": 2,
        "last_updated": "2026-12-07T00:00:00",
    },
}

_order_counter = 1
_exception_counter = 1


def next_order_id() -> str:
    global _order_counter
    oid = f"ORD-{datetime.now().strftime('%Y%m%d')}-{_order_counter:04d}"
    _order_counter += 1
    return oid


def next_exception_id(severity: str = "P0") -> str:
    global _exception_counter
    date_str = datetime.now().strftime('%Y%m%d')
    eid = f"EX-{date_str}-{severity}-{_exception_counter:03d}"
    _exception_counter += 1
    return eid

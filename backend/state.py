from datetime import datetime

# In-memory state simulating PostgreSQL + Redis for demo purposes

customers = {
    "C-001": {
        "id": "C-001",
        "name": "全聯福利中心",
        "credit_limit": 500000,
        "credit_used": 120000,
        "status": "active",
        "line_user_id": "Ua1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6",
        "password": "agrisync2026",
    },
    "C-002": {
        "id": "C-002",
        "name": "家樂福量販",
        "credit_limit": 800000,
        "credit_used": 50000,
        "status": "active",
        "line_user_id": "Ub2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7",
        "password": "agrisync2026",
    },
    "C-003": {
        "id": "C-003",
        "name": "頂好超市",
        "credit_limit": 300000,
        "credit_used": 80000,
        "status": "active",
        "line_user_id": "Uc3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8",
        "password": "agrisync2026",
    },
    "C-004": {
        "id": "C-004",
        "name": "大潤發量販",
        "credit_limit": 600000,
        "credit_used": 95000,
        "status": "active",
        "line_user_id": "Ud4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9",
        "password": "agrisync2026",
    },
    "C-005": {
        "id": "C-005",
        "name": "愛買量販",
        "credit_limit": 400000,
        "credit_used": 30000,
        "status": "active",
        "line_user_id": None,
        "password": "agrisync2026",
    },
    "C-006": {
        "id": "C-006",
        "name": "美聯社超市",
        "credit_limit": 250000,
        "credit_used": 60000,
        "status": "active",
        "line_user_id": None,
        "password": "agrisync2026",
    },
    "C-007": {
        "id": "C-007",
        "name": "松青超市",
        "credit_limit": 200000,
        "credit_used": 10000,
        "status": "inactive",
        "line_user_id": None,
        "password": "agrisync2026",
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
    "LB1": {
        "code": "LB1",
        "name": "青花菜",
        "unit": "kg",
        "current_price": 55.0,
        "version": 1,
        "status": "active",
    },
}

lots = {
    "L-2026-1201-001": {
        "id": "L-2026-1201-001",
        "product_code": "LA1",
        "weight_kg": 500.0,
        "status": "qc_passed",
        "pesticide_ppm": 0.18,
        "supplier_id": "F-001",
        "created_at": "2026-12-01T08:00:00",
    },
    "L-2026-1201-002": {
        "id": "L-2026-1201-002",
        "product_code": "LD1",
        "weight_kg": 320.0,
        "status": "qc_passed",
        "pesticide_ppm": 0.09,
        "supplier_id": "F-002",
        "created_at": "2026-12-01T09:30:00",
    },
    "L-2026-1202-001": {
        "id": "L-2026-1202-001",
        "product_code": "LA1",
        "weight_kg": 450.0,
        "status": "available",
        "pesticide_ppm": 0.22,
        "supplier_id": "F-001",
        "created_at": "2026-12-02T07:45:00",
    },
    "L-2026-1202-002": {
        "id": "L-2026-1202-002",
        "product_code": "LB1",
        "weight_kg": 180.0,
        "status": "available",
        "pesticide_ppm": 0.31,
        "supplier_id": "F-002",
        "created_at": "2026-12-02T10:00:00",
    },
    "L-2026-1203-001": {
        "id": "L-2026-1203-001",
        "product_code": "LA1",
        "weight_kg": 200.0,
        "status": "QUARANTINED",
        "pesticide_ppm": 0.82,
        "supplier_id": "F-002",
        "created_at": "2026-12-03T08:00:00",
    },
    "L-2026-1204-001": {
        "id": "L-2026-1204-001",
        "product_code": "LA1",
        "weight_kg": 600.0,
        "status": "available",
        "pesticide_ppm": 0.15,
        "supplier_id": "F-001",
        "created_at": "2026-12-04T08:00:00",
    },
    "L-2026-1204-002": {
        "id": "L-2026-1204-002",
        "product_code": "LD1",
        "weight_kg": 350.0,
        "status": "pending_qc",
        "pesticide_ppm": None,
        "supplier_id": "F-001",
        "created_at": "2026-12-04T11:00:00",
    },
    "L-2026-1205-001": {
        "id": "L-2026-1205-001",
        "product_code": "LB1",
        "weight_kg": 240.0,
        "status": "qc_passed",
        "pesticide_ppm": 0.27,
        "supplier_id": "F-002",
        "created_at": "2026-12-05T09:00:00",
    },
    "L-2026-1205-002": {
        "id": "L-2026-1205-002",
        "product_code": "LA1",
        "weight_kg": 380.0,
        "status": "available",
        "pesticide_ppm": 0.19,
        "supplier_id": "F-001",
        "created_at": "2026-12-05T14:00:00",
    },
    "L-2026-1206-001": {
        "id": "L-2026-1206-001",
        "product_code": "LD1",
        "weight_kg": 290.0,
        "status": "pending_qc",
        "pesticide_ppm": None,
        "supplier_id": "F-002",
        "created_at": "2026-12-06T08:30:00",
    },
    "L-2026-1207-001": {
        "id": "L-2026-1207-001",
        "product_code": "LA1",
        "weight_kg": 500.0,
        "status": "available",
        "pesticide_ppm": None,
        "supplier_id": "F-001",
        "created_at": "2026-12-07T08:00:00",
    },
    "L-2026-1207-002": {
        "id": "L-2026-1207-002",
        "product_code": "LD1",
        "weight_kg": 300.0,
        "status": "available",
        "pesticide_ppm": None,
        "supplier_id": "F-002",
        "created_at": "2026-12-07T09:00:00",
    },
}

# Demo seed orders — loaded on startup if DB is empty
_SEED_ORDERS = {
    "ORD-20261201-0001": {
        "id": "ORD-20261201-0001",
        "customer_id": "C-001",
        "product_code": "LA1",
        "quantity_kg": 100.0,
        "unit_price": 45.0,
        "total_amount": 4500.0,
        "delivery_date": "2026-12-16",
        "status": "SHIPPED",
        "dedup_hash": None,
        "ai_confidence": 0.94,
        "price_locked": True,
        "price_locked_at": "2026-12-01T10:05:00",
        "line_message_raw": "明天要100kg美生菜，12月16日交貨",
        "status_history": [],
        "created_at": "2026-12-01T10:00:00",
        "updated_at": "2026-12-02T14:00:00",
    },
    "ORD-20261201-0002": {
        "id": "ORD-20261201-0002",
        "customer_id": "C-002",
        "product_code": "LD1",
        "quantity_kg": 200.0,
        "unit_price": 28.0,
        "total_amount": 5600.0,
        "delivery_date": "2026-12-17",
        "status": "INVOICED",
        "dedup_hash": None,
        "ai_confidence": 0.97,
        "price_locked": True,
        "price_locked_at": "2026-12-01T14:05:00",
        "line_message_raw": "需要200公斤大白菜，12/17送到",
        "status_history": [],
        "created_at": "2026-12-01T14:00:00",
        "updated_at": "2026-12-03T09:00:00",
    },
    "ORD-20261202-0001": {
        "id": "ORD-20261202-0001",
        "customer_id": "C-001",
        "product_code": "LA1",
        "quantity_kg": 150.0,
        "unit_price": 45.0,
        "total_amount": 6750.0,
        "delivery_date": "2026-12-18",
        "status": "CONFIRMED",
        "dedup_hash": None,
        "ai_confidence": 0.91,
        "price_locked": True,
        "price_locked_at": "2026-12-02T09:05:00",
        "line_message_raw": None,
        "status_history": [],
        "created_at": "2026-12-02T09:00:00",
        "updated_at": "2026-12-02T09:05:00",
    },
    "ORD-20261202-0002": {
        "id": "ORD-20261202-0002",
        "customer_id": "C-003",
        "product_code": "LB1",
        "quantity_kg": 80.0,
        "unit_price": 55.0,
        "total_amount": 4400.0,
        "delivery_date": "2026-12-19",
        "status": "PICKED",
        "dedup_hash": None,
        "ai_confidence": None,
        "price_locked": True,
        "price_locked_at": "2026-12-02T15:05:00",
        "line_message_raw": None,
        "status_history": [],
        "created_at": "2026-12-02T15:00:00",
        "updated_at": "2026-12-04T10:00:00",
    },
    "ORD-20261203-0001": {
        "id": "ORD-20261203-0001",
        "customer_id": "C-002",
        "product_code": "LA1",
        "quantity_kg": 120.0,
        "unit_price": 45.0,
        "total_amount": 5400.0,
        "delivery_date": "2026-12-20",
        "status": "CANCELLED",
        "dedup_hash": None,
        "ai_confidence": 0.88,
        "price_locked": False,
        "price_locked_at": None,
        "line_message_raw": "12/20要120kg美生菜",
        "status_history": [],
        "created_at": "2026-12-03T08:00:00",
        "updated_at": "2026-12-03T09:00:00",
    },
    "ORD-20261204-0001": {
        "id": "ORD-20261204-0001",
        "customer_id": "C-001",
        "product_code": "LD1",
        "quantity_kg": 250.0,
        "unit_price": 28.0,
        "total_amount": 7000.0,
        "delivery_date": "2026-12-21",
        "status": "CONFIRMED",
        "dedup_hash": None,
        "ai_confidence": 0.95,
        "price_locked": True,
        "price_locked_at": "2026-12-04T11:05:00",
        "line_message_raw": "要250公斤大白菜，21號交貨",
        "status_history": [],
        "created_at": "2026-12-04T11:00:00",
        "updated_at": "2026-12-04T11:05:00",
    },
    "ORD-20261204-0002": {
        "id": "ORD-20261204-0002",
        "customer_id": "C-003",
        "product_code": "LA1",
        "quantity_kg": 90.0,
        "unit_price": 45.0,
        "total_amount": 4050.0,
        "delivery_date": "2026-12-22",
        "status": "DRAFT",
        "dedup_hash": None,
        "ai_confidence": 0.72,
        "price_locked": False,
        "price_locked_at": None,
        "line_message_raw": "下週三要些美生菜",
        "status_history": [],
        "created_at": "2026-12-04T16:00:00",
        "updated_at": "2026-12-04T16:00:00",
    },
    "ORD-20261205-0001": {
        "id": "ORD-20261205-0001",
        "customer_id": "C-002",
        "product_code": "LB1",
        "quantity_kg": 60.0,
        "unit_price": 55.0,
        "total_amount": 3300.0,
        "delivery_date": "2026-12-23",
        "status": "SHIPPED",
        "dedup_hash": None,
        "ai_confidence": None,
        "price_locked": True,
        "price_locked_at": "2026-12-05T09:05:00",
        "line_message_raw": None,
        "status_history": [],
        "created_at": "2026-12-05T09:00:00",
        "updated_at": "2026-12-06T08:00:00",
    },
    "ORD-20261205-0002": {
        "id": "ORD-20261205-0002",
        "customer_id": "C-001",
        "product_code": "LA1",
        "quantity_kg": 180.0,
        "unit_price": 45.0,
        "total_amount": 8100.0,
        "delivery_date": "2026-12-24",
        "status": "CONFIRMED",
        "dedup_hash": None,
        "ai_confidence": 0.96,
        "price_locked": True,
        "price_locked_at": "2026-12-05T13:05:00",
        "line_message_raw": "平安夜前要180kg美生菜",
        "status_history": [],
        "created_at": "2026-12-05T13:00:00",
        "updated_at": "2026-12-05T13:05:00",
    },
    "ORD-20261206-0001": {
        "id": "ORD-20261206-0001",
        "customer_id": "C-003",
        "product_code": "LD1",
        "quantity_kg": 140.0,
        "unit_price": 28.0,
        "total_amount": 3920.0,
        "delivery_date": "2026-12-25",
        "status": "DRAFT",
        "dedup_hash": None,
        "ai_confidence": 0.83,
        "price_locked": False,
        "price_locked_at": None,
        "line_message_raw": "聖誕節要140公斤大白菜",
        "status_history": [],
        "created_at": "2026-12-06T10:00:00",
        "updated_at": "2026-12-06T10:00:00",
    },
    "ORD-20261207-0001": {
        "id": "ORD-20261207-0001",
        "customer_id": "C-002",
        "product_code": "LA1",
        "quantity_kg": 200.0,
        "unit_price": 45.0,
        "total_amount": 9000.0,
        "delivery_date": "2026-12-26",
        "status": "CONFIRMED",
        "dedup_hash": None,
        "ai_confidence": 0.93,
        "price_locked": True,
        "price_locked_at": "2026-12-07T09:05:00",
        "line_message_raw": "要200公斤美生菜，26號送到",
        "status_history": [],
        "created_at": "2026-12-07T09:00:00",
        "updated_at": "2026-12-07T09:05:00",
    },
    "ORD-20261207-0002": {
        "id": "ORD-20261207-0002",
        "customer_id": "C-001",
        "product_code": "LB1",
        "quantity_kg": 100.0,
        "unit_price": 55.0,
        "total_amount": 5500.0,
        "delivery_date": "2026-12-27",
        "status": "DRAFT",
        "dedup_hash": None,
        "ai_confidence": 0.78,
        "price_locked": False,
        "price_locked_at": None,
        "line_message_raw": "下週四要100kg青花菜",
        "status_history": [],
        "created_at": "2026-12-07T14:00:00",
        "updated_at": "2026-12-07T14:00:00",
    },
}

# Demo seed exceptions — loaded on startup if DB is empty
_SEED_EXCEPTIONS = {
    "EX-20261203-P0-001": {
        "id": "EX-20261203-P0-001",
        "code": "EX-WH-002",
        "severity": "P0",
        "status": "RESOLVED",
        "description": "批次 L-2026-1203-001 農藥殘留 0.82 ppm 超過硬性限制 0.5 ppm，批次立即隔離。",
        "lot_id": "L-2026-1203-001",
        "affected_orders": ["ORD-20261203-0001"],
        "sla_deadline": "2026-12-03T08:15:00",
        "resolved_by": "admin",
        "resolved_at": "2026-12-03T08:12:00",
        "resolution_note": "批次 L-2026-1203-001 已全數銷毀並回報供應商 F-002，改由 L-2026-1204-001 補貨。",
        "created_at": "2026-12-03T08:00:00",
    },
    "EX-20261204-P1-001": {
        "id": "EX-20261204-P1-001",
        "code": "EX-OD-001",
        "severity": "P1",
        "status": "RESOLVED",
        "description": "60 秒內偵測到重複提交訂單，客戶 C-002 商品 LA1 數量 120kg 交貨日 2026-12-20。",
        "lot_id": None,
        "affected_orders": ["ORD-20261203-0001"],
        "sla_deadline": "2026-12-04T10:15:00",
        "resolved_by": "admin",
        "resolved_at": "2026-12-04T10:08:00",
        "resolution_note": "確認為客戶重複提交，原訂單保留，重複請求已攔截。",
        "created_at": "2026-12-04T10:00:00",
    },
    "EX-20261205-P2-001": {
        "id": "EX-20261205-P2-001",
        "code": "EX-QC-003",
        "severity": "P2",
        "status": "RESOLVED",
        "description": "批次 L-2026-1205-001 抽樣不良率 6.5%，超過警戒門檻 5%。",
        "lot_id": "L-2026-1205-001",
        "affected_orders": [],
        "sla_deadline": "2026-12-05T10:00:00",
        "resolved_by": "qc_team",
        "resolved_at": "2026-12-05T09:45:00",
        "resolution_note": "擴大抽樣後確認整體品質合格，批次狀態更新為 qc_passed。",
        "created_at": "2026-12-05T09:00:00",
    },
    "EX-20261206-P1-001": {
        "id": "EX-20261206-P1-001",
        "code": "EX-CR-001",
        "severity": "P1",
        "status": "OPEN",
        "description": "客戶 C-002 授信使用率達 92%，超過 90% 警戒值，新訂單需人工授權。",
        "lot_id": None,
        "affected_orders": ["ORD-20261207-0001"],
        "sla_deadline": "2026-12-15T12:00:00",
        "resolved_by": None,
        "resolved_at": None,
        "resolution_note": None,
        "created_at": "2026-12-06T14:00:00",
    },
    "EX-20261207-P2-001": {
        "id": "EX-20261207-P2-001",
        "code": "EX-INV-002",
        "severity": "P2",
        "status": "OPEN",
        "description": "批次 L-2026-1204-002 入庫後超過 48 小時尚未完成 QC 檢驗。",
        "lot_id": "L-2026-1204-002",
        "affected_orders": [],
        "sla_deadline": "2026-12-15T16:00:00",
        "resolved_by": None,
        "resolved_at": None,
        "resolution_note": None,
        "created_at": "2026-12-07T11:00:00",
    },
    "EX-20261207-P3-001": {
        "id": "EX-20261207-P3-001",
        "code": "EX-SYS-001",
        "severity": "P3",
        "status": "OPEN",
        "description": "AI 解析模組回應時間超過 3 秒，低於 SLA 要求 1 秒。",
        "lot_id": None,
        "affected_orders": [],
        "sla_deadline": "2026-12-16T08:00:00",
        "resolved_by": None,
        "resolved_at": None,
        "resolution_note": None,
        "created_at": "2026-12-07T16:00:00",
    },
}

orders: dict = {}
exceptions: dict = {}
ai_logs: list = []
eight_d_reports: dict = {}  # exception_id -> 8D report
invoices: dict = {}         # invoice_id -> invoice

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
        "line_user_id": None,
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
        "line_user_id": None,
    },
}

# LINE user IDs that messaged the OA but aren't bound to any customer yet
unbound_line_ids: list = []  # [{"line_user_id": str, "seen_at": str, "last_message": str}]

# LINE order retry tracker: line_user_id -> {"count": int, "last_at": str}
line_order_attempts: dict = {}

# LINE guided ordering sessions: line_user_id -> {product_code, quantity_kg, delivery_date, step, attempt, started_at}
line_order_sessions: dict = {}

# Security event log: list of {id, type, ip, path, method, status_code, detail, created_at}
customer_sessions: list = []
security_events: list = []
# Rate-limit window: ip -> [timestamps of requests in last 60 s]
_rate_window: dict = {}

_order_counter = 1
_exception_counter = 1
_invoice_counter = 1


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


def next_invoice_id() -> str:
    global _invoice_counter
    iid = f"INV-{datetime.now().strftime('%Y%m%d')}-{_invoice_counter:04d}"
    _invoice_counter += 1
    return iid

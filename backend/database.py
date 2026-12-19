"""
AgriSync SQLite persistence layer.

Architecture: state.py dicts remain the in-memory read layer (fast);
this module is the write-through persistence layer.

  Startup  → init_db() creates tables, load_all() populates state dicts.
  Mutation → persist_*() saves individual records immediately.
  Shutdown → nothing needed (already written through).
"""

import json
import os
from datetime import datetime
from pathlib import Path

from sqlalchemy import (
    create_engine, text,
    Column, String, Float, Boolean, Text,
    Table, MetaData,
)

# ── Database location ──────────────────────────────────────────────────────────
DB_PATH = Path(os.environ.get("AGRISYNC_DB_PATH", "./agrisync.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False, future=True)
metadata = MetaData()

# ── Table definitions ─────────────────────────────────────────────────────────

orders_table = Table(
    "orders", metadata,
    Column("id",               String(50),  primary_key=True),
    Column("customer_id",      String(20),  nullable=False),
    Column("product_code",     String(20),  nullable=False),
    Column("quantity_kg",      Float,       nullable=False),
    Column("unit_price",       Float,       nullable=False),
    Column("total_amount",     Float,       nullable=False),
    Column("delivery_date",    String(20),  nullable=False),
    Column("status",           String(30),  nullable=False),
    Column("dedup_hash",       String(64)),
    Column("ai_confidence",    Float),
    Column("price_locked",     Boolean,     default=False),
    Column("price_locked_at",  String(30)),
    Column("line_message_raw", Text),
    Column("status_history",   Text),       # JSON array
    Column("created_at",       String(30),  nullable=False),
    Column("updated_at",       String(30),  nullable=False),
)

lots_table = Table(
    "lots", metadata,
    Column("id",           String(50), primary_key=True),
    Column("product_code", String(20), nullable=False),
    Column("weight_kg",    Float,      nullable=False),
    Column("status",       String(30), nullable=False),
    Column("pesticide_ppm",Float),
    Column("supplier_id",  String(20)),
    Column("created_at",   String(30), nullable=False),
)

exceptions_table = Table(
    "exceptions", metadata,
    Column("id",              String(60), primary_key=True),
    Column("code",            String(30), nullable=False),
    Column("severity",        String(5),  nullable=False),
    Column("status",          String(20), nullable=False),
    Column("description",     Text,       nullable=False),
    Column("lot_id",          String(50)),
    Column("affected_orders", Text),      # JSON array
    Column("sla_deadline",    String(30)),
    Column("resolved_by",     String(50)),
    Column("resolved_at",     String(30)),
    Column("resolution_note", Text),
    Column("created_at",      String(30), nullable=False),
)

ai_logs_table = Table(
    "ai_logs", metadata,
    Column("id",         String(60), primary_key=True),
    Column("type",       String(30), nullable=False),
    Column("payload",    Text,       nullable=False),  # full log entry as JSON
    Column("created_at", String(30), nullable=False),
)

customers_table = Table(
    "customers", metadata,
    Column("id",           String(20),  primary_key=True),
    Column("name",         String(100), nullable=False),
    Column("credit_limit", Float,       nullable=False),
    Column("credit_used",  Float,       nullable=False, default=0),
    Column("status",       String(20),  nullable=False, default="active"),
    Column("line_user_id", String(100)),
    Column("password",     String(200)),
)

invoices_table = Table(
    "invoices", metadata,
    Column("id",             String(60),  primary_key=True),
    Column("order_id",       String(50),  nullable=False),
    Column("customer_id",    String(20),  nullable=False),
    Column("amount",         Float,       nullable=False),
    Column("due_date",       String(20)),
    Column("status",         String(20),  nullable=False),
    Column("paid_at",        String(30)),
    Column("transaction_id", String(100)),
    Column("note",           Text),
    Column("created_at",     String(30),  nullable=False),
)

eight_d_reports_table = Table(
    "eight_d_reports", metadata,
    Column("exception_id",          String(60), primary_key=True),
    Column("report_type",           String(10), nullable=False),
    Column("d1_team",               Text),
    Column("d2_problem",            Text),
    Column("d3_containment",        Text),
    Column("d4_root_cause",         Text),
    Column("d5_corrective_action",  Text),
    Column("d6_validation",         Text),
    Column("d7_prevention",         Text),
    Column("d8_closure",            Text),
    Column("submitted_by",          String(100)),
    Column("submitted_at",          String(30)),
    Column("status",                String(30)),
)


def init_db():
    """Create tables if they don't exist. Safe to call multiple times."""
    metadata.create_all(engine)
    # Migrate: add password column to existing customers table if absent
    with engine.begin() as conn:
        try:
            conn.execute(text("ALTER TABLE customers ADD COLUMN password TEXT"))
        except Exception:
            pass  # column already exists


# ── Load from DB into state dicts ─────────────────────────────────────────────

def load_all() -> dict:
    """Return {orders, lots, exceptions, ai_logs, customers} loaded from SQLite."""
    result: dict = {"orders": {}, "lots": {}, "exceptions": {}, "ai_logs": [], "customers": {}, "invoices": {}, "eight_d_reports": {}}
    with engine.connect() as conn:
        for row in conn.execute(orders_table.select()):
            d = dict(row._mapping)
            d["status_history"] = json.loads(d.get("status_history") or "[]")
            result["orders"][d["id"]] = d

        for row in conn.execute(lots_table.select()):
            result["lots"][row._mapping["id"]] = dict(row._mapping)

        for row in conn.execute(exceptions_table.select()):
            d = dict(row._mapping)
            d["affected_orders"] = json.loads(d.get("affected_orders") or "[]")
            result["exceptions"][d["id"]] = d

        for row in conn.execute(
            ai_logs_table.select().order_by(ai_logs_table.c.created_at)
        ):
            result["ai_logs"].append(json.loads(row._mapping["payload"]))

        for row in conn.execute(customers_table.select()):
            d = dict(row._mapping)
            d.setdefault("password", "")
            result["customers"][d["id"]] = d

        for row in conn.execute(invoices_table.select()):
            result["invoices"][row._mapping["id"]] = dict(row._mapping)

        for row in conn.execute(eight_d_reports_table.select()):
            result["eight_d_reports"][row._mapping["exception_id"]] = dict(row._mapping)

    return result


def max_counters(orders: dict, exceptions: dict) -> tuple[int, int]:
    """Derive order/exception sequence counters from persisted IDs."""
    order_max = 0
    for oid in orders:
        try:
            order_max = max(order_max, int(oid.split("-")[-1]))
        except (ValueError, IndexError):
            pass
    exc_max = 0
    for eid in exceptions:
        try:
            exc_max = max(exc_max, int(eid.split("-")[-1]))
        except (ValueError, IndexError):
            pass
    return order_max + 1, exc_max + 1


# ── Write-through helpers ──────────────────────────────────────────────────────

def _upsert(conn, table, pk_col, row: dict):
    cols = {c.name for c in table.c}
    filtered = {k: v for k, v in row.items() if k in cols}
    exists = conn.execute(
        table.select().where(pk_col == filtered[pk_col.name])
    ).first()
    if exists:
        conn.execute(table.update().where(pk_col == filtered[pk_col.name]).values(**filtered))
    else:
        conn.execute(table.insert().values(**filtered))


def persist_order(order: dict):
    row = dict(order)
    row["status_history"] = json.dumps(row.get("status_history", []))
    with engine.begin() as conn:
        _upsert(conn, orders_table, orders_table.c.id, row)


def persist_lot(lot: dict):
    with engine.begin() as conn:
        _upsert(conn, lots_table, lots_table.c.id, dict(lot))


def persist_exception(exc: dict):
    row = dict(exc)
    row["affected_orders"] = json.dumps(row.get("affected_orders", []))
    with engine.begin() as conn:
        _upsert(conn, exceptions_table, exceptions_table.c.id, row)


def persist_customer(customer: dict):
    row = {k: customer[k] for k in ("id", "name", "credit_limit", "credit_used", "status", "line_user_id", "password")
           if k in customer}
    with engine.begin() as conn:
        _upsert(conn, customers_table, customers_table.c.id, row)


def persist_invoice(invoice: dict):
    with engine.begin() as conn:
        _upsert(conn, invoices_table, invoices_table.c.id, dict(invoice))


def persist_8d_report(report: dict):
    cols = {c.name for c in eight_d_reports_table.c}
    filtered = {k: v for k, v in report.items() if k in cols}
    with engine.begin() as conn:
        _upsert(conn, eight_d_reports_table, eight_d_reports_table.c.exception_id, filtered)


def persist_ai_log(log_entry: dict):
    with engine.begin() as conn:
        conn.execute(ai_logs_table.insert().values(
            id=log_entry["id"],
            type=log_entry["type"],
            payload=json.dumps(log_entry, ensure_ascii=False),
            created_at=log_entry.get("created_at", datetime.utcnow().isoformat()),
        ))


# ── DB status for /db/status endpoint ────────────────────────────────────────

def db_stats() -> dict:
    with engine.connect() as conn:
        def count(table):
            return conn.execute(text(f"SELECT COUNT(*) FROM {table.name}")).scalar()
        size_kb = round(DB_PATH.stat().st_size / 1024, 1) if DB_PATH.exists() else 0
        return {
            "engine": "SQLite",
            "db_path": str(DB_PATH.resolve()),
            "db_size_kb": size_kb,
            "tables": {
                "orders":     count(orders_table),
                "lots":       count(lots_table),
                "exceptions": count(exceptions_table),
                "ai_logs":    count(ai_logs_table),
                "invoices":   count(invoices_table),
            },
        }

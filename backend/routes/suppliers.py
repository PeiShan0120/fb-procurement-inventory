from datetime import datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import state
import database as db

router = APIRouter(prefix="/api/v1/suppliers", tags=["suppliers"])


class SupplierCreate(BaseModel):
    supplier_id: str
    name: str
    qc_pass_rate: float = 1.0
    mrl_compliance_rate: float = 1.0
    delivery_accuracy: float = 1.0


class InboundLotCreate(BaseModel):
    product_code: str
    weight_kg: float
    notes: str | None = None


class SupplierLineUpdate(BaseModel):
    line_user_id: str


class SupplierNotifyCreate(BaseModel):
    notify_type: str  # "food_safety_alert" | "qc_fail"
    lot_id: str | None = None
    notes: str | None = None


class SupplierSendNotify(BaseModel):
    log_id: str


def _envelope(data, meta=None):
    return {"data": data, "error": None, "meta": meta or {}}


@router.get("")
def list_suppliers():
    return _envelope(list(state.supplier_scores.values()), {"total": len(state.supplier_scores)})


@router.post("", status_code=201)
def create_supplier(body: SupplierCreate):
    if body.supplier_id in state.supplier_scores:
        raise HTTPException(status_code=409, detail=f"供應商 {body.supplier_id} 已存在")
    now = datetime.utcnow()
    supplier = {
        "supplier_id": body.supplier_id,
        "name": body.name,
        "qc_pass_rate": body.qc_pass_rate,
        "mrl_compliance_rate": body.mrl_compliance_rate,
        "delivery_accuracy": body.delivery_accuracy,
        "total_lots": 0,
        "quarantined_lots": 0,
        "last_updated": now.isoformat(),
        "line_user_id": None,
    }
    state.supplier_scores[body.supplier_id] = supplier
    return _envelope(supplier)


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


@router.patch("/{supplier_id}/line")
def bind_supplier_line(supplier_id: str, body: SupplierLineUpdate):
    supplier = state.supplier_scores.get(supplier_id)
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")
    state.supplier_scores[supplier_id]["line_user_id"] = body.line_user_id
    return _envelope({"supplier_id": supplier_id, "line_user_id": body.line_user_id, "status": "bound"})


@router.post("/{supplier_id}/draft-notify")
def draft_supplier_notify(supplier_id: str, body: SupplierNotifyCreate):
    supplier = state.supplier_scores.get(supplier_id)
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")

    supplier_name = supplier["name"]
    lot_ref = f"批次 {body.lot_id} " if body.lot_id else ""
    extra = f"\n備註：{body.notes}" if body.notes else ""

    templates = {
        "food_safety_alert": (
            f"【AgriSync 緊急通知 — P0 食安警報】\n{supplier_name} 您好，\n"
            f"{lot_ref}相關批次農藥殘留檢測結果異常，已啟動食安警報程序。\n"
            f"請立即：\n1. 停止同批次商品出貨\n2. 保留相關出貨記錄\n"
            f"3. 於 15 分鐘內聯絡 AgriSync 品管部門說明來源與處置方案\n"
            f"聯絡電話：02-2345-6789{extra}"
        ),
        "qc_fail": (
            f"【AgriSync QC 不合格通知】\n{supplier_name} 您好，\n"
            f"{lot_ref}本次到貨 QC 檢驗未通過，批次已進入隔離狀態。\n"
            f"不合格項目：農藥殘留超標（MRL 超過法定限值）\n"
            f"請配合提供：生產履歷、農藥施用記錄、來源地說明。\n"
            f"請於 24 小時內回覆，逾期將影響 SQM 評分。{extra}"
        ),
    }

    draft_text = templates.get(body.notify_type)
    if not draft_text:
        raise HTTPException(status_code=400, detail=f"Unknown notify_type: {body.notify_type}")

    now = datetime.utcnow()
    log_id = f"AI-SUP-{now.strftime('%Y%m%d%H%M%S%f')}"
    log_entry = {
        "id": log_id,
        "type": "draft_supplier_notify",
        "supplier_id": supplier_id,
        "notify_type": body.notify_type,
        "lot_id": body.lot_id,
        "draft_text": draft_text,
        "created_at": now.isoformat(),
    }
    state.ai_logs.append(log_entry)
    db.persist_ai_log(log_entry)

    return _envelope({
        "log_id": log_id,
        "notify_type": body.notify_type,
        "draft_text": draft_text,
        "ai_guardrail": "DRAFT only — human must approve before sending",
    })


@router.post("/{supplier_id}/send-notify")
async def send_supplier_notify(supplier_id: str, body: SupplierSendNotify):
    supplier = state.supplier_scores.get(supplier_id)
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")

    line_user_id = supplier.get("line_user_id")
    if not line_user_id:
        raise HTTPException(
            status_code=400,
            detail=f"供應商 {supplier_id} 尚未綁定 LINE 帳號，請先在供應商管理頁面完成綁定。",
        )

    log_entry = next((l for l in state.ai_logs if l["id"] == body.log_id), None)
    if not log_entry:
        raise HTTPException(status_code=404, detail="AI log entry not found")
    if log_entry.get("type") != "draft_supplier_notify":
        raise HTTPException(status_code=400, detail="Log entry is not a draft_supplier_notify")

    draft_text = log_entry.get("draft_text", "")
    if not draft_text:
        raise HTTPException(status_code=400, detail="No draft text found in log entry")

    from services.line_notify import push_text
    success = await push_text(line_user_id, draft_text)
    if not success:
        raise HTTPException(status_code=502, detail="LINE 訊息發送失敗，請確認 LINE Channel Access Token 設定。")

    now = datetime.utcnow()
    send_log = {
        "id": f"AI-SUP-SEND-{now.strftime('%Y%m%d%H%M%S%f')}",
        "type": "send_supplier_notify",
        "supplier_id": supplier_id,
        "log_id": body.log_id,
        "line_user_id": line_user_id,
        "draft_text": draft_text,
        "created_at": now.isoformat(),
    }
    state.ai_logs.append(send_log)
    db.persist_ai_log(send_log)

    return _envelope({"sent": True, "supplier_id": supplier_id, "log_id": send_log["id"]})

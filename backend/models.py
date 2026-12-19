from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class OrderCreate(BaseModel):
    customer_id: str
    product_code: str
    quantity_kg: float
    unit_price: float
    delivery_date: str
    line_message_raw: Optional[str] = None
    ai_confidence: Optional[float] = None


class OrderStatusUpdate(BaseModel):
    status: str
    note: Optional[str] = None


class QualityCheckRequest(BaseModel):
    pesticide_ppm: float
    weight_kg: float
    inspector_id: Optional[str] = None


class AIParseRequest(BaseModel):
    raw_message: str
    customer_id: str


class AIDraftRequest(BaseModel):
    order_id: str
    draft_type: str  # "confirmation" | "rejection" | "recall"


class AISendNotificationRequest(BaseModel):
    log_id: str


class ExceptionResolveRequest(BaseModel):
    resolved_by: str
    resolution_note: str


class EightDReportRequest(BaseModel):
    d1_team: str
    d2_problem: str
    d3_containment: str
    d4_root_cause: str
    d5_corrective_action: str
    d6_validation: str
    d7_prevention: str
    submitted_by: str


class MCPToolCallRequest(BaseModel):
    tool_name: str
    arguments: dict


class BOMComponentCreate(BaseModel):
    component_code: str
    quantity_kg: float
    unit: str = "kg"


class SupplierScoreQuery(BaseModel):
    supplier_id: str


class AIQueryRequest(BaseModel):
    question: str
    top_k: Optional[int] = 5


class LineBindRequest(BaseModel):
    line_user_id: str


class CustomerCreate(BaseModel):
    name: str
    credit_limit: float
    credit_used: float = 0.0
    status: str = "active"
    line_user_id: Optional[str] = None
    password: Optional[str] = None


class InvoiceMarkPaid(BaseModel):
    transaction_id: Optional[str] = None
    note: Optional[str] = None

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


class ExceptionResolveRequest(BaseModel):
    resolved_by: str
    resolution_note: str

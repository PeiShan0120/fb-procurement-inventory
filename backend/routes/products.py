from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import state

router = APIRouter(prefix="/api/v1/products", tags=["products"])


class ProductCreate(BaseModel):
    code: str
    name: str
    unit: str = "kg"
    current_price: float
    status: str = "active"


@router.get("")
def list_products():
    return list(state.products.values())


@router.post("", status_code=201)
def create_product(body: ProductCreate):
    code = body.code.strip().upper()
    if code in state.products:
        raise HTTPException(status_code=409, detail=f"商品代碼 {code} 已存在")
    product = {
        "code": code,
        "name": body.name.strip(),
        "unit": body.unit.strip(),
        "current_price": body.current_price,
        "version": 1,
        "status": body.status,
    }
    state.products[code] = product
    return product


@router.get("/inventory")
def get_inventory():
    """Products with their available stock aggregated from lots."""
    stock: dict[str, float] = {}
    for lot in state.lots.values():
        if lot.get("status") in ("available", "qc_passed"):
            pc = lot.get("product_code", "")
            stock[pc] = stock.get(pc, 0.0) + lot.get("weight_kg", 0.0)
    result = []
    for p in state.products.values():
        result.append({**p, "stock_kg": stock.get(p["code"], 0.0)})
    return result


@router.get("/{product_code}")
def get_product(product_code: str):
    product = state.products.get(product_code)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@router.get("/{product_code}/bom")
def get_bom(product_code: str):
    """Bill of Materials — components for a composite product SKU."""
    bom = state.product_bom.get(product_code)
    if bom is None:
        product = state.products.get(product_code)
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        return {
            "product_code": product_code,
            "type": "raw",
            "components": [],
            "note": "Single-ingredient product — no BOM decomposition",
        }
    return {
        "product_code": product_code,
        "type": "composite",
        "components": bom,
    }


@router.get("/suppliers/scores")
def list_supplier_scores():
    """SQM — Supplier Quality Management scorecard for all suppliers."""
    return list(state.supplier_scores.values())


@router.get("/suppliers/{supplier_id}/score")
def get_supplier_score(supplier_id: str):
    score = state.supplier_scores.get(supplier_id)
    if not score:
        raise HTTPException(status_code=404, detail="Supplier score not found")
    return score

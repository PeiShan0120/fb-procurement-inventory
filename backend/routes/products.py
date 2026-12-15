from fastapi import APIRouter, HTTPException
import state

router = APIRouter(prefix="/api/v1/products", tags=["products"])


@router.get("")
def list_products():
    return list(state.products.values())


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
        # Raw single-ingredient product has no BOM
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
    """SQM — Individual supplier quality scorecard."""
    score = state.supplier_scores.get(supplier_id)
    if not score:
        raise HTTPException(status_code=404, detail="Supplier score not found")
    return score

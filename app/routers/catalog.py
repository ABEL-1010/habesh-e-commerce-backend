"""Public storefront catalog — no authentication.

Only active products from active shops are visible. Deactivated products
and shops disappear from here but stay reachable by their owners and in
order history.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.db_models import Product, Tailor
from app.schemas import CatalogPage, CatalogProductOut, Category, ProductOut, ShopSummary

router = APIRouter(prefix=f"{settings.API_PREFIX}/products", tags=["catalog"])


def _to_catalog(product: Product) -> CatalogProductOut:
    return CatalogProductOut(
        **ProductOut.model_validate(product).model_dump(),
        shop=ShopSummary(
            id=product.tailor.id,
            shop_name=product.tailor.shop_name,
            city=product.tailor.city,
            verified=product.tailor.verified,
        ),
    )


@router.get("", response_model=CatalogPage)
def list_products(
    category: Category | None = None,
    tailor_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=50),
    db: Session = Depends(get_db),
):
    query = (
        select(Product)
        .join(Tailor)
        .where(Product.active, Tailor.active)
    )
    if category:
        query = query.where(Product.category == category)
    if tailor_id:
        query = query.where(Product.tailor_id == tailor_id)

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    products = db.scalars(
        query.order_by(Product.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return CatalogPage(
        items=[_to_catalog(p) for p in products],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{product_id}", response_model=CatalogProductOut)
def get_product(product_id: str, db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product is None or not product.active or not product.tailor.active:
        raise HTTPException(404, "product not found")
    return _to_catalog(product)

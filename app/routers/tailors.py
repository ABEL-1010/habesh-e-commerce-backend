"""Tailor onboarding + product management.

Everything here requires a Better Auth session with role "tailor"
(admins get their own management endpoints later). All product/image/size
queries are scoped through the signed-in tailor's shop, so a tailor can
never read or modify another shop's rows — foreign ids simply 404.

Products are never hard-deleted: DELETE deactivates (order_items keep
pointing at them, and order history must stay intact).
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_roles
from app.config import settings
from app.db import get_db
from app.db_models import Product, ProductImage, ProductSize, Tailor
from app.schemas import (
    ProductCreate,
    ProductImageIn,
    ProductImageOut,
    ProductOut,
    ProductSizeIn,
    ProductUpdate,
    TailorCreate,
    TailorOut,
    TailorUpdate,
)

router = APIRouter(prefix=f"{settings.API_PREFIX}/tailors", tags=["tailors"])

MAX_IMAGES_PER_PRODUCT = 8


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _my_shop(db: Session, user: dict) -> Tailor:
    shop = db.scalar(select(Tailor).where(Tailor.user_id == user["id"]))
    if shop is None:
        raise HTTPException(
            404, "You don't have a shop profile yet — create one with POST /tailors."
        )
    return shop


def _my_product(db: Session, user: dict, product_id: str) -> Product:
    shop = _my_shop(db, user)
    product = db.get(Product, product_id)
    # 404 (not 403) for other shops' products: don't leak that the id exists.
    if product is None or product.tailor_id != shop.id:
        raise HTTPException(404, "product not found")
    return product


# --------------------------------------------------------------------------
# Shop profile
# --------------------------------------------------------------------------

@router.post("", response_model=TailorOut, status_code=201)
def create_shop(
    body: TailorCreate,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    existing = db.scalar(select(Tailor.id).where(Tailor.user_id == user["id"]))
    if existing:
        raise HTTPException(409, "You already have a shop profile — use PATCH /tailors/me.")
    shop = Tailor(user_id=user["id"], **body.model_dump())
    db.add(shop)
    db.commit()
    db.refresh(shop)
    return shop


@router.get("/me", response_model=TailorOut)
def get_my_shop(user: dict = require_roles("tailor"), db: Session = Depends(get_db)):
    return _my_shop(db, user)


@router.patch("/me", response_model=TailorOut)
def update_my_shop(
    body: TailorUpdate,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    shop = _my_shop(db, user)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "no fields to update")
    for field, value in changes.items():
        setattr(shop, field, value)
    db.commit()
    db.refresh(shop)
    return shop


# --------------------------------------------------------------------------
# Products
# --------------------------------------------------------------------------

@router.post("/me/products", response_model=ProductOut, status_code=201)
def create_product(
    body: ProductCreate,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    shop = _my_shop(db, user)
    product = Product(tailor_id=shop.id, **body.model_dump())
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


@router.get("/me/products", response_model=list[ProductOut])
def list_my_products(
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    """All of the shop's products, including deactivated ones."""
    shop = _my_shop(db, user)
    return db.scalars(
        select(Product)
        .where(Product.tailor_id == shop.id)
        .order_by(Product.created_at.desc())
    ).all()


@router.get("/me/products/{product_id}", response_model=ProductOut)
def get_my_product(
    product_id: str,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    return _my_product(db, user, product_id)


@router.patch("/me/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: str,
    body: ProductUpdate,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    product = _my_product(db, user, product_id)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "no fields to update")
    for field, value in changes.items():
        setattr(product, field, value)
    db.commit()
    db.refresh(product)
    return product


@router.delete("/me/products/{product_id}", response_model=ProductOut)
def deactivate_product(
    product_id: str,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    """Soft delete: the product disappears from the storefront but stays
    in the database so past orders keep their reference."""
    product = _my_product(db, user, product_id)
    product.active = False
    db.commit()
    db.refresh(product)
    return product


# --------------------------------------------------------------------------
# Product images
# --------------------------------------------------------------------------

@router.post(
    "/me/products/{product_id}/images",
    response_model=ProductImageOut,
    status_code=201,
)
def add_image(
    product_id: str,
    body: ProductImageIn,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    product = _my_product(db, user, product_id)
    if len(product.images) >= MAX_IMAGES_PER_PRODUCT:
        raise HTTPException(409, f"a product can have at most {MAX_IMAGES_PER_PRODUCT} images")
    image = ProductImage(product_id=product.id, **body.model_dump())
    db.add(image)
    db.commit()
    db.refresh(image)
    return image


@router.delete("/me/products/{product_id}/images/{image_id}", status_code=204)
def delete_image(
    product_id: str,
    image_id: str,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    product = _my_product(db, user, product_id)
    image = db.get(ProductImage, image_id)
    if image is None or image.product_id != product.id:
        raise HTTPException(404, "image not found")
    db.delete(image)
    db.commit()


# --------------------------------------------------------------------------
# Product sizes (ready-made stock)
# --------------------------------------------------------------------------

@router.put("/me/products/{product_id}/sizes", response_model=ProductOut)
def set_sizes(
    product_id: str,
    body: list[ProductSizeIn],
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    """Replace the product's whole size/stock grid in one call — matches a
    size-table UI where the tailor edits all rows and hits save. Send an
    empty list to make the product made-to-order only."""
    product = _my_product(db, user, product_id)

    labels = [s.size for s in body]
    if len(labels) != len(set(labels)):
        raise HTTPException(422, "duplicate size labels in request")

    product.sizes.clear()  # delete-orphan cascade removes old rows
    # Flush the deletes before inserting: otherwise SQLAlchemy orders the
    # INSERT of a re-used label before the DELETE of its old row and hits
    # the (product_id, size) unique constraint.
    db.flush()
    for s in body:
        product.sizes.append(ProductSize(**s.model_dump()))
    db.commit()
    db.refresh(product)
    return product

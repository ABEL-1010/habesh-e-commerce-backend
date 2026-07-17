"""Server-side cart. Prices shown here are computed live from the current
product/size prices — they only get frozen at checkout (POST /orders).

Stock is *checked* when adding (fail fast for the user) but only
*reserved* at checkout, so a cart never holds inventory hostage.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.config import settings
from app.db import get_db
from app.db_models import CartItem, MeasurementProfile, Product, ProductSize
from app.schemas import CartItemAdd, CartItemOut, CartItemUpdate, CartOut

router = APIRouter(prefix=f"{settings.API_PREFIX}/me/cart", tags=["cart"])

MAX_CART_ITEMS = 20


def _unit_price(product: Product, size: str | None, db: Session) -> float:
    price = float(product.base_price_etb)
    if size is not None:
        size_row = db.scalar(
            select(ProductSize).where(
                ProductSize.product_id == product.id, ProductSize.size == size
            )
        )
        if size_row:
            price += float(size_row.price_delta_etb)
    return round(price, 2)


def _validate_fit(db: Session, user_id: str, product: Product,
                  size: str | None, profile_id: str | None, quantity: int):
    """Shared checks for add/update: the chosen fit must be orderable."""
    if size is not None:
        size_row = db.scalar(
            select(ProductSize).where(
                ProductSize.product_id == product.id, ProductSize.size == size
            )
        )
        if size_row is None:
            raise HTTPException(409, f"'{product.name}' is not offered in size {size}")
        if size_row.stock < quantity:
            raise HTTPException(
                409, f"only {size_row.stock} of '{product.name}' size {size} in stock"
            )
    else:
        if not product.made_to_order:
            raise HTTPException(409, f"'{product.name}' is not made to order")
        profile = db.get(MeasurementProfile, profile_id)
        if profile is None or profile.user_id != user_id:
            raise HTTPException(404, "measurement profile not found")


def _to_out(item: CartItem, db: Session) -> CartItemOut:
    unit = _unit_price(item.product, item.size, db)
    return CartItemOut(
        id=item.id,
        product_id=item.product_id,
        product_name=item.product.name,
        product_active=item.product.active and item.product.tailor.active,
        quantity=item.quantity,
        size=item.size,
        measurement_profile_id=item.measurement_profile_id,
        customizations=item.customizations,
        unit_price_etb=unit,
        line_total_etb=round(unit * item.quantity, 2),
    )


def _get_owned(db: Session, item_id: str, user_id: str) -> CartItem:
    item = db.get(CartItem, item_id)
    if item is None or item.user_id != user_id:
        raise HTTPException(404, "cart item not found")
    return item


@router.get("", response_model=CartOut)
def get_cart(user: CurrentUser, db: Session = Depends(get_db)):
    items = db.scalars(
        select(CartItem)
        .where(CartItem.user_id == user["id"])
        .order_by(CartItem.created_at)
    ).all()
    out = [_to_out(i, db) for i in items]
    return CartOut(
        items=out,
        subtotal_etb=round(sum(i.line_total_etb for i in out if i.product_active), 2),
    )


@router.post("", response_model=CartOut, status_code=201)
def add_item(body: CartItemAdd, user: CurrentUser, db: Session = Depends(get_db)):
    count = len(db.scalars(
        select(CartItem.id).where(CartItem.user_id == user["id"])
    ).all())
    if count >= MAX_CART_ITEMS:
        raise HTTPException(409, f"cart is full ({MAX_CART_ITEMS} items max)")

    product = db.get(Product, body.product_id)
    if product is None or not product.active or not product.tailor.active:
        raise HTTPException(404, "product not found")

    _validate_fit(db, user["id"], product,
                  body.size, body.measurement_profile_id, body.quantity)

    db.add(CartItem(user_id=user["id"], **body.model_dump()))
    db.commit()
    return get_cart(user, db)


@router.patch("/{item_id}", response_model=CartOut)
def update_item(
    item_id: str,
    body: CartItemUpdate,
    user: CurrentUser,
    db: Session = Depends(get_db),
):
    item = _get_owned(db, item_id, user["id"])
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "no fields to update")

    # Switching fit type: setting one side clears the other.
    if changes.get("size") is not None:
        item.measurement_profile_id = None
    if changes.get("measurement_profile_id") is not None:
        item.size = None
    for field, value in changes.items():
        setattr(item, field, value)

    if (item.size is None) == (item.measurement_profile_id is None):
        raise HTTPException(
            422, "item must end up with exactly one of size or measurement_profile_id"
        )
    _validate_fit(db, user["id"], item.product,
                  item.size, item.measurement_profile_id, item.quantity)

    db.commit()
    return get_cart(user, db)


@router.delete("/{item_id}", response_model=CartOut)
def remove_item(item_id: str, user: CurrentUser, db: Session = Depends(get_db)):
    item = _get_owned(db, item_id, user["id"])
    db.delete(item)
    db.commit()
    return get_cart(user, db)


@router.delete("", status_code=204)
def clear_cart(user: CurrentUser, db: Session = Depends(get_db)):
    for item in db.scalars(
        select(CartItem).where(CartItem.user_id == user["id"])
    ).all():
        db.delete(item)
    db.commit()

"""Checkout, buyer order views, and the tailor's fulfillment workflow.

Checkout (POST /orders) turns the cart into an immutable order in one
transaction:
  - ready-made lines: re-validate size + stock, then decrement stock
  - custom lines: copy the measurement profile into the order item as a
    frozen snapshot — later profile edits never affect placed orders
  - the chosen address is frozen as JSON onto the order
  - prices are locked at their checkout-time values

Item workflow (advanced by the owning tailor, one step at a time):
    pending -> accepted -> sewing -> ready -> shipped -> delivered
Order status is derived: in_progress once any item moves, delivered when
every item arrives. (Payment states arrive with the payments feature.)
"""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, require_roles
from app.config import settings
from app.db import get_db
from app.db_models import (
    Address,
    CartItem,
    MeasurementProfile,
    Order,
    OrderItem,
    Product,
    ProductSize,
    Tailor,
)
from app.schemas import (
    CheckoutRequest,
    OrderItemOut,
    OrderItemStatusUpdate,
    OrderOut,
)

router = APIRouter(prefix=settings.API_PREFIX, tags=["orders"])

ITEM_FLOW = ["pending", "accepted", "sewing", "ready", "shipped", "delivered"]

MEASUREMENT_FIELDS = [
    "bust_circumference", "waist_circumference", "hip_circumference",
    "shoulder_width", "arm_length", "dress_length_shoulder_to_ankle",
]


def _freeze_profile(profile: MeasurementProfile) -> dict:
    snapshot = {
        "profile_id": profile.id,
        "label": profile.label,
        "height_cm": profile.height_cm,
        "weight_kg": profile.weight_kg,
        "sex": profile.sex,
        "corrected": profile.corrected,
        "recommended_size": profile.recommended_size,
    }
    for f in MEASUREMENT_FIELDS:
        snapshot[f] = getattr(profile, f)
    return snapshot


# --------------------------------------------------------------------------
# Buyer: checkout + order views
# --------------------------------------------------------------------------

@router.post("/orders", response_model=OrderOut, status_code=201)
def checkout(body: CheckoutRequest, user: CurrentUser, db: Session = Depends(get_db)):
    cart = db.scalars(
        select(CartItem).where(CartItem.user_id == user["id"]).order_by(CartItem.created_at)
    ).all()
    if not cart:
        raise HTTPException(409, "your cart is empty")

    address = db.get(Address, body.address_id)
    if address is None or address.user_id != user["id"]:
        raise HTTPException(404, "address not found")

    subtotal = 0.0
    order_items: list[OrderItem] = []
    now = datetime.now(timezone.utc)

    for item in cart:
        product = item.product
        if product is None or not product.active or not product.tailor.active:
            raise HTTPException(
                409, f"'{product.name if product else item.product_id}' is no longer "
                     "available — remove it from your cart."
            )

        unit_price = float(product.base_price_etb)
        size = item.size
        snapshot = None

        if size is not None:
            # NOTE: fine under SQLite/single process. On Postgres with
            # multiple workers, add with_for_update() here so two
            # simultaneous checkouts can't both take the last piece.
            size_row = db.scalar(
                select(ProductSize).where(
                    ProductSize.product_id == product.id, ProductSize.size == size
                )
            )
            if size_row is None:
                raise HTTPException(
                    409, f"'{product.name}' is no longer offered in size {size}"
                )
            if size_row.stock < item.quantity:
                raise HTTPException(
                    409, f"only {size_row.stock} of '{product.name}' size {size} left"
                )
            size_row.stock -= item.quantity
            unit_price += float(size_row.price_delta_etb)
        else:
            profile = db.get(MeasurementProfile, item.measurement_profile_id)
            if profile is None or profile.user_id != user["id"]:
                raise HTTPException(
                    409, f"the measurement profile for '{product.name}' was deleted — "
                         "update the cart item."
                )
            if not product.made_to_order:
                raise HTTPException(409, f"'{product.name}' is not made to order")
            snapshot = _freeze_profile(profile)

        unit_price = round(unit_price, 2)
        subtotal += unit_price * item.quantity
        order_items.append(OrderItem(
            product_id=product.id,
            tailor_id=product.tailor_id,
            quantity=item.quantity,
            unit_price_etb=unit_price,
            size=size,
            measurement_snapshot=snapshot,
            customizations=item.customizations,
            status="pending",
            due_date=(now + timedelta(days=product.days_to_make))
            if snapshot is not None and product.days_to_make
            else None,
        ))

    subtotal = round(subtotal, 2)
    fee = round(float(settings.DELIVERY_FLAT_FEE_ETB), 2)
    order = Order(
        user_id=user["id"],
        status="pending_payment",
        subtotal_etb=subtotal,
        delivery_fee_etb=fee,
        total_etb=round(subtotal + fee, 2),
        delivery_address={
            "full_name": address.full_name,
            "phone": address.phone,
            "region": address.region,
            "city": address.city,
            "sub_city": address.sub_city,
            "directions": address.directions,
        },
        items=order_items,
    )
    db.add(order)
    for item in cart:
        db.delete(item)
    db.commit()  # one transaction: order + stock decrements + cart wipe
    db.refresh(order)
    return order


@router.get("/orders", response_model=list[OrderOut])
def list_my_orders(user: CurrentUser, db: Session = Depends(get_db)):
    return db.scalars(
        select(Order)
        .where(Order.user_id == user["id"])
        .order_by(Order.created_at.desc())
    ).all()


@router.get("/orders/{order_id}", response_model=OrderOut)
def get_my_order(order_id: str, user: CurrentUser, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None or order.user_id != user["id"]:
        raise HTTPException(404, "order not found")
    return order


# --------------------------------------------------------------------------
# Tailor: fulfillment queue + status transitions
# --------------------------------------------------------------------------

def _my_shop(db: Session, user: dict) -> Tailor:
    shop = db.scalar(select(Tailor).where(Tailor.user_id == user["id"]))
    if shop is None:
        raise HTTPException(404, "You don't have a shop profile yet.")
    return shop


@router.get("/tailors/me/orders", response_model=list[OrderItemOut])
def my_work_queue(
    status: str | None = None,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    """Every order item assigned to my shop (the measurement snapshot in
    each custom item is exactly what I sew from), optionally filtered by
    status."""
    shop = _my_shop(db, user)
    query = select(OrderItem).where(OrderItem.tailor_id == shop.id)
    if status is not None:
        if status not in ITEM_FLOW:
            raise HTTPException(422, f"unknown status; expected one of {ITEM_FLOW}")
        query = query.where(OrderItem.status == status)
    return db.scalars(query.order_by(OrderItem.created_at.desc())).all()


@router.patch("/tailors/me/order-items/{item_id}", response_model=OrderItemOut)
def advance_item(
    item_id: str,
    body: OrderItemStatusUpdate,
    user: dict = require_roles("tailor"),
    db: Session = Depends(get_db),
):
    """Move an item one step forward: pending -> accepted -> sewing ->
    ready -> shipped -> delivered. No skipping, no going back."""
    shop = _my_shop(db, user)
    item = db.get(OrderItem, item_id)
    if item is None or item.tailor_id != shop.id:
        raise HTTPException(404, "order item not found")

    current_i = ITEM_FLOW.index(item.status)
    new_i = ITEM_FLOW.index(body.status)
    if new_i != current_i + 1:
        raise HTTPException(
            409, f"can't go from '{item.status}' to '{body.status}' — "
                 f"next step is '{ITEM_FLOW[current_i + 1]}'"
            if current_i + 1 < len(ITEM_FLOW)
            else f"'{item.status}' is the final state",
        )
    item.status = body.status

    # Derive the buyer-facing order status from its items.
    order = item.order
    statuses = {i.status for i in order.items}
    if statuses == {"delivered"}:
        order.status = "delivered"
    elif order.status == "pending_payment" and statuses != {"pending"}:
        order.status = "in_progress"

    db.commit()
    db.refresh(item)
    return item

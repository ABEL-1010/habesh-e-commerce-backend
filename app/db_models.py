"""E-commerce tables for the habesha dress marketplace.

Three actors: buyer (role "user"), tailor, admin. Identity lives in
Better Auth's own tables (owned by the Next.js frontend), so every
`user_id` column here is a plain TEXT copy of Better Auth's user.id —
no cross-schema foreign key is enforced. If you later host Better Auth
tables in the same Postgres database, you can add real FKs in a
migration.

Design notes
------------
- Primary keys are uuid4 hex strings: portable across SQLite/Postgres
  and safe to expose in URLs.
- Money is Numeric(10, 2) in ETB. Status columns are plain strings with
  the allowed values documented next to them (validated in the app
  layer — portable, and easy to extend without migrations).
- The measurement flow: /measure results get saved as a
  MeasurementProfile the user can edit; when a custom-fit order is
  placed, the profile is *copied* into OrderItem.measurement_snapshot
  so later edits to the profile never change what the tailor sews from.
"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _uuid() -> str:
    return uuid4().hex


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


# ---------------------------------------------------------------------------
# 1. user_profiles — commerce-side extras for any signed-in user.
#    Better Auth stores name/email/role; this holds what shopping needs.
# ---------------------------------------------------------------------------
class UserProfile(TimestampMixin, Base):
    __tablename__ = "user_profiles"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # Better Auth user.id
    phone: Mapped[str | None] = mapped_column(String(20))
    preferred_language: Mapped[str] = mapped_column(String(8), default="am")  # am | en | ti


# ---------------------------------------------------------------------------
# 2. measurement_profiles — saved output of your measurement model.
#    A user can keep several ("me", "my mother", "eldest daughter").
# ---------------------------------------------------------------------------
class MeasurementProfile(TimestampMixin, Base):
    __tablename__ = "measurement_profiles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    label: Mapped[str] = mapped_column(String(60), default="me")

    height_cm: Mapped[float]
    weight_kg: Mapped[float | None]
    sex: Mapped[str | None] = mapped_column(String(1))  # f | m

    bust_circumference: Mapped[float]
    waist_circumference: Mapped[float]
    hip_circumference: Mapped[float]
    shoulder_width: Mapped[float]
    arm_length: Mapped[float]
    dress_length_shoulder_to_ankle: Mapped[float]

    source: Mapped[str] = mapped_column(String(10), default="photo")  # photo | manual | tailor
    corrected: Mapped[bool] = mapped_column(Boolean, default=False)
    recommended_size: Mapped[str | None] = mapped_column(String(10))


# ---------------------------------------------------------------------------
# 3. tailors — business profile behind a user whose role is "tailor".
#    Admin flips `verified` after checking them out.
# ---------------------------------------------------------------------------
class Tailor(TimestampMixin, Base):
    __tablename__ = "tailors"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    shop_name: Mapped[str] = mapped_column(String(120))
    bio: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(String(20))
    city: Mapped[str | None] = mapped_column(String(80))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    products: Mapped[list["Product"]] = relationship(back_populates="tailor")


# ---------------------------------------------------------------------------
# 4. products — a dress design listed by a tailor. Ready-made stock is
#    tracked per size in product_sizes; made-to-order uses measurements.
# ---------------------------------------------------------------------------
class Product(TimestampMixin, Base):
    __tablename__ = "products"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    tailor_id: Mapped[str] = mapped_column(ForeignKey("tailors.id"), index=True)
    name: Mapped[str] = mapped_column(String(140))
    description: Mapped[str | None] = mapped_column(Text)
    # kemis | netela | full_set | mens | kids | other
    category: Mapped[str] = mapped_column(String(20), default="kemis", index=True)
    base_price_etb: Mapped[float] = mapped_column(Numeric(10, 2))
    made_to_order: Mapped[bool] = mapped_column(Boolean, default=True)
    days_to_make: Mapped[int | None] = mapped_column(Integer)  # tailoring lead time
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    tailor: Mapped[Tailor] = relationship(back_populates="products")
    images: Mapped[list["ProductImage"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )
    sizes: Mapped[list["ProductSize"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# 5. product_images — photos per product, ordered for the gallery.
# ---------------------------------------------------------------------------
class ProductImage(Base):
    __tablename__ = "product_images"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    product: Mapped[Product] = relationship(back_populates="images")


# ---------------------------------------------------------------------------
# 6. product_sizes — ready-made stock per size (matches your size chart:
#    XS..XXL). A purely made-to-order product simply has no rows here.
# ---------------------------------------------------------------------------
class ProductSize(Base):
    __tablename__ = "product_sizes"
    __table_args__ = (UniqueConstraint("product_id", "size"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    size: Mapped[str] = mapped_column(String(10))  # XS S M L XL XXL
    stock: Mapped[int] = mapped_column(Integer, default=0)
    price_delta_etb: Mapped[float] = mapped_column(Numeric(10, 2), default=0)

    product: Mapped[Product] = relationship(back_populates="sizes")


# ---------------------------------------------------------------------------
# 7. addresses — delivery addresses, Ethiopian shape (no postal codes;
#    region/city/sub-city + free-text directions is how delivery works).
# ---------------------------------------------------------------------------
class Address(TimestampMixin, Base):
    __tablename__ = "addresses"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(20))
    region: Mapped[str | None] = mapped_column(String(80))
    city: Mapped[str] = mapped_column(String(80))
    sub_city: Mapped[str | None] = mapped_column(String(80))  # sub-city / woreda
    directions: Mapped[str | None] = mapped_column(Text)  # landmarks, building, etc.
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------------------------------------------------------------------
# 8. cart_items — server-side cart so it survives devices/sessions.
#    Either size (ready-made) or measurement_profile_id (custom) is set.
# ---------------------------------------------------------------------------
class CartItem(TimestampMixin, Base):
    __tablename__ = "cart_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    size: Mapped[str | None] = mapped_column(String(10))
    measurement_profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("measurement_profiles.id")
    )
    # e.g. {"tilet_color": "gold", "fabric": "menen", "sleeve": "long"}
    customizations: Mapped[dict | None] = mapped_column(JSON)

    product: Mapped[Product] = relationship()


# ---------------------------------------------------------------------------
# 9. orders — one checkout. Items may come from several tailors, so
#    per-tailor workflow status lives on order_items, not here.
#    status: pending_payment | paid | in_progress | ready | delivered |
#            cancelled | refunded
# ---------------------------------------------------------------------------
class Order(TimestampMixin, Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending_payment", index=True)

    subtotal_etb: Mapped[float] = mapped_column(Numeric(10, 2))
    delivery_fee_etb: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    total_etb: Mapped[float] = mapped_column(Numeric(10, 2))

    # Frozen copy of the chosen Address at checkout time — the user can
    # edit their address book later without rewriting order history.
    delivery_address: Mapped[dict] = mapped_column(JSON)

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )
    payments: Mapped[list["Payment"]] = relationship(back_populates="order")


# ---------------------------------------------------------------------------
# 10. order_items — one product line within an order. Carries the frozen
#     measurement snapshot for custom fits and the tailoring workflow:
#     status: pending | accepted | sewing | ready | shipped | delivered |
#             cancelled
# ---------------------------------------------------------------------------
class OrderItem(TimestampMixin, Base):
    __tablename__ = "order_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    tailor_id: Mapped[str] = mapped_column(ForeignKey("tailors.id"), index=True)

    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price_etb: Mapped[float] = mapped_column(Numeric(10, 2))

    size: Mapped[str | None] = mapped_column(String(10))  # ready-made path
    measurement_snapshot: Mapped[dict | None] = mapped_column(JSON)  # custom path
    customizations: Mapped[dict | None] = mapped_column(JSON)

    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    due_date: Mapped[datetime | None] = mapped_column(DateTime)

    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()

    @property
    def product_name(self) -> str | None:
        """Convenience for API responses (works with Pydantic from_attributes)."""
        return self.product.name if self.product else None


# ---------------------------------------------------------------------------
# 11. payments — one row per payment attempt (Chapa/Telebirr callbacks
#     can retry, so an order may have several rows; only one "success").
#     provider: chapa | telebirr | cbe_birr | cash_on_delivery
#     status:   initiated | success | failed | refunded
# ---------------------------------------------------------------------------
class Payment(TimestampMixin, Base):
    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    provider_ref: Mapped[str | None] = mapped_column(String(120), index=True)  # tx_ref
    amount_etb: Mapped[float] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(20), default="initiated", index=True)
    raw_response: Mapped[dict | None] = mapped_column(JSON)  # provider webhook payload

    order: Mapped[Order] = relationship(back_populates="payments")


# ---------------------------------------------------------------------------
# 12. reviews — tied to a delivered order item (one review per purchase,
#     verified buyers only). product_id/tailor_id are denormalized so
#     listing pages can aggregate ratings with one indexed query.
# ---------------------------------------------------------------------------
class Review(TimestampMixin, Base):
    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    order_item_id: Mapped[str] = mapped_column(ForeignKey("order_items.id"), unique=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    tailor_id: Mapped[str] = mapped_column(ForeignKey("tailors.id"), index=True)
    rating: Mapped[int] = mapped_column(Integer)  # 1..5, validated in app layer
    comment: Mapped[str | None] = mapped_column(Text)

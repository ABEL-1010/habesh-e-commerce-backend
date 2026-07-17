from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Measurements(BaseModel):
    bust_circumference: float
    waist_circumference: float
    hip_circumference: float
    shoulder_width: float
    arm_length: float
    dress_length_shoulder_to_ankle: float


class SizeRecommendation(BaseModel):
    recommended_size: str
    driven_by: str


class MeasureResponse(BaseModel):
    measurements: Measurements
    corrected: bool
    size: SizeRecommendation
    disclaimer: str = (
        "Estimated from photos. Please review and adjust any value before "
        "ordering — measurements are editable."
    )


class JobCreated(BaseModel):
    job_id: str
    status: str = "queued"


class JobStatus(BaseModel):
    job_id: str
    status: str  # queued | processing | done | failed
    result: MeasureResponse | None = None
    error: str | None = None


class HealthResponse(BaseModel):
    status: str
    pose_model_ready: bool
    correction_models_loaded: bool
    detail: str | None = None


# --------------------------------------------------------------------------
# Measurement profiles (saved, editable measurement sets per user)
# --------------------------------------------------------------------------

# Loose sanity bounds — catch unit mistakes (inches, mm) and typos, not
# body diversity. Height bounds live in settings and are checked in the route.
_CM = Field(gt=20, lt=250)


class MeasurementProfileCreate(BaseModel):
    label: str = Field("me", min_length=1, max_length=60)
    height_cm: float
    weight_kg: float | None = Field(None, gt=10, lt=300)
    sex: Literal["f", "m"] | None = None

    bust_circumference: float = _CM
    waist_circumference: float = _CM
    hip_circumference: float = _CM
    shoulder_width: float = Field(gt=10, lt=90)
    arm_length: float = Field(gt=20, lt=120)
    dress_length_shoulder_to_ankle: float = Field(gt=50, lt=200)

    source: Literal["photo", "manual", "tailor"] = "photo"
    corrected: bool = False


class MeasurementProfileUpdate(BaseModel):
    """PATCH body — send only the fields you're changing."""

    label: str | None = Field(None, min_length=1, max_length=60)
    height_cm: float | None = None
    weight_kg: float | None = Field(None, gt=10, lt=300)
    sex: Literal["f", "m"] | None = None

    bust_circumference: float | None = Field(None, gt=20, lt=250)
    waist_circumference: float | None = Field(None, gt=20, lt=250)
    hip_circumference: float | None = Field(None, gt=20, lt=250)
    shoulder_width: float | None = Field(None, gt=10, lt=90)
    arm_length: float | None = Field(None, gt=20, lt=120)
    dress_length_shoulder_to_ankle: float | None = Field(None, gt=50, lt=200)

    source: Literal["photo", "manual", "tailor"] | None = None


class MeasurementProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    label: str
    height_cm: float
    weight_kg: float | None
    sex: str | None
    bust_circumference: float
    waist_circumference: float
    hip_circumference: float
    shoulder_width: float
    arm_length: float
    dress_length_shoulder_to_ankle: float
    source: str
    corrected: bool
    recommended_size: str | None
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------
# Tailors (shop profiles)
# --------------------------------------------------------------------------

class TailorCreate(BaseModel):
    shop_name: str = Field(min_length=2, max_length=120)
    bio: str | None = Field(None, max_length=2000)
    phone: str | None = Field(None, max_length=20)
    city: str | None = Field(None, max_length=80)


class TailorUpdate(BaseModel):
    shop_name: str | None = Field(None, min_length=2, max_length=120)
    bio: str | None = Field(None, max_length=2000)
    phone: str | None = Field(None, max_length=20)
    city: str | None = Field(None, max_length=80)


class TailorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    shop_name: str
    bio: str | None
    phone: str | None
    city: str | None
    verified: bool
    active: bool
    created_at: datetime


# --------------------------------------------------------------------------
# Products
# --------------------------------------------------------------------------

Category = Literal["kemis", "netela", "full_set", "mens", "kids", "other"]
SizeLabel = Literal["XS", "S", "M", "L", "XL", "XXL"]


class ProductCreate(BaseModel):
    name: str = Field(min_length=2, max_length=140)
    description: str | None = Field(None, max_length=5000)
    category: Category = "kemis"
    base_price_etb: float = Field(gt=0, lt=10_000_000)
    made_to_order: bool = True
    days_to_make: int | None = Field(None, ge=1, le=365)


class ProductUpdate(BaseModel):
    """PATCH body — send only the fields you're changing.
    Set active=false to take a product off the storefront."""

    name: str | None = Field(None, min_length=2, max_length=140)
    description: str | None = Field(None, max_length=5000)
    category: Category | None = None
    base_price_etb: float | None = Field(None, gt=0, lt=10_000_000)
    made_to_order: bool | None = None
    days_to_make: int | None = Field(None, ge=1, le=365)
    active: bool | None = None


class ProductImageIn(BaseModel):
    url: str = Field(min_length=10, max_length=500, pattern=r"^https?://")
    sort_order: int = Field(0, ge=0, le=100)


class ProductImageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    url: str
    sort_order: int


class ProductSizeIn(BaseModel):
    size: SizeLabel
    stock: int = Field(ge=0, le=100_000)
    price_delta_etb: float = Field(0, ge=-1_000_000, le=1_000_000)


class ProductSizeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    size: str
    stock: int
    price_delta_etb: float


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tailor_id: str
    name: str
    description: str | None
    category: str
    base_price_etb: float
    made_to_order: bool
    days_to_make: int | None
    active: bool
    images: list[ProductImageOut]
    sizes: list[ProductSizeOut]
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------
# Public catalog
# --------------------------------------------------------------------------

class ShopSummary(BaseModel):
    id: str
    shop_name: str
    city: str | None
    verified: bool


class CatalogProductOut(ProductOut):
    shop: ShopSummary


class CatalogPage(BaseModel):
    items: list[CatalogProductOut]
    total: int
    page: int
    page_size: int


# --------------------------------------------------------------------------
# Addresses
# --------------------------------------------------------------------------

class AddressCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=5, max_length=20)
    region: str | None = Field(None, max_length=80)
    city: str = Field(min_length=2, max_length=80)
    sub_city: str | None = Field(None, max_length=80)
    directions: str | None = Field(None, max_length=1000)
    is_default: bool = False


class AddressUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=120)
    phone: str | None = Field(None, min_length=5, max_length=20)
    region: str | None = Field(None, max_length=80)
    city: str | None = Field(None, min_length=2, max_length=80)
    sub_city: str | None = Field(None, max_length=80)
    directions: str | None = Field(None, max_length=1000)
    is_default: bool | None = None


class AddressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    full_name: str
    phone: str
    region: str | None
    city: str
    sub_city: str | None
    directions: str | None
    is_default: bool


# --------------------------------------------------------------------------
# Cart
# --------------------------------------------------------------------------

class CartItemAdd(BaseModel):
    product_id: str
    quantity: int = Field(1, ge=1, le=20)
    # Exactly one of these two: `size` = ready-made off the rack,
    # `measurement_profile_id` = custom-fit made to measure.
    size: SizeLabel | None = None
    measurement_profile_id: str | None = None
    customizations: dict[str, str] | None = None

    @model_validator(mode="after")
    def _one_fit_choice(self):
        if (self.size is None) == (self.measurement_profile_id is None):
            raise ValueError(
                "choose exactly one: size (ready-made) or "
                "measurement_profile_id (custom fit)"
            )
        return self


class CartItemUpdate(BaseModel):
    quantity: int | None = Field(None, ge=1, le=20)
    size: SizeLabel | None = None
    measurement_profile_id: str | None = None
    customizations: dict[str, str] | None = None


class CartItemOut(BaseModel):
    id: str
    product_id: str
    product_name: str
    product_active: bool
    quantity: int
    size: str | None
    measurement_profile_id: str | None
    customizations: dict | None
    unit_price_etb: float
    line_total_etb: float


class CartOut(BaseModel):
    items: list[CartItemOut]
    subtotal_etb: float


# --------------------------------------------------------------------------
# Orders
# --------------------------------------------------------------------------

class CheckoutRequest(BaseModel):
    address_id: str


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_id: str
    product_id: str
    product_name: str | None
    tailor_id: str
    quantity: int
    unit_price_etb: float
    size: str | None
    measurement_snapshot: dict | None
    customizations: dict | None
    status: str  # pending | accepted | sewing | ready | shipped | delivered
    due_date: datetime | None
    created_at: datetime


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    subtotal_etb: float
    delivery_fee_etb: float
    total_etb: float
    delivery_address: dict
    items: list[OrderItemOut]
    created_at: datetime


class OrderItemStatusUpdate(BaseModel):
    status: Literal["accepted", "sewing", "ready", "shipped", "delivered"]

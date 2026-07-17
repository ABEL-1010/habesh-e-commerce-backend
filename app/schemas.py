from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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

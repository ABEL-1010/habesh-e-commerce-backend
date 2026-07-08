from pydantic import BaseModel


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

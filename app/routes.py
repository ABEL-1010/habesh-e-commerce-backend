from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, UploadFile

from app.auth import CurrentUser
from app.config import settings
from app.correction import correction, recommend_size
from app.pipeline import PersonNotDetected, PipelineNotReady, pipeline
from app import jobs
from app.schemas import (
    HealthResponse,
    JobCreated,
    JobStatus,
    MeasureResponse,
)

router = APIRouter(prefix=settings.API_PREFIX)


# --------------------------------------------------------------------------
# Validation + shared processing
# --------------------------------------------------------------------------

async def _read_validated(upload: UploadFile, label: str) -> bytes:
    if upload.content_type not in settings.ALLOWED_CONTENT_TYPES:
        raise HTTPException(415, f"{label}: unsupported type {upload.content_type}. "
                                 f"Use JPEG, PNG or WebP.")
    data = await upload.read()
    if len(data) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"{label}: file exceeds {settings.MAX_UPLOAD_MB} MB.")
    if len(data) < 1024:
        raise HTTPException(422, f"{label}: file too small to be a real photo.")
    return data


def _validate_height(height_cm: float):
    if not (settings.MIN_HEIGHT_CM <= height_cm <= settings.MAX_HEIGHT_CM):
        raise HTTPException(
            422,
            f"height_cm must be between {settings.MIN_HEIGHT_CM} and "
            f"{settings.MAX_HEIGHT_CM}.",
        )


def _run_measurement(front: bytes, side: bytes, height_cm: float,
                     weight_kg: float | None, sex: str | None) -> dict:
    """Blocking CPU work — runs in a worker thread or background task."""
    raw = pipeline.measure(front, side, height_cm)
    final = correction.apply(raw, height_cm, weight_kg, sex)
    size = recommend_size(
        final["bust_circumference"],
        final["waist_circumference"],
        final["hip_circumference"],
    )
    return {
        "measurements": final,
        "corrected": correction.available,
        "size": size,
    }


# --------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------

@router.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse(
        status="ok",
        pose_model_ready=pipeline.ready,
        correction_models_loaded=correction.available,
        detail=pipeline.load_error,
    )


@router.get("/me")
def me(user: CurrentUser):
    """Who am I, according to the Better Auth session cookie? Also serves
    as the smoke test that FastAPI can validate frontend sessions."""
    return {
        "id": user.get("id"),
        "email": user.get("email"),
        "name": user.get("name"),
        "role": user.get("role") or "user",
    }


@router.post("/measure", response_model=MeasureResponse)
async def measure_sync(
    front: UploadFile,
    side: UploadFile,
    height_cm: float = Form(...),
    weight_kg: float | None = Form(None),
    sex: str | None = Form(None),
):
    """Synchronous measurement — returns in ~1–3 s. Ideal for the web flow."""
    _validate_height(height_cm)
    front_b = await _read_validated(front, "front photo")
    side_b = await _read_validated(side, "side photo")

    import anyio

    try:
        # Run blocking inference off the event loop
        result = await anyio.to_thread.run_sync(
            _run_measurement, front_b, side_b, height_cm, weight_kg, sex
        )
    except PersonNotDetected as e:
        raise HTTPException(422, str(e))
    except PipelineNotReady as e:
        raise HTTPException(503, str(e))
    return result


@router.post("/jobs", response_model=JobCreated, status_code=202)
async def measure_async(
    background: BackgroundTasks,
    front: UploadFile,
    side: UploadFile,
    height_cm: float = Form(...),
    weight_kg: float | None = Form(None),
    sex: str | None = Form(None),
):
    """Queue a measurement job; poll GET /jobs/{id}. Use this pattern if you
    later swap in the SMPL mesh pipeline (10–30 s per request)."""
    _validate_height(height_cm)
    front_b = await _read_validated(front, "front photo")
    side_b = await _read_validated(side, "side photo")

    job_id = jobs.create_job()

    def process():
        jobs.set_status(job_id, "processing")
        try:
            result = _run_measurement(front_b, side_b, height_cm, weight_kg, sex)
            jobs.set_status(job_id, "done", result=result)
        except (PersonNotDetected, PipelineNotReady) as e:
            jobs.set_status(job_id, "failed", error=str(e))
        except Exception as e:  # noqa: BLE001
            jobs.set_status(job_id, "failed", error=f"internal error: {e}")

    background.add_task(process)
    return JobCreated(job_id=job_id)


@router.get("/jobs/{job_id}", response_model=JobStatus)
def job_status(job_id: str):
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job

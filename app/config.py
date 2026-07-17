"""Application settings — override any of these with environment variables."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    APP_NAME: str = "Body Measurement API"
    API_PREFIX: str = "/api/v1"

    # MediaPipe pose model (auto-downloaded on first startup if missing)
    POSE_MODEL_PATH: str = "models/pose_landmarker_heavy.task"
    POSE_MODEL_URL: str = (
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
        "pose_landmarker_heavy/float16/latest/pose_landmarker_heavy.task"
    )

    # Directory containing correction_<target>.joblib from train_correction.py.
    # If empty/missing, the API serves raw geometric estimates and flags it.
    CORRECTION_MODEL_DIR: str = "models/correction"

    # Job store (async endpoint)
    JOB_DB_PATH: str = "data/jobs.sqlite3"

    # E-commerce database. SQLite for dev; in production point this at
    # Postgres, e.g. postgresql+psycopg://user:pass@host:5432/habesh
    DATABASE_URL: str = "sqlite:///data/app.sqlite3"

    # Flat delivery fee added to every order at checkout (0 = free delivery)
    DELIVERY_FLAT_FEE_ETB: float = 0.0

    # Upload constraints
    MAX_UPLOAD_MB: int = 10
    ALLOWED_CONTENT_TYPES: tuple = ("image/jpeg", "image/png", "image/webp")

    # Sanity bounds for user input
    MIN_HEIGHT_CM: float = 100.0
    MAX_HEIGHT_CM: float = 230.0

    # CORS — set to your React app origin(s) in production
    CORS_ORIGINS: str = "*"

    # Base URL of the Better Auth service (the Next.js frontend), used to
    # validate session cookies on protected endpoints.
    AUTH_SERVICE_URL: str = "http://localhost:3000"

    class Config:
        env_file = ".env"


settings = Settings()

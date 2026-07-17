from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import jobs
from app.config import settings
from app.db import init_db
from app.pipeline import pipeline
from app.routers import addresses, cart, catalog, measurements, orders, tailors
from app.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    jobs.init_db()
    init_db()  # create e-commerce tables if missing (Alembic later, on Postgres)
    # Warm up the pose model at startup so the first user request is fast.
    # If it fails (e.g. no network to download the model yet), the app still
    # boots; /health reports the problem and /measure returns 503 until fixed.
    try:
        pipeline.ensure_ready()
    except Exception as e:  # noqa: BLE001
        print(f"[startup] pose model not ready: {e}")
    yield


app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",")],
    allow_credentials=True,  # session cookies for Better Auth validation
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(measurements.router)
app.include_router(tailors.router)
app.include_router(catalog.router)
app.include_router(addresses.router)
app.include_router(cart.router)
app.include_router(orders.router)

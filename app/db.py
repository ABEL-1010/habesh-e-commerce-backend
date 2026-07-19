"""Database engine + session setup (SQLAlchemy 2.0).

DATABASE_URL decides the backend:
  dev (default):  sqlite:///data/app.sqlite3
  production:     postgresql+psycopg://user:pass@host:5432/habesh

The same models run on both — no code changes, just the env var.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


engine = create_engine(
    settings.DATABASE_URL,
    # SQLite needs this because FastAPI may touch the session from
    # different threads; harmless/ignored for Postgres.
    connect_args={"check_same_thread": False}
    if settings.DATABASE_URL.startswith("sqlite")
    else {},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    """FastAPI dependency: yields a session, always closes it.

    Usage:  def endpoint(db: Session = Depends(get_db)): ...
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """SQLite fallback only: create any missing tables at startup.

    On Postgres the schema is owned by Alembic — run `alembic upgrade head`
    to apply migrations; startup never mutates it.
    """
    if engine.dialect.name != "sqlite":
        return
    from app import db_models  # noqa: F401 — registers tables on Base

    Base.metadata.create_all(engine)

"""SQLAlchemy engine and session factory."""

from collections.abc import Generator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine for the configured database URL."""
    url = database_url or get_settings().database_url
    return create_engine(url, pool_pre_ping=True, pool_reset_on_return="rollback")


def create_analytics_engine(settings: Settings | None = None) -> Engine:
    """Create a dedicated SQLAlchemy engine for analytics_readonly (fails closed if unset)."""
    cfg = settings or get_settings()
    url = cfg.require_analytics_database_url()
    return create_engine(url, pool_pre_ping=True, pool_reset_on_return="rollback")


def create_analytics_session_factory(
    settings: Settings | None = None,
) -> tuple[Engine, sessionmaker[Session]]:
    """Create an isolated analytics_readonly engine and session factory."""
    ana_engine = create_analytics_engine(settings=settings)
    factory = sessionmaker(
        bind=ana_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    return ana_engine, factory


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session() -> Generator[Session, None, None]:
    """Yield a database session and close it after request completion."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


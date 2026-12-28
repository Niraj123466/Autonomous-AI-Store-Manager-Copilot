"""SQLAlchemy engine and session factory."""

import threading
from collections.abc import Generator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings

_analytics_lock = threading.Lock()
_analytics_engine: Engine | None = None
_analytics_session_factory: sessionmaker[Session] | None = None
_analytics_engine_url: str | None = None


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine for the configured database URL."""
    url = database_url or get_settings().database_url
    return create_engine(url, pool_pre_ping=True, pool_reset_on_return="rollback")


def create_analytics_engine(settings: Settings | None = None) -> Engine:
    """Create a dedicated pooled read-only engine for analytics_readonly (fails closed)."""
    cfg = settings or get_settings()
    url = cfg.require_analytics_database_url()
    timeout_ms = int(cfg.analytics_statement_timeout_ms)
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_reset_on_return="rollback",
        pool_size=cfg.analytics_pool_size,
        max_overflow=cfg.analytics_max_overflow,
        pool_timeout=cfg.analytics_pool_timeout_seconds,
        connect_args={
            "connect_timeout": max(1, int(cfg.analytics_pool_timeout_seconds)),
            "options": (
                f"-c statement_timeout={timeout_ms} "
                f"-c idle_in_transaction_session_timeout=5000"
            ),
        },
    )


def create_analytics_session_factory(
    settings: Settings | None = None,
) -> tuple[Engine, sessionmaker[Session]]:
    """Create an isolated analytics_readonly engine and session factory."""
    ana_engine = create_analytics_engine(settings=settings)
    factory = sessionmaker(
        bind=ana_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    return ana_engine, factory


def get_analytics_engine(settings: Settings | None = None) -> Engine:
    """Return the reusable pooled analytics_readonly engine (never falls back to runtime DB)."""
    global _analytics_engine, _analytics_session_factory, _analytics_engine_url
    cfg = settings or get_settings()
    url = cfg.require_analytics_database_url()
    with _analytics_lock:
        if _analytics_engine is not None and _analytics_engine_url == url:
            return _analytics_engine
        if _analytics_engine is not None:
            _analytics_engine.dispose()
        ana_engine = create_analytics_engine(settings=cfg)
        _analytics_engine = ana_engine
        _analytics_engine_url = url
        _analytics_session_factory = sessionmaker(
            bind=ana_engine, autoflush=False, autocommit=False, expire_on_commit=False
        )
        return ana_engine


def get_analytics_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    """Return the reusable pooled analytics_readonly session factory."""
    get_analytics_engine(settings=settings)
    assert _analytics_session_factory is not None
    return _analytics_session_factory


def dispose_analytics_engine() -> None:
    """Deterministically dispose the cached analytics_readonly engine pool."""
    global _analytics_engine, _analytics_session_factory, _analytics_engine_url
    with _analytics_lock:
        if _analytics_engine is not None:
            _analytics_engine.dispose()
        _analytics_engine = None
        _analytics_session_factory = None
        _analytics_engine_url = None


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session() -> Generator[Session, None, None]:
    """Yield a database session and close it after request completion."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

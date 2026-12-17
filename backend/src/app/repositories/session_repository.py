"""Database repository for user sessions and refresh-token rotation history."""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.session import RefreshToken, UserSession
from app.models.user import User


def create_session(
    db: Session, *, user_id: uuid.UUID, expires_at: datetime
) -> UserSession:
    session_obj = UserSession(user_id=user_id, expires_at=expires_at)
    db.add(session_obj)
    db.flush()
    return session_obj


def create_refresh_token(
    db: Session, *, session_id: uuid.UUID, token_hash: str, expires_at: datetime
) -> RefreshToken:
    token_obj = RefreshToken(
        session_id=session_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    db.add(token_obj)
    db.flush()
    return token_obj


def get_refresh_token_context(
    db: Session, *, token_hash: str, lock_for_update: bool = False
) -> tuple[RefreshToken, UserSession, User] | None:
    stmt = (
        select(RefreshToken, UserSession, User)
        .join(UserSession, RefreshToken.session_id == UserSession.id)
        .join(User, UserSession.user_id == User.id)
        .where(RefreshToken.token_hash == token_hash)
    )
    if lock_for_update:
        stmt = stmt.with_for_update(of=RefreshToken)
    row = db.execute(stmt).first()
    if row is None:
        return None
    return row[0], row[1], row[2]


def revoke_session_and_tokens(
    db: Session, *, session_id: uuid.UUID, revoked_at: datetime, reason: str
) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.id == session_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=revoked_at, revocation_reason=reason)
    )
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.session_id == session_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=revoked_at)
    )


def revoke_all_user_sessions_and_tokens(
    db: Session, *, user_id: uuid.UUID, revoked_at: datetime, reason: str
) -> None:
    session_ids_subquery = select(UserSession.id).where(UserSession.user_id == user_id)
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=revoked_at, revocation_reason=reason)
    )
    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.session_id.in_(session_ids_subquery),
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=revoked_at)
    )


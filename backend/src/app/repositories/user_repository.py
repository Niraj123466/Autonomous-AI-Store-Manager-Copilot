"""Database repository for organizations, stores (lookup), and users."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.models.store import Store
from app.models.user import User


def get_organization_by_code(db: Session, code: str) -> Organization | None:
    return db.scalar(select(Organization).where(Organization.code == code))


def create_organization(db: Session, *, code: str, name: str) -> Organization:
    org = Organization(code=code, name=name)
    db.add(org)
    db.flush()
    return org


def get_store_in_organization(
    db: Session, *, store_id: uuid.UUID, organization_id: uuid.UUID
) -> Store | None:
    return db.scalar(
        select(Store).where(Store.id == store_id, Store.organization_id == organization_id)
    )


def count_administrators(db: Session) -> int:
    count = db.scalar(select(func.count(User.id)).where(User.role == "Administrator"))
    return int(count or 0)


def get_user_by_id(db: Session, user_id: uuid.UUID) -> User | None:
    return db.scalar(select(User).where(User.id == user_id))


def get_user_by_id_in_org(
    db: Session, *, user_id: uuid.UUID, organization_id: uuid.UUID
) -> User | None:
    return db.scalar(
        select(User).where(User.id == user_id, User.organization_id == organization_id)
    )


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def list_users_in_org(
    db: Session,
    *,
    organization_id: uuid.UUID,
    store_id: uuid.UUID | None = None,
    role: str | None = None,
    is_active: bool | None = None,
) -> list[User]:
    stmt = select(User).where(User.organization_id == organization_id).order_by(User.created_at)
    if store_id is not None:
        stmt = stmt.where(User.store_id == store_id)
    if role is not None:
        stmt = stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    return list(db.scalars(stmt).all())


def create_user(
    db: Session,
    *,
    organization_id: uuid.UUID,
    store_id: uuid.UUID | None,
    email: str,
    full_name: str,
    password_hash: str,
    role: str,
) -> User:
    user = User(
        organization_id=organization_id,
        store_id=store_id,
        email=email.strip().lower(),
        full_name=full_name,
        password_hash=password_hash,
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


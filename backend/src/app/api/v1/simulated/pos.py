"""Thin POS API endpoints under /api/v1/sim/stores/{store_id}/pos."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.adapters.simulated.pos_adapter import SimulatedPOSAdapter
from app.core.deps import AuthenticatedContext, get_db, require_store_scope
from app.schemas.simulated.pos import (
    DailySalesSummaryOut,
    POSTransactionCreate,
    POSTransactionOut,
    SalesTargetOut,
    SalesTargetUpsert,
    SKUSalesSummaryOut,
)

router = APIRouter(prefix="/sim/stores/{store_id}/pos", tags=["sim-pos"])


@router.get("/transactions", response_model=list[POSTransactionOut])
def list_pos_transactions(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    transaction_type: Annotated[str | None, Query()] = None,
) -> list[dict[str, object]]:
    adapter = SimulatedPOSAdapter(db)
    return adapter.list_transactions(
        store_id=store_id,
        start_date=start_date,
        end_date=end_date,
        transaction_type=transaction_type,
    )


@router.post("/transactions", response_model=POSTransactionOut, status_code=status.HTTP_201_CREATED)
def record_pos_transaction(
    store_id: uuid.UUID,
    payload: POSTransactionCreate,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    adapter = SimulatedPOSAdapter(db)
    result = adapter.record_transaction(
        store_id=store_id,
        transaction_ref=payload.transaction_ref,
        transaction_type=payload.transaction_type,
        items=[item.model_dump() for item in payload.items],
        occurred_at=payload.occurred_at,
        notes=payload.notes,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return result


@router.get("/daily-summary", response_model=list[DailySalesSummaryOut])
def get_daily_sales_summary(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    start_date: Annotated[date, Query()],
    end_date: Annotated[date, Query()],
) -> list[dict[str, object]]:
    adapter = SimulatedPOSAdapter(db)
    return adapter.get_daily_summary(store_id=store_id, start_date=start_date, end_date=end_date)


@router.get("/sku-sales", response_model=list[SKUSalesSummaryOut])
def get_sku_sales(
    store_id: uuid.UUID,
    _ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
    start_date: Annotated[date, Query()],
    end_date: Annotated[date, Query()],
) -> list[dict[str, object]]:
    adapter = SimulatedPOSAdapter(db)
    return adapter.get_sku_sales(store_id=store_id, start_date=start_date, end_date=end_date)


@router.put("/targets/{target_date}", response_model=SalesTargetOut)
def upsert_sales_target(
    store_id: uuid.UUID,
    target_date: date,
    payload: SalesTargetUpsert,
    ctx: Annotated[AuthenticatedContext, Depends(require_store_scope)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    adapter = SimulatedPOSAdapter(db)
    result = adapter.upsert_sales_target(
        store_id=store_id,
        target_date=target_date,
        target_amount=payload.target_amount,
        actor_user_id=ctx.user_id,
        actor_role=ctx.role,
    )
    db.commit()
    return result

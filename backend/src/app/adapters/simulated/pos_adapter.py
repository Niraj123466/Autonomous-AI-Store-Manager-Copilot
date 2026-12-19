"""Simulated POS Adapter backed by PostgreSQL."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.adapters.exceptions import DomainInvariantError, DomainNotFoundError, DomainValidationError
from app.models.pos import POSTransaction, POSTransactionItem, SalesTarget
from app.models.sales_record import SalesRecord
from app.models.sku import SKU
from app.models.store import Store
from app.services import audit_service, simulated_clock_service


class SimulatedPOSAdapter:
    """PostgreSQL-backed POSAdapter implementation."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_transactions(
        self,
        *,
        store_id: uuid.UUID,
        start_date: date | None = None,
        end_date: date | None = None,
        transaction_type: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(POSTransaction)
            .options(selectinload(POSTransaction.items))
            .where(POSTransaction.store_id == store_id)
            .order_by(POSTransaction.occurred_at.desc(), POSTransaction.transaction_ref.asc())
        )
        if transaction_type is not None:
            stmt = stmt.where(POSTransaction.transaction_type == transaction_type)
        txs = list(self._db.scalars(stmt).all())
        results: list[dict[str, Any]] = []
        for tx in txs:
            tx_date = tx.occurred_at.date()
            if start_date is not None and tx_date < start_date:
                continue
            if end_date is not None and tx_date > end_date:
                continue
            results.append(self._serialize_tx(tx))
        return results

    def record_transaction(
        self,
        *,
        store_id: uuid.UUID,
        transaction_ref: str,
        transaction_type: str,
        items: list[dict[str, Any]],
        occurred_at: datetime | None = None,
        notes: str | None = None,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        if transaction_type not in {"sale", "return"}:
            raise DomainValidationError(f"Unsupported transaction_type: {transaction_type!r}")
        if not items:
            raise DomainValidationError("POS transaction must contain at least one line item.")

        existing = self._db.scalar(
            select(POSTransaction).where(
                POSTransaction.store_id == store_id,
                POSTransaction.transaction_ref == transaction_ref,
            )
        )
        if existing is not None:
            raise DomainInvariantError(
                f"Duplicate transaction_ref {transaction_ref!r} for store.",
                code="DUPLICATE_TRANSACTION_REF",
            )

        effective_time = occurred_at or simulated_clock_service.get_current_time(self._db, store_id)
        if effective_time.tzinfo is None:
            effective_time = effective_time.replace(tzinfo=UTC)

        sku_ids = [item["sku_id"] for item in items]
        skus = {
            s.id: s
            for s in self._db.scalars(
                select(SKU).where(SKU.store_id == store_id, SKU.id.in_(sku_ids))
            ).all()
        }

        tx_items: list[POSTransactionItem] = []
        total_amount = Decimal("0.00")
        for item in items:
            sku_id = item["sku_id"]
            sku = skus.get(sku_id)
            if sku is None:
                raise DomainNotFoundError(f"SKU {sku_id} not found in store.")
            qty = int(item["quantity"])
            if qty <= 0:
                raise DomainValidationError("Line item quantity must be greater than 0.")
            raw_price = item.get("unit_price")
            unit_price = Decimal(str(raw_price)) if raw_price is not None else sku.unit_price
            if unit_price < Decimal("0.00"):
                raise DomainValidationError("Line item unit_price cannot be negative.")
            line_total = (unit_price * qty).quantize(Decimal("0.01"))
            total_amount += line_total
            tx_items.append(
                POSTransactionItem(
                    store_id=store_id,
                    sku_id=sku_id,
                    quantity=qty,
                    unit_price=unit_price,
                    line_total=line_total,
                )
            )

        tx = POSTransaction(
            store_id=store_id,
            transaction_ref=transaction_ref,
            transaction_type=transaction_type,
            occurred_at=effective_time,
            total_amount=total_amount,
            notes=notes,
            items=tx_items,
        )
        self._db.add(tx)
        self._db.flush()

        store = self._db.scalar(select(Store).where(Store.id == store_id))
        audit_service.record_event(
            self._db,
            event_type=f"pos.{transaction_type}_recorded",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id if store else None,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="pos_transaction",
            target_id=str(tx.id),
            details={"transaction_ref": transaction_ref, "total_amount": str(total_amount)},
        )
        return self._serialize_tx(tx)

    def _store_tz(self, store_id: uuid.UUID) -> ZoneInfo | Any:
        tz_name = self._db.scalar(select(Store.timezone).where(Store.id == store_id))
        if not tz_name:
            return UTC
        try:
            return ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            return UTC

    @staticmethod
    def _tx_local_date(occurred_at: datetime, tz: Any) -> date:
        dt = occurred_at if occurred_at.tzinfo is not None else occurred_at.replace(tzinfo=UTC)
        return dt.astimezone(tz).date()

    def get_daily_summary(
        self, *, store_id: uuid.UUID, start_date: date, end_date: date
    ) -> list[dict[str, Any]]:
        if end_date < start_date:
            raise DomainValidationError("end_date must be on or after start_date.")

        store_tz = self._store_tz(store_id)
        gross_by_day: dict[date, Decimal] = {}
        returns_by_day: dict[date, Decimal] = {}
        sale_tx_count_by_day: dict[date, int] = {}
        aggregate_only_days: set[date] = set()

        # Feature 001 historical sales_records (aggregate sales without individual tx counts)
        hist_rows = self._db.scalars(
            select(SalesRecord).where(
                SalesRecord.store_id == store_id,
                SalesRecord.sale_date >= start_date,
                SalesRecord.sale_date <= end_date,
            )
        ).all()
        for row in hist_rows:
            gross_by_day[row.sale_date] = (
                gross_by_day.get(row.sale_date, Decimal("0.00")) + row.total_amount
            )
            aggregate_only_days.add(row.sale_date)

        # Feature 002 POS transactions
        pos_rows = self._db.scalars(
            select(POSTransaction).where(POSTransaction.store_id == store_id)
        ).all()
        for tx in pos_rows:
            d = self._tx_local_date(tx.occurred_at, store_tz)
            if start_date <= d <= end_date:
                if tx.transaction_type == "sale":
                    gross_by_day[d] = gross_by_day.get(d, Decimal("0.00")) + tx.total_amount
                    sale_tx_count_by_day[d] = sale_tx_count_by_day.get(d, 0) + 1
                else:
                    returns_by_day[d] = returns_by_day.get(d, Decimal("0.00")) + tx.total_amount

        targets = {
            t.target_date: t.target_amount
            for t in self._db.scalars(
                select(SalesTarget).where(
                    SalesTarget.store_id == store_id,
                    SalesTarget.target_date >= start_date,
                    SalesTarget.target_date <= end_date,
                )
            ).all()
        }

        all_dates = sorted(set(gross_by_day) | set(returns_by_day) | set(targets))
        summaries: list[dict[str, Any]] = []
        for d in all_dates:
            gross = gross_by_day.get(d, Decimal("0.00"))
            ret = returns_by_day.get(d, Decimal("0.00"))
            net = gross - ret
            target = targets.get(d)
            variance: Decimal | None = None
            shortfall_pct: Decimal | None = None
            if target is not None:
                variance = net - target
                if target > Decimal("0.00") and net < target:
                    shortfall_pct = (((target - net) / target) * Decimal("100")).quantize(
                        Decimal("0.01")
                    )
                else:
                    shortfall_pct = Decimal("0.00")
            summaries.append(
                {
                    "sale_date": d,
                    "gross_sales_amount": gross,
                    "returns_amount": ret,
                    "net_sales_amount": net,
                    "target_amount": target,
                    "variance": variance,
                    "shortfall_pct": shortfall_pct,
                    "transaction_count": sale_tx_count_by_day.get(d, 0),
                    "has_transaction_counts": d not in aggregate_only_days,
                }
            )
        return summaries

    def get_sku_sales(
        self, *, store_id: uuid.UUID, start_date: date, end_date: date
    ) -> list[dict[str, Any]]:
        if end_date < start_date:
            raise DomainValidationError("end_date must be on or after start_date.")

        skus = {
            s.id: s
            for s in self._db.scalars(
                select(SKU).where(SKU.store_id == store_id).order_by(SKU.sku_code)
            ).all()
        }
        qty_by_sku: dict[uuid.UUID, int] = {sid: 0 for sid in skus}
        amt_by_sku: dict[uuid.UUID, Decimal] = {sid: Decimal("0.00") for sid in skus}

        hist_rows = self._db.scalars(
            select(SalesRecord).where(
                SalesRecord.store_id == store_id,
                SalesRecord.sale_date >= start_date,
                SalesRecord.sale_date <= end_date,
            )
        ).all()
        for r in hist_rows:
            if r.sku_id in qty_by_sku:
                qty_by_sku[r.sku_id] += r.quantity
                amt_by_sku[r.sku_id] += r.total_amount

        store_tz = self._store_tz(store_id)
        pos_txs = self._db.scalars(
            select(POSTransaction)
            .options(selectinload(POSTransaction.items))
            .where(POSTransaction.store_id == store_id)
        ).all()
        for tx in pos_txs:
            d = self._tx_local_date(tx.occurred_at, store_tz)
            if not (start_date <= d <= end_date):
                continue
            sign = 1 if tx.transaction_type == "sale" else -1
            for item in tx.items:
                if item.sku_id in qty_by_sku:
                    qty_by_sku[item.sku_id] += sign * item.quantity
                    amt_by_sku[item.sku_id] += Decimal(sign) * item.line_total

        return [
            {
                "sku_id": sku.id,
                "sku_code": sku.sku_code,
                "sku_name": sku.name,
                "category": sku.category,
                "net_quantity": qty_by_sku[sku.id],
                "net_sales_amount": amt_by_sku[sku.id],
            }
            for sku in skus.values()
        ]

    def upsert_sales_target(
        self,
        *,
        store_id: uuid.UUID,
        target_date: date,
        target_amount: Decimal,
        actor_user_id: uuid.UUID | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        if target_amount < Decimal("0.00"):
            raise DomainValidationError("target_amount cannot be negative.")
        now = simulated_clock_service.get_current_time(self._db, store_id)
        target = self._db.scalar(
            select(SalesTarget).where(
                SalesTarget.store_id == store_id,
                SalesTarget.target_date == target_date,
            )
        )
        if target is None:
            target = SalesTarget(
                store_id=store_id,
                target_date=target_date,
                target_amount=target_amount,
                created_at=now,
                updated_at=now,
            )
            self._db.add(target)
        else:
            target.target_amount = target_amount
            target.updated_at = now
        self._db.flush()

        store = self._db.scalar(select(Store).where(Store.id == store_id))
        audit_service.record_event(
            self._db,
            event_type="pos.sales_target_upserted",
            outcome="success",
            visibility_scope="store_policy_permitted",
            organization_id=store.organization_id if store else None,
            store_id=store_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role,
            target_type="sales_target",
            target_id=str(target.id),
            details={"target_date": target_date.isoformat(), "target_amount": str(target_amount)},
        )
        return {
            "id": target.id,
            "store_id": target.store_id,
            "target_date": target.target_date,
            "target_amount": target.target_amount,
        }

    @staticmethod
    def _serialize_tx(tx: POSTransaction) -> dict[str, Any]:
        return {
            "id": tx.id,
            "store_id": tx.store_id,
            "transaction_ref": tx.transaction_ref,
            "transaction_type": tx.transaction_type,
            "occurred_at": tx.occurred_at,
            "total_amount": tx.total_amount,
            "notes": tx.notes,
            "items": [
                {
                    "id": item.id,
                    "sku_id": item.sku_id,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                    "line_total": item.line_total,
                }
                for item in tx.items
            ],
        }


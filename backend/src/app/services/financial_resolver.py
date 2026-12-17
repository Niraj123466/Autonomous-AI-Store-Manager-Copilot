"""Authoritative FinancialResolver (zero trust in LLM-supplied prices/costs)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.erp import PurchaseOrder
from app.models.sku import SKU
from app.schemas.policy import FinancialResolution


class FinancialResolver:
    """Resolves monetary values authoritatively from PostgreSQL before PolicyEngine.evaluate()."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def resolve(
        self,
        *,
        capability_key: str,
        department: str,
        rw_classification: str,
        side_effect_class: str,
        store_id: uuid.UUID | None,
        validated_arguments: dict[str, Any],
        evaluated_at_utc: datetime,
    ) -> FinancialResolution:
        """Resolve authoritative selling_price, purchase_cost, or unresolved valuation."""
        if rw_classification == "read_only":
            return FinancialResolution(
                valuation_basis="external_authoritative",
                resolved_amount=0.0,
                authoritative_source="read_only_no_commitment",
                resolved_at=evaluated_at_utc,
                calculation_inputs={},
            )

        raw_sku_id = validated_arguments.get("sku_id")
        raw_qty = validated_arguments.get("quantity", 1)
        try:
            qty = int(raw_qty) if raw_qty is not None else 1
        except (TypeError, ValueError):
            qty = 1

        sku_uuid: uuid.UUID | None = None
        if isinstance(raw_sku_id, uuid.UUID):
            sku_uuid = raw_sku_id
        elif isinstance(raw_sku_id, str):
            try:
                sku_uuid = uuid.UUID(raw_sku_id)
            except ValueError:
                sku_uuid = None

        # Procurement / financial commitment / warehouse transfer -> purchase_cost
        is_cost_domain = (
            side_effect_class == "financial_commitment"
            or department in {"procurement_suppliers", "warehouse_supply_chain"}
            or "purchase_order" in capability_key
            or "transfer_stock" in capability_key
        )
        if is_cost_domain and sku_uuid is not None and store_id is not None:
            po_stmt = (
                select(PurchaseOrder)
                .where(
                    PurchaseOrder.store_id == store_id,
                    PurchaseOrder.sku_id == sku_uuid,
                    PurchaseOrder.status != "cancelled",
                )
                .order_by(PurchaseOrder.ordered_at.desc())
                .limit(1)
            )
            po = self.db.execute(po_stmt).scalar_one_or_none()
            if po is not None:
                unit_cost = float(po.unit_cost)
                return FinancialResolution(
                    valuation_basis="purchase_cost",
                    resolved_amount=round(unit_cost * max(qty, 0), 2),
                    authoritative_source=f"purchase_orders:{po.id}",
                    resolved_at=evaluated_at_utc,
                    calculation_inputs={"unit_cost": unit_cost, "quantity": qty},
                )
            return FinancialResolution(
                valuation_basis="unresolved",
                resolved_amount=None,
                authoritative_source=None,
                resolved_at=evaluated_at_utc,
                calculation_inputs={"sku_id": str(sku_uuid), "quantity": qty},
            )

        # Pricing / sales / inventory retail valuation -> selling_price
        if sku_uuid is not None and store_id is not None:
            sku = self.db.execute(
                select(SKU).where(SKU.id == sku_uuid, SKU.store_id == store_id)
            ).scalar_one_or_none()
            if sku is not None:
                unit_price = float(sku.unit_price)
                return FinancialResolution(
                    valuation_basis="selling_price",
                    resolved_amount=round(unit_price * max(qty, 0), 2),
                    authoritative_source=f"skus:{sku.id}",
                    resolved_at=evaluated_at_utc,
                    calculation_inputs={"unit_price": unit_price, "quantity": qty},
                )

        return FinancialResolution(
            valuation_basis="unresolved",
            resolved_amount=None,
            authoritative_source=None,
            resolved_at=evaluated_at_utc,
            calculation_inputs={"quantity": qty},
        )

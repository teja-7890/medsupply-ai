"""Batch-level expiry intelligence: deterministic FEFO projection against forecast demand.

For each facility x medicine, batches are consumed in First-Expiry-First-Out order at the
forecast mean daily demand. Units still in a batch on its expiry date are projected waste.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from .types import Record


def project(batches: pd.DataFrame, daily_mean: dict[tuple[int, int], float], as_of: date) -> pd.DataFrame:
    """Project how much of each batch will be used before it expires.

    Args:
        batches: usable stock, one row per batch.
        daily_mean: forecast mean daily demand per (facility_id, medicine_id).
        as_of: the simulation's "today".

    Returns:
        One row per batch with days_to_expiry, projected_use, projected_waste and waste_value.
    """
    rows: list[Record] = []
    for (facility_id, medicine_id), group in batches.groupby(["facility_id", "medicine_id"]):
        mean_demand = max(daily_mean.get((facility_id, medicine_id), 0.0), 0.0)
        next_use_day = 0.0  # day on which the next unit is consumed
        for _, batch in group.sort_values("expiry_date").iterrows():
            days_to_expiry = (batch.expiry_date - as_of).days
            if days_to_expiry <= 0:
                used, wasted = 0, int(batch.quantity)
            else:
                start = max(next_use_day, 0.0)
                capacity = max(days_to_expiry - start, 0.0) * mean_demand
                use = min(float(batch.quantity), capacity)
                next_use_day = start + (use / mean_demand if mean_demand > 0 else 0.0)
                used, wasted = round(use), round(float(batch.quantity) - use)
            rows.append(
                dict(
                    batch_id=batch.id,
                    facility_id=facility_id,
                    medicine_id=medicine_id,
                    batch_no=batch.batch_no,
                    quantity=int(batch.quantity),
                    expiry_date=batch.expiry_date,
                    days_to_expiry=days_to_expiry,
                    projected_use=used,
                    projected_waste=wasted,
                    unit_cost=batch.unit_cost,
                )
            )
    table = pd.DataFrame(rows)
    if not table.empty:
        table["waste_value"] = (table.projected_waste * table.unit_cost).round(2)
    return table

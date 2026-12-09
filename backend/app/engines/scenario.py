"""Scenario overlays. Transforms are applied to an in-memory copy of the dataset, never to the base data."""

from __future__ import annotations

from ..data.generator import Dataset
from .types import Key, Record


def _add_demand_change(data: Dataset, transform: Record, multipliers: dict[Key, float]) -> None:
    """Multiply demand for the selected facilities (all dispensing ones by default) and medicines."""
    facilities, medicines = data.facilities, data.medicines
    code_to_id = dict(zip(facilities.code, facilities.id, strict=True))
    facility_ids = [code_to_id[code] for code in transform.get("facility_codes") or []] or list(
        facilities[facilities.demand_mult > 0].id
    )
    medicine_ids = list(medicines.id)
    if transform.get("medicine_codes"):
        medicine_ids = list(medicines[medicines.code.isin(transform["medicine_codes"])].id)
    if transform.get("categories"):
        medicine_ids = list(medicines[medicines.category.isin(transform["categories"])].id)
    for facility_id in facility_ids:
        for medicine_id in medicine_ids:
            key = (facility_id, medicine_id)
            multipliers[key] = multipliers.get(key, 1.0) * float(transform.get("multiplier", 1.0))


def _delay_orders(data: Dataset, transform: Record) -> None:
    """Push back every open order from the selected suppliers (all suppliers by default)."""
    delayed = data.orders.supplier_id.isin(transform.get("supplier_ids") or list(data.suppliers.id))
    data.orders.loc[delayed, "delay_days"] = data.orders.loc[delayed, "delay_days"] + int(transform.get("days", 0))


def _lose_stock(data: Dataset, transform: Record) -> None:
    """Destroy a fraction of every batch at the selected facilities (all facilities by default)."""
    code_to_id = dict(zip(data.facilities.code, data.facilities.id, strict=True))
    facility_ids = [code_to_id[code] for code in transform.get("facility_codes") or []] or list(data.facilities.id)
    hit = data.batches.facility_id.isin(facility_ids)
    remaining_share = 1 - float(transform.get("fraction", 0))
    data.batches.loc[hit, "quantity"] = (data.batches.loc[hit, "quantity"] * remaining_share).round().astype(int)


def _receiving_facility(data: Dataset, closed_code: str) -> tuple[int, int]:
    """The closed facility's id and the id of its nearest open, dispensing neighbour."""
    facilities = data.facilities
    closed = dict(zip(facilities.code, facilities.id, strict=True))[closed_code]
    open_ids = facilities[(facilities.demand_mult > 0) & (facilities.id != closed)].id
    routes = data.routes[(data.routes.from_id == closed) & data.routes.to_id.isin(open_ids)]
    return closed, int(routes.sort_values("distance_km").iloc[0].to_id)


def apply_scenario(dataset: Dataset, transforms: list[Record]) -> tuple[Dataset, dict[Key, float], dict[int, int]]:
    """Apply validated transforms to a copy of the dataset.

    Returns:
        The modified copy, demand multipliers per (facility_id, medicine_id), and closures as
        ``{closed_facility_id: receiving_facility_id}``.
    """
    data = dataset.copy()
    multipliers: dict[Key, float] = {}
    closures: dict[int, int] = {}
    for transform in transforms or []:
        kind = transform.get("type")
        if kind == "demand":
            _add_demand_change(data, transform, multipliers)
        elif kind == "supplier_delay":
            _delay_orders(data, transform)
        elif kind == "stock_loss":
            _lose_stock(data, transform)
        elif kind == "closure":
            closed, receiving = _receiving_facility(data, transform["facility_code"])
            closures[closed] = receiving
    return data, multipliers, closures

"""Synthetic healthcare supply-chain data for one fictional district.

All data is simulated. Deterministic for a given seed. Planted demonstration cases:
  1. PHC-3 has ~4 days of Amoxicillin left after a respiratory demand spike (1.8x for 6 days).
  2. CHC-2 holds an Amoxicillin batch expiring in 12 days that it cannot fully use in time;
     its 14-day reserve limits how much it can give, so the optimizer's reserve constraint binds.
  3. MedLife Distributors has a 10-day delay on Amoxicillin deliveries.
  4. PHC-5 is low on ORS (used by the outbreak scenario in the simulator).
  5. PHC-2 had a Paracetamol stockout ~2 months ago (censored demand in history).
  6. PHC-2 has ~3 days of insulin; cold-chain rules block transfers, so an emergency order is needed.

The random generator is shared by the steps below in a fixed order, so the same seed always gives the same data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, SupportsInt

import numpy as np
import pandas as pd

AS_OF = date(2026, 12, 8)  # "today" in the simulation
HISTORY_DAYS = 180
CURRENCY = "INR"

FACILITIES = [
    # code, name, type, lat, lon, demand multiplier
    ("WH-1", "Navgarh District Warehouse", "WAREHOUSE", 22.720, 77.540, 0.0),
    ("DH-1", "Navgarh District Hospital", "DISTRICT_HOSPITAL", 22.700, 77.500, 4.0),
    ("CHC-1", "CHC Sundarpur", "CHC", 22.880, 77.420, 2.0),
    ("CHC-2", "CHC Kheda", "CHC", 22.560, 77.660, 1.25),
    ("PHC-1", "PHC Devgaon", "PHC", 22.950, 77.560, 1.0),
    ("PHC-2", "PHC Kalpi", "PHC", 22.820, 77.300, 0.9),
    ("PHC-3", "PHC Moti Nagar", "PHC", 22.610, 77.760, 1.0),
    ("PHC-4", "PHC Sonpur", "PHC", 22.470, 77.420, 0.8),
    ("PHC-5", "PHC Tirthpura", "PHC", 22.640, 77.280, 1.1),
]

MEDICINES = [
    # code, name, category, unit cost INR, VEN, shelf life days, base daily demand at a PHC, pack size, cold chain
    ("AMX500", "Amoxicillin 500 mg capsule", "Antibiotic", 2.1, "V", 730, 20, 100, 0),
    ("PCM500", "Paracetamol 500 mg tablet", "Analgesic", 0.6, "E", 1095, 60, 100, 0),
    ("ORS", "ORS sachet (WHO formula)", "Rehydration", 5.0, "V", 730, 15, 50, 0),
    ("ZNC20", "Zinc 20 mg dispersible tablet", "Rehydration", 0.9, "V", 730, 12, 100, 0),
    ("MET500", "Metformin 500 mg tablet", "Antidiabetic", 0.8, "E", 1095, 40, 100, 0),
    ("AML5", "Amlodipine 5 mg tablet", "Antihypertensive", 0.7, "E", 1095, 30, 100, 0),
    ("INSR", "Insulin regular 40 IU/ml, 10 ml vial", "Antidiabetic", 160.0, "V", 540, 0.8, 1, 1),
    ("OXY10", "Oxytocin 10 IU injection", "Obstetric", 12.0, "V", 540, 0.6, 10, 1),
    ("ACT", "Artemether-lumefantrine tablet pack", "Antimalarial", 18.0, "V", 730, 3, 10, 0),
    ("SAL100", "Salbutamol 100 mcg inhaler", "Respiratory", 110.0, "E", 730, 0.8, 1, 0),
    ("IFA", "Iron + folic acid tablet", "Supplement", 0.3, "E", 1095, 50, 100, 0),
    ("CTX", "Ceftriaxone 1 g injection", "Antibiotic", 35.0, "V", 730, 2, 10, 0),
]

SUPPLIERS = [
    # id, name, lead mean, lead sd, is_emergency, price multiplier
    (1, "MedLife Distributors", 7.0, 2.0, 0, 1.0),
    (2, "Shree Pharma Supply", 9.0, 2.5, 0, 0.97),
    (3, "RapidMed Emergency Supply", 2.0, 0.5, 1, 1.5),
]

MIN_RESERVE_DAYS = 14
TARGET_COVER_DAYS = 14


@dataclass
class Dataset:
    """All tables of one synthetic district. Engines only ever read copies of it."""

    as_of: date
    facilities: pd.DataFrame
    medicines: pd.DataFrame
    suppliers: pd.DataFrame
    batches: pd.DataFrame
    consumption: pd.DataFrame
    orders: pd.DataFrame
    routes: pd.DataFrame
    events: list[dict[str, str]] = field(default_factory=list)

    def copy(self) -> Dataset:
        """Deep-enough copy for scenario overlays: every table is copied, so the original is never mutated."""
        return Dataset(
            as_of=self.as_of,
            facilities=self.facilities.copy(),
            medicines=self.medicines.copy(),
            suppliers=self.suppliers.copy(),
            batches=self.batches.copy(),
            consumption=self.consumption.copy(),
            orders=self.orders.copy(),
            routes=self.routes.copy(),
            events=list(self.events),
        )


ROAD_FACTOR = 1.3  # road distance vs straight line
SPEED_KMH = 35.0
NB_SHAPE = 8.0  # negative-binomial dispersion of daily demand
WEEKDAY_FACTOR = np.array([1.15, 1.08, 1.02, 1.0, 1.05, 0.95, 0.6])  # Monday .. Sunday
ORDER_COVER_DAYS = 21  # open orders cover three weeks of demand


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in kilometres."""
    earth_radius = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi, d_lambda = phi2 - phi1, math.radians(lon2 - lon1)
    haversine = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * earth_radius * math.asin(math.sqrt(haversine))


def _reference_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Facilities, medicines and suppliers as DataFrames with integer ids."""
    facilities = pd.DataFrame(FACILITIES, columns=["code", "name", "type", "lat", "lon", "demand_mult"])
    facilities.insert(0, "id", range(1, len(facilities) + 1))
    facilities["has_cold_chain"] = facilities["type"].isin(["WAREHOUSE", "DISTRICT_HOSPITAL", "CHC"]).astype(int)
    medicine_columns = ["code", "name", "category", "unit_cost", "ven", "shelf_life_days", "base_daily", "pack_size"]
    medicines = pd.DataFrame(MEDICINES, columns=[*medicine_columns, "cold_chain"])
    medicines.insert(0, "id", range(1, len(medicines) + 1))
    suppliers = pd.DataFrame(SUPPLIERS, columns=["id", "name", "lead_mean", "lead_sd", "is_emergency", "price_mult"])
    return facilities, medicines, suppliers


def _routes(facilities: pd.DataFrame) -> pd.DataFrame:
    """Every directed facility pair with distance, travel time, cost and cold-chain capability."""
    routes = []
    for origin in facilities.itertuples():
        for destination in facilities.itertuples():
            if origin.id == destination.id:
                continue
            km = round(_haversine_km(origin.lat, origin.lon, destination.lat, destination.lon) * ROAD_FACTOR, 1)
            routes.append(
                dict(
                    from_id=origin.id,
                    to_id=destination.id,
                    distance_km=km,
                    travel_hours=round(km / SPEED_KMH + 0.5, 2),
                    cost_per_unit=0.15,
                    fixed_cost=round(400 + 14 * km, 0),
                    cold_chain=int(origin.has_cold_chain and destination.has_cold_chain),
                )
            )
    return pd.DataFrame(routes)


def _daily_rate(
    base: float, day_index: int, day: date, trend: float, facility_code: str, medicine_code: str, category: str
) -> float:
    """True mean demand on one day: weekday profile, trend, seasonal bump and the planted spike."""
    rate = base * WEEKDAY_FACTOR[day.weekday()] * (1 + trend * day_index)
    if category in ("Antibiotic", "Respiratory") and day_index > HISTORY_DAYS - 60:  # seasonal respiratory bump
        rate *= 1.1
    if facility_code == "PHC-3" and medicine_code == "AMX500" and day_index >= HISTORY_DAYS - 6:  # planted spike
        rate *= 1.8
    return float(rate)


def _consumption(rng: np.random.Generator, facilities: pd.DataFrame, medicines: pd.DataFrame) -> pd.DataFrame:
    """180 days of daily dispensing per facility x medicine (the warehouse does not dispense).

    `true_mean` is the generator's hidden demand rate. It is used ONLY to measure the irreducible noise floor in the
    forecast evaluation, never by the forecasting or risk engines.
    """
    days = [AS_OF - timedelta(days=HISTORY_DAYS - offset) for offset in range(HISTORY_DAYS)]  # ends yesterday
    rows = []
    for facility in facilities[facilities.demand_mult > 0].itertuples():
        for medicine in medicines.itertuples():
            base = medicine.base_daily * facility.demand_mult * rng.uniform(0.8, 1.2)
            trend = rng.uniform(-0.0008, 0.0012)
            for day_index, day in enumerate(days):
                rate = _daily_rate(base, day_index, day, trend, facility.code, medicine.code, medicine.category)
                qty = int(rng.negative_binomial(NB_SHAPE, NB_SHAPE / (NB_SHAPE + rate))) if rate > 0 else 0
                stocked_out = 0
                planted_stockout = HISTORY_DAYS - 62 <= day_index < HISTORY_DAYS - 56
                if facility.code == "PHC-2" and medicine.code == "PCM500" and planted_stockout:
                    qty, stocked_out = 0, 1  # planted censored demand: a stockout two months ago
                rows.append((facility.id, medicine.id, day, qty, stocked_out, rate))
    return pd.DataFrame(rows, columns=["facility_id", "medicine_id", "date", "qty", "stocked_out", "true_mean"])


class _BatchBook:
    """Collects stock batches with sequential ids and batch numbers."""

    def __init__(self, medicines: pd.DataFrame) -> None:
        self.medicines = medicines.set_index("id")
        self.rows: list[dict[str, Any]] = []
        self.next_id = 1

    def add(
        self, facility_id: int, medicine_id: int, qty: float, expiry_days: SupportsInt, received_days_ago: int = 30
    ) -> None:
        """Append one batch; `expiry_days` counts from the as-of date."""
        medicine = self.medicines.loc[medicine_id]
        self.rows.append(
            dict(
                id=self.next_id,
                facility_id=facility_id,
                medicine_id=medicine_id,
                batch_no=f"{medicine.code}-{24000 + self.next_id}",
                quantity=int(max(qty, 0)),
                received_date=AS_OF - timedelta(days=received_days_ago),
                expiry_date=AS_OF + timedelta(days=int(expiry_days)),
                unit_cost=float(medicine.unit_cost),
            )
        )
        self.next_id += 1

    def clear(self, facility_id: int, medicine_id: int) -> None:
        """Remove the generated batches of one facility x medicine before planting a demo case."""
        self.rows = [
            batch for batch in self.rows if (batch["facility_id"], batch["medicine_id"]) != (facility_id, medicine_id)
        ]


def _stock(
    rng: np.random.Generator, facilities: pd.DataFrame, medicines: pd.DataFrame, recent_mean: pd.Series
) -> _BatchBook:
    """Random stock: 1-2 batches per facility x medicine; the warehouse holds district-level stock."""
    book = _BatchBook(medicines)
    for facility in facilities.itertuples():
        for medicine in medicines.itertuples():
            if facility.code == "WH-1":
                if medicine.code == "AMX500":
                    continue  # the warehouse is out of amoxicillin, awaiting the delayed delivery
                district = recent_mean.xs(medicine.id, level="medicine_id").sum()
                cover = rng.uniform(20, 40)
                book.add(facility.id, medicine.id, district * cover * 0.6, rng.integers(200, 600))
                book.add(facility.id, medicine.id, district * cover * 0.4, rng.integers(300, 700))
                continue
            cover = rng.uniform(14, 55)
            if medicine.code == "AMX500" and facility.code in ("DH-1", "CHC-1"):
                cover = rng.uniform(15, 18)  # demo: only CHC-2 has releasable amoxicillin
            total = recent_mean.get((facility.id, medicine.id), 0) * cover
            if medicine.pack_size == 1 or total < 30:
                book.add(facility.id, medicine.id, math.ceil(total) + 2, rng.integers(120, 500))
            else:
                share = rng.uniform(0.35, 0.65)
                book.add(facility.id, medicine.id, total * share, rng.integers(60, 400))
                book.add(facility.id, medicine.id, total * (1 - share), rng.integers(250, 650))
    return book


def _plant_demo_cases(
    book: _BatchBook, facility_id: dict[str, int], medicine_id: dict[str, int], recent_mean: pd.Series
) -> None:
    """Overwrite a few stock positions so the demonstration cases described in the module docstring exist."""
    phc3, chc2, phc5, phc2, dh1 = (facility_id[code] for code in ("PHC-3", "CHC-2", "PHC-5", "PHC-2", "DH-1"))
    amoxicillin, ors, insulin, oxytocin = (medicine_id[code] for code in ("AMX500", "ORS", "INSR", "OXY10"))
    book.clear(phc3, amoxicillin)  # 1: ~4 days of amoxicillin at spiked demand
    book.add(phc3, amoxicillin, 140, 210)
    book.clear(chc2, amoxicillin)  # 2: a batch expiring in 12 days that CHC-2 cannot fully use
    book.add(chc2, amoxicillin, 520, 12, received_days_ago=700)
    book.add(chc2, amoxicillin, 130, 420)
    book.clear(phc5, ors)  # 4: ~6 days of ORS
    book.add(phc5, ors, recent_mean.get((phc5, ors), 16) * 6, 300)
    book.clear(phc2, insulin)  # 6: ~3 days of insulin; PHC routes are not cold-chain capable
    book.add(phc2, insulin, 1, 200)
    book.add(dh1, oxytocin, 160, 20, received_days_ago=500)  # near-expiry oxytocin at the hospital


def _orders(
    rng: np.random.Generator, facilities: pd.DataFrame, medicines: pd.DataFrame, recent_mean: pd.Series
) -> pd.DataFrame:
    """Open purchase orders: about a quarter of items, plus the planted delayed amoxicillin deliveries."""
    orders: list[dict[str, Any]] = []
    for facility in facilities.itertuples():
        for medicine in medicines.itertuples():
            if facility.code == "PHC-2" and medicine.code == "INSR":
                continue  # demo case 6 has no order coming
            planted = medicine.code == "AMX500" and facility.code in ("PHC-3", "WH-1")
            if not (rng.random() < 0.25 or planted):
                continue
            daily = (
                recent_mean.xs(medicine.id, level="medicine_id").sum()
                if facility.code == "WH-1"
                else max(recent_mean.get((facility.id, medicine.id), 20), 1)
            )
            qty = int(math.ceil(daily * ORDER_COVER_DAYS / medicine.pack_size) * medicine.pack_size)
            supplier, expected, delay = (1 if medicine.id % 2 == 1 else 2), int(rng.integers(3, 12)), 0
            if planted:
                supplier, expected, delay = 1, 3, 10  # demo case 3: MedLife is 10 days late
            orders.append(
                dict(
                    id=len(orders) + 1,
                    supplier_id=supplier,
                    facility_id=facility.id,
                    medicine_id=medicine.id,
                    quantity=qty,
                    order_date=AS_OF - timedelta(days=4),
                    expected_day=expected,
                    delay_days=delay,
                    status="DELAYED" if delay else "ORDERED",
                )
            )
    return pd.DataFrame(orders)


EVENTS = [
    dict(
        type="SUPPLIER_DELAY",
        supplier="MedLife Distributors",
        medicine="Amoxicillin 500 mg capsule",
        detail="Deliveries delayed 10 days (planted demo case)",
    ),
    dict(
        type="DEMAND_SURGE",
        facility="PHC Moti Nagar",
        medicine="Amoxicillin 500 mg capsule",
        detail="Respiratory cases: demand ~1.8x for the last 6 days (planted demo case)",
    ),
]


def generate(seed: int = 42) -> Dataset:
    """Build the whole synthetic district for a seed (same seed, same data)."""
    rng = np.random.default_rng(seed)
    facilities, medicines, suppliers = _reference_tables()
    facility_id = dict(zip(facilities.code, facilities.id, strict=True))
    medicine_id = dict(zip(medicines.code, medicines.id, strict=True))
    consumption = _consumption(rng, facilities, medicines)
    last_4_weeks = consumption[consumption.date >= AS_OF - timedelta(days=28)]
    recent_mean = last_4_weeks.groupby(["facility_id", "medicine_id"]).qty.mean()
    book = _stock(rng, facilities, medicines, recent_mean)
    _plant_demo_cases(book, facility_id, medicine_id, recent_mean)
    batches = pd.DataFrame(book.rows).sort_values(["facility_id", "medicine_id", "expiry_date"]).reset_index(drop=True)
    orders = _orders(rng, facilities, medicines, recent_mean)
    return Dataset(
        AS_OF,
        facilities,
        medicines,
        suppliers,
        batches,
        consumption,
        orders,
        _routes(facilities),
        [dict(event) for event in EVENTS],
    )

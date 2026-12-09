"""The shared state of one pipeline run, indexed once and passed to every step."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from ..data.generator import Dataset
from . import montecarlo as mc
from .types import Key, Record


def series_seed(facility_id: int, medicine_id: int) -> int:
    """Fixed random seed per facility x medicine, so every policy sees the same demand paths."""
    return 1_000_003 * int(facility_id) + 7_919 * int(medicine_id) + 17


@dataclass
class RunContext:
    """Everything one run needs, computed once and shared by the steps below."""

    dataset: Dataset
    as_of: date
    facilities: pd.DataFrame  # indexed by facility id
    medicines: pd.DataFrame  # indexed by medicine id
    suppliers: pd.DataFrame  # indexed by supplier id
    batches_by_key: dict[Key, pd.DataFrame]
    forecasts: dict[Key, Record] = field(default_factory=dict)  # mu (daily means), k (dispersion), anomaly, ...
    arrivals: dict[Key, list[Record]] = field(default_factory=dict)
    simulations: dict[Key, mc.SeriesResult] = field(default_factory=dict)
    daily_mean: dict[Key, float] = field(default_factory=dict)
    closures: dict[int, int] = field(default_factory=dict)

    def batches(self, key: Key) -> pd.DataFrame:
        """Usable (unexpired, non-empty) batches of one facility x medicine."""
        return self.batches_by_key.get(key, _EMPTY_BATCHES)

    def usable(self, key: Key) -> int:
        """Units of usable stock of one facility x medicine."""
        return int(self.batches(key).quantity.sum())

    def demand_sd(self, key: Key) -> float:
        """Standard deviation of daily demand under the fitted negative binomial."""
        mean = self.daily_mean[key]
        return math.sqrt(mean + mean * mean / self.forecasts[key]["k"]) if mean > 0 else 0.0

    def mc_input(
        self,
        key: Key,
        extra_batches: Iterable[tuple[float, float]] = (),
        remove: dict[int, int] | None = None,
        extra_arrivals: Iterable[tuple[float, float, float, float]] = (),
    ) -> mc.SeriesInput:
        """Build the Monte Carlo input for one series, optionally with planned transfers applied."""
        remove = remove or {}
        batches: list[tuple[float, float]] = [
            (int(batch.quantity) - remove.get(int(batch.id), 0), int(batch.expiry_day))
            for batch in self.batches(key).itertuples()
        ]
        batches += list(extra_batches)
        arrivals = [
            (arrival["qty"], arrival["day"], arrival["sd"], arrival["expiry_day"])
            for arrival in self.arrivals.get(key, [])
        ]
        arrivals += list(extra_arrivals)
        forecast = self.forecasts[key]
        return mc.SeriesInput(
            key=key, mu=forecast["mu"], k=forecast["k"], batches=batches, arrivals=arrivals, seed=series_seed(*key)
        )


_EMPTY_BATCHES = pd.DataFrame(columns=["id", "batch_no", "quantity", "expiry_day"])


def build_context(scenario_data: Dataset, closures: dict[int, int]) -> RunContext:
    """Index the scenario dataset for the steps below (usable batches by series, lookups by id)."""
    as_of = scenario_data.as_of
    usable = scenario_data.batches[scenario_data.batches.quantity > 0].copy()
    usable["expiry_day"] = usable.expiry_date.map(lambda expiry: (expiry - as_of).days)
    usable = usable[usable.expiry_day > 0]
    by_key = {
        (int(facility_id), int(medicine_id)): group
        for (facility_id, medicine_id), group in usable.groupby(["facility_id", "medicine_id"])
    }
    return RunContext(
        dataset=scenario_data,
        as_of=as_of,
        facilities=scenario_data.facilities.set_index("id"),
        medicines=scenario_data.medicines.set_index("id"),
        suppliers=scenario_data.suppliers.set_index("id"),
        batches_by_key=by_key,
        closures=closures,
    )

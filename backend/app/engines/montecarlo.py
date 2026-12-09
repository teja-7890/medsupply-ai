"""Monte Carlo inventory simulation shared by the risk engine, optimizer checks and crisis simulator.

For one facility x medicine it simulates N demand paths over H days:
  - daily demand ~ NegativeBinomial(mean = forecast_t * multiplier_t, shape = k)
  - stock is held as batches; each day expired batches are written off, then demand is served FEFO
  - scheduled arrivals land on a sampled day (mean + supplier noise)
Demand is drawn first from a seed fixed per series, so different policies evaluated on the same
series see the same demand paths (common random numbers).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

N_PATHS = 1000
HORIZON = 30
CRISIS_DAYS = 14  # the simulator scores policies on the first two weeks
EPS = 1e-9


@dataclass
class SeriesInput:
    """Everything the simulation needs for one facility x medicine."""

    key: tuple[int, int]
    mu: np.ndarray  # (H,) mean daily demand
    k: float  # negative-binomial shape (smaller = more variable)
    batches: list[tuple[float, float]]  # [(qty, expiry_day)], expiry_day = days from today
    arrivals: list[tuple[float, float, float, float]] = field(default_factory=list)  # [(qty, mean_day, sd_day, expiry)]
    seed: int = 0


@dataclass
class SeriesResult:
    """Per-path outcomes and stock percentiles of one simulation."""

    first_stockout: np.ndarray  # (N,) day index of first unmet demand, H if none
    stockout_days: np.ndarray  # (N,)
    unmet: np.ndarray  # (N,)
    waste: np.ndarray  # (N,)
    stock_p10: np.ndarray  # (H,)
    stock_p50: np.ndarray
    stock_p90: np.ndarray
    stockout_days_14: np.ndarray  # (N,) within the first 14 days
    unmet_14: np.ndarray

    def p_stockout(self, days: int) -> float:
        """Share of paths that run out of stock within `days` days."""
        return float((self.first_stockout < days).mean())


@dataclass
class _Layers:
    """Stock layers (on-hand batches and scheduled arrivals) sorted by expiry for FEFO dispensing."""

    qty: np.ndarray  # (B,) units per layer
    expiry: np.ndarray  # (B,) day the layer expires
    arrive: np.ndarray  # (N, B) day the layer becomes available on each path (0 for on-hand stock)


def _layers(series: SeriesInput, rng: np.random.Generator, n_paths: int) -> _Layers | None:
    """Collect on-hand batches and arrivals; arrival days are sampled per path. None if there is no stock at all."""
    quantities: list[float] = []
    expiries: list[float] = []
    available_from: list[np.ndarray] = []
    for qty, expiry_day in series.batches:
        if qty > 0:
            quantities.append(float(qty))
            expiries.append(float(expiry_day))
            available_from.append(np.zeros(n_paths))
    for qty, mean_day, sd_day, expiry_day in series.arrivals:
        if qty > 0:
            jitter = mean_day + rng.normal(0, sd_day, n_paths) if sd_day > 0 else np.full(n_paths, mean_day)
            quantities.append(float(qty))
            expiries.append(float(expiry_day))
            available_from.append(np.maximum(np.rint(jitter), 0))
    if not quantities:
        return None
    order = np.argsort(expiries, kind="stable")
    return _Layers(np.array(quantities)[order], np.array(expiries)[order], np.stack(available_from, 1)[:, order])


def _without_stock(demand: np.ndarray, horizon: int) -> SeriesResult:
    """Every day with demand is a stockout day when there is no stock and nothing arriving."""
    n_paths = demand.shape[0]
    has_demand = demand > 0
    zeros = np.zeros(horizon)
    return SeriesResult(
        first_stockout=np.where(has_demand.any(1), np.argmax(has_demand, 1), horizon),
        stockout_days=has_demand.sum(1).astype(float),
        unmet=demand.sum(1),
        waste=np.zeros(n_paths),
        stock_p10=zeros,
        stock_p50=zeros,
        stock_p90=zeros,
        stockout_days_14=has_demand[:, :CRISIS_DAYS].sum(1).astype(float),
        unmet_14=demand[:, :CRISIS_DAYS].sum(1),
    )


def _serve(demand: np.ndarray, layers: _Layers, horizon: int) -> SeriesResult:
    """Day by day: write off expired layers, then serve demand first-expiry-first-out."""
    n_paths = demand.shape[0]
    remaining = np.broadcast_to(layers.qty, (n_paths, len(layers.qty))).copy()
    waste, unmet, stockout_days, stockout_days_14, unmet_14 = (np.zeros(n_paths) for _ in range(5))
    first_stockout = np.full(n_paths, horizon)
    stock = np.zeros((n_paths, horizon))
    for day in range(horizon):
        arrived = layers.arrive <= day
        expired = layers.expiry <= day
        if expired.any():
            waste += (remaining[:, expired] * arrived[:, expired]).sum(1)
            remaining[:, expired] = np.where(arrived[:, expired], 0.0, remaining[:, expired])
        short_by = demand[:, day].copy()
        for layer in range(len(layers.qty)):
            take = np.minimum(short_by, remaining[:, layer] * arrived[:, layer])
            remaining[:, layer] -= take
            short_by -= take
        stocked_out = short_by > EPS
        unmet += short_by
        stockout_days += stocked_out
        if day < CRISIS_DAYS:
            stockout_days_14 += stocked_out
            unmet_14 += short_by
        first_stockout = np.where(stocked_out & (first_stockout == horizon), day, first_stockout)
        stock[:, day] = (remaining * arrived).sum(1)
    p10, p50, p90 = np.percentile(stock, [10, 50, 90], axis=0)
    return SeriesResult(first_stockout, stockout_days, unmet, waste, p10, p50, p90, stockout_days_14, unmet_14)


def run(series: SeriesInput, n_paths: int = N_PATHS, horizon: int = HORIZON) -> SeriesResult:
    """Simulate `n_paths` demand paths over `horizon` days for one series.

    Demand is drawn before any arrival noise from a per-series seed, so two policies simulated on the same series
    face identical demand (common random numbers) and their difference is not sampling noise.
    """
    rng = np.random.default_rng(series.seed)
    mean = np.clip(series.mu[:horizon], EPS, None)
    shape = max(series.k, 1e-3)
    demand = rng.negative_binomial(shape, np.broadcast_to(shape / (shape + mean), (n_paths, horizon))).astype(float)
    demand[:, mean <= 1e-8] = 0.0
    layers = _layers(series, rng, n_paths)
    return _without_stock(demand, horizon) if layers is None else _serve(demand, layers, horizon)

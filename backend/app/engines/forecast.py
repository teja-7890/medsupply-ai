"""Demand forecasting: transparent baselines, backtest-based model selection, dispersion fit.

Methods compared (rolling-origin backtest, 7-day horizon, 4 weekly origins):
  - seasonal_naive : same weekday last week
  - ma28           : 28-day moving average x weekday profile
  - ewma           : exponentially weighted mean (half-life 7 days) x weekday profile
The method with the lowest overall WAPE becomes the champion used by the pipeline.
Days flagged as stocked out are censored: they are excluded from every demand estimate.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from itertools import pairwise

import numpy as np
import pandas as pd
from scipy.stats import nbinom

from .types import Key, Record

METHODS = ("seasonal_naive", "ma28", "ewma")
INTERVAL = (0.1, 0.9)  # the 80% prediction interval checked for coverage
COVER_LEVELS = (2, 4, 6, 8, 10)  # days of cover tested in the stockout-probability calibration
CALIBRATION_EDGES = (0, 0.1, 0.3, 0.5, 0.7, 0.9, 1.0001)
CALIBRATION_PATHS = 2000


def _weekday_profile(history: pd.Series) -> np.ndarray:
    """Demand on each weekday (Monday = 0) relative to the mean over the last 12 weeks."""
    tail = history.dropna().iloc[-84:]
    if tail.empty or tail.mean() == 0:
        return np.ones(7)
    by_weekday = tail.groupby(tail.index.map(lambda day: day.weekday())).mean()
    profile = np.array([by_weekday.get(weekday, tail.mean()) for weekday in range(7)]) / tail.mean()
    return np.where(profile > 0, profile, 1.0)


def _level(history: pd.Series, method: str) -> float:
    """Current daily demand level under one method, ignoring censored days."""
    clean = history.dropna()
    if clean.empty:
        return 0.0
    if method == "ma28":
        return float(clean.iloc[-28:].mean())
    if method == "ewma":
        return float(clean.ewm(halflife=7).mean().iloc[-1])
    return float(clean.iloc[-7:].mean())


def predict(history: pd.Series, method: str, horizon_dates: Sequence[date]) -> np.ndarray:
    """Mean demand per future date from a daily demand series indexed by date (NaN = censored day)."""
    if method == "seasonal_naive":
        filled = history.ffill().fillna(0)
        last_week = filled.iloc[-7:]
        by_weekday = {day.weekday(): qty for day, qty in last_week.items()}
        return np.array([by_weekday.get(day.weekday(), last_week.mean()) for day in horizon_dates], dtype=float)
    profile = _weekday_profile(history)
    level = _level(history, method)
    return np.array([level * profile[day.weekday()] for day in horizon_dates], dtype=float)


def _with_censoring(consumption: pd.DataFrame) -> pd.DataFrame:
    """Consumption with a `demand` column that is NaN on stocked-out days (dispensing understates demand)."""
    table = consumption.copy()
    table["demand"] = table["qty"].where(table["stocked_out"] == 0)
    return table


def series_matrix(consumption: pd.DataFrame) -> dict[tuple[int, int], pd.Series]:
    """Demand series per (facility_id, medicine_id), with NaN on censored (stocked-out) days."""
    return {
        key: group.set_index("date")["demand"].astype(float)
        for key, group in _with_censoring(consumption).groupby(["facility_id", "medicine_id"])
    }


def _windows(history: pd.Series, origins: int, horizon: int) -> list[tuple[int, pd.Series, pd.Series]]:
    """Rolling-origin splits, oldest first: (cut-off index, training data, held-out week)."""
    splits = []
    for origin in range(origins, 0, -1):
        cut = len(history) - origin * horizon
        splits.append((cut, history.iloc[:cut], history.iloc[cut : cut + horizon]))
    return splits


@dataclass
class _BacktestTotals:
    """Absolute errors per method and the matching actual demand, summed over held-out days."""

    abs_error: dict[str, float] = field(default_factory=lambda: dict.fromkeys(METHODS, 0.0))
    actual: float = 0.0
    naive_mae_scale: float = 0.0
    points: int = 0


def _score_series(history: pd.Series, origins: int, horizon: int, totals: _BacktestTotals) -> dict[str, float]:
    """Backtest every method on one series; add its errors to `totals` and return its own WAPE per method."""
    series_error = dict.fromkeys(METHODS, 0.0)
    series_actual = 0.0
    for _, train, test in _windows(history, origins, horizon):
        observed = test.notna().values
        if observed.sum() == 0:
            continue
        for method in METHODS:
            forecast = predict(train, method, list(test.index))
            error = np.abs(forecast[observed] - test.values[observed]).sum()
            totals.abs_error[method] += error
            series_error[method] += error
        actual = test.values[observed].sum()
        totals.actual += actual
        series_actual += actual
        totals.points += int(observed.sum())
        # in-sample one-step seasonal naive MAE for MASE scaling
        seen = train.dropna()
        if len(seen) > 7:
            totals.naive_mae_scale += np.abs(seen.values[7:] - seen.values[:-7]).mean() * observed.sum()
    return {method: (series_error[method] / series_actual if series_actual > 0 else np.nan) for method in METHODS}


def backtest(series: dict[Key, pd.Series], origins: int = 4, horizon: int = 7) -> Record:
    """Rolling-origin backtest. Returns overall metrics per method and per-series WAPE of each method."""
    totals = _BacktestTotals()
    per_series = {key: _score_series(history, origins, horizon, totals) for key, history in series.items()}
    overall: list[Record] = [
        dict(
            method=method,
            mae=round(totals.abs_error[method] / max(totals.points, 1), 3),
            wape=round(totals.abs_error[method] / totals.actual, 4) if totals.actual else None,
            mase=round(totals.abs_error[method] / totals.naive_mae_scale, 3) if totals.naive_mae_scale else None,
        )
        for method in METHODS
    ]
    champion = min(overall, key=lambda row: row["wape"])["method"]
    return dict(
        methods=overall,
        champion=champion,
        per_series=per_series,
        origins=origins,
        horizon_days=horizon,
        series_count=len(series),
    )


def dispersion(history: pd.Series, mean: float) -> float:
    """Negative-binomial shape k from recent variance: var = mean + mean^2/k. Clipped to [2, 200]."""
    clean = history.dropna().iloc[-56:]
    if len(clean) < 14 or mean <= 0:
        return 10.0
    residual = clean.values - clean.rolling(7, min_periods=1).mean().values
    variance = max(float(np.var(residual)) + mean * 0.0, 1e-6)
    excess = variance - mean
    if excess <= 0:
        return 200.0
    return float(np.clip(mean * mean / excess, 2.0, 200.0))


def anomaly(history: pd.Series) -> Record:
    """Robust z-score of recent days vs 28-day median/MAD, plus 7-day vs 28-day level ratio."""
    clean = history.dropna()
    if len(clean) < 35:
        return dict(flag=False, max_z=0.0, ratio=1.0)
    baseline = clean.iloc[-35:-7]
    median = float(baseline.median())
    mad = float((baseline - median).abs().median()) * 1.4826 or 1.0
    recent = clean.iloc[-7:]
    z_scores = ((recent - median) / mad).values
    ratio = float(recent.mean() / baseline.mean()) if baseline.mean() > 0 else 1.0
    flag = bool((np.abs(z_scores) > 3.5).sum() >= 2 or ratio > 1.4)
    return dict(flag=flag, max_z=round(float(np.max(z_scores)), 2), ratio=round(ratio, 2))


@dataclass
class _AuditTotals:
    """Running totals of the accuracy audit over every series and held-out week."""

    champion_error: float = 0.0
    oracle_error: float = 0.0
    actual: float = 0.0
    inside_interval: int = 0
    days: int = 0
    probabilities: list[float] = field(default_factory=list)
    outcomes: list[float] = field(default_factory=list)


def _audit_week(
    totals: _AuditTotals, rng: np.random.Generator, forecast: np.ndarray, train: pd.Series, observed: np.ndarray
) -> None:
    """Score one held-out week: interval coverage, and P(demand > stock) against what actually happened."""
    shape = dispersion(train, float(forecast.mean()))
    success = shape / (shape + np.maximum(forecast, 1e-9))
    low, high = nbinom.ppf(INTERVAL[0], shape, success), nbinom.ppf(INTERVAL[1], shape, success)
    totals.inside_interval += int(((observed >= low) & (observed <= high)).sum())
    totals.days += len(observed)
    if forecast.sum() <= 0:
        return
    weekly_demand = rng.negative_binomial(shape, np.broadcast_to(success, (CALIBRATION_PATHS, len(observed)))).sum(1)
    for cover in COVER_LEVELS:
        stock = cover * forecast.mean()
        totals.probabilities.append(float((weekly_demand > stock).mean()))
        totals.outcomes.append(float(observed.sum() > stock))


def _calibration(probabilities: np.ndarray, outcomes: np.ndarray) -> Record:
    """Brier score against a no-skill baseline, and predicted vs observed rates per probability bin."""
    brier = float(np.mean((probabilities - outcomes) ** 2))
    no_skill = float(np.mean((outcomes.mean() - outcomes) ** 2))
    bins = []
    for low, high in pairwise(CALIBRATION_EDGES):
        in_bin = (probabilities >= low) & (probabilities < high)
        if in_bin.sum():
            bins.append(
                dict(
                    range=f"{low:.0%}-{min(high, 1):.0%}",
                    cases=int(in_bin.sum()),
                    predicted=round(float(probabilities[in_bin].mean()), 3),
                    observed=round(float(outcomes[in_bin].mean()), 3),
                )
            )
    return dict(
        cases=len(probabilities),
        brier=round(brier, 4),
        no_skill_brier=round(no_skill, 4),
        brier_skill_score=round(1 - brier / no_skill, 3) if no_skill else None,
        bins=bins,
    )


def accuracy_audit(
    consumption: pd.DataFrame, champion: str, origins: int = 4, horizon: int = 7, seed: int = 11
) -> Record:
    """Three checks that the numbers can be trusted.

    All are measured on held-out weeks, using only data from before each cut-off:

    1. Noise floor: the generator's hidden true demand rate, used as a forecast, gives the lowest error any
       method could reach on this data. The champion's WAPE is reported against it.
    2. Interval coverage: share of held-out days inside the negative-binomial 10-90% interval (nominal 80%).
    3. Stockout-probability calibration: for each series and cut-off, five stock levels (2-10 days of cover)
       are set; the engine's P(7-day demand > stock) is compared with what actually happened in the held-out
       week. Reported as reliability bins and Brier score vs a no-skill baseline.
    """
    rng = np.random.default_rng(seed)
    table = _with_censoring(consumption)
    has_truth = "true_mean" in table
    totals = _AuditTotals()
    for _, group in table.groupby(["facility_id", "medicine_id"]):
        indexed = group.set_index("date")
        history = indexed["demand"].astype(float)
        for cut, train, test in _windows(history, origins, horizon):
            if test.notna().values.sum() < horizon:
                continue
            forecast = predict(train, champion, list(test.index))
            observed = test.values
            totals.champion_error += np.abs(forecast - observed).sum()
            totals.actual += observed.sum()
            if has_truth:
                truth = indexed["true_mean"].iloc[cut : cut + horizon].values
                totals.oracle_error += np.abs(truth - observed).sum()
            _audit_week(totals, rng, forecast, train, observed)
    champion_wape = totals.champion_error / totals.actual
    result = dict(
        champion=champion,
        champion_wape=round(champion_wape, 4),
        interval_coverage=round(totals.inside_interval / max(totals.days, 1), 3),
        interval_nominal=INTERVAL[1] - INTERVAL[0],
        stockout_calibration=_calibration(np.array(totals.probabilities), np.array(totals.outcomes)),
    )
    if has_truth:
        floor = totals.oracle_error / totals.actual
        result.update(noise_floor_wape=round(floor, 4), gap_to_floor=round(champion_wape / floor - 1, 3))
    return result

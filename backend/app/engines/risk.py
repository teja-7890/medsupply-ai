"""Risk steps of a run: forecast demand, schedule open orders, simulate stock and build the risk table."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import forecast as fc
from . import montecarlo as mc
from .run_context import RunContext
from .types import Key, Record

HORIZON = mc.HORIZON
SPIKE_RATIO = 1.3  # a detected spike this large moves the forecast to the post-spike level
WAREHOUSE_ISSUE_SHARE = 0.5  # assumption: the warehouse issues ~50% of district consumption per day


def _series_forecast(history: pd.Series, champion: str, horizon_dates: list[date]) -> Record:
    """Champion forecast for one series, shifted up to the last week's level when a demand spike is detected."""
    mean = fc.predict(history, champion, horizon_dates)
    spike = fc.anomaly(history)
    shifted = False
    last_week = float(history.dropna().iloc[-7:].mean())
    if spike["flag"] and spike["ratio"] > SPIKE_RATIO and last_week > mean.mean():
        mean = mean * (last_week / max(mean.mean(), 1e-9))
        shifted = True
    dispersion = fc.dispersion(history, float(mean.mean()))
    return dict(
        mu=mean,
        k=dispersion,
        anomaly=spike,
        shifted=shifted,
        censored=int(history.isna().sum()),
        history=len(history),
    )


def _apply_closures(ctx: RunContext) -> None:
    """Patients of a closed facility go to its nearest open neighbour."""
    for closed_id, receiving_id in ctx.closures.items():
        for medicine_id in ctx.medicines.index:
            closed, receiving = (closed_id, medicine_id), (receiving_id, medicine_id)
            if closed in ctx.forecasts and receiving in ctx.forecasts:
                ctx.forecasts[receiving]["mu"] = ctx.forecasts[receiving]["mu"] + ctx.forecasts[closed]["mu"]
                ctx.forecasts[closed]["mu"] = ctx.forecasts[closed]["mu"] * 0


def forecast_demand(ctx: RunContext, champion: str, multipliers: dict[Key, float]) -> None:
    """Forecast every series, apply spike detection, closures and scenario multipliers."""
    horizon_dates = [ctx.as_of + timedelta(days=day) for day in range(HORIZON)]
    for key, history in fc.series_matrix(ctx.dataset.consumption).items():
        ctx.forecasts[key] = _series_forecast(history, champion, horizon_dates)
    _apply_closures(ctx)
    for key, forecast in ctx.forecasts.items():
        if key in multipliers:
            forecast["mu"] = forecast["mu"] * multipliers[key]
    no_demand = dict(
        mu=np.zeros(HORIZON), k=10.0, anomaly=dict(flag=False, max_z=0, ratio=1), shifted=False, censored=0
    )
    for warehouse_id in ctx.facilities[ctx.facilities.demand_mult == 0].index:  # stores but does not dispense
        for medicine_id in ctx.medicines.index:
            ctx.forecasts[(warehouse_id, medicine_id)] = dict(no_demand, history=0)


def open_order_arrivals(ctx: RunContext) -> None:
    """Open purchase orders become scheduled arrivals (with supplier delay and lead-time noise)."""
    for order in ctx.dataset.orders.itertuples():
        if order.status in ("RECEIVED", "CANCELLED"):
            continue
        supplier = ctx.suppliers.loc[order.supplier_id]
        ctx.arrivals.setdefault((order.facility_id, order.medicine_id), []).append(
            dict(
                qty=int(order.quantity),
                day=int(order.expected_day + order.delay_days),
                sd=float(supplier.lead_sd) * 0.5,
                delay=int(order.delay_days),
                supplier=supplier["name"],
                expiry_day=int(ctx.medicines.loc[order.medicine_id].shelf_life_days),
            )
        )


def simulate_risk(ctx: RunContext) -> None:
    """Run the Monte Carlo for every series and derive mean daily demand."""
    ctx.simulations = {key: mc.run(ctx.mc_input(key)) for key in ctx.forecasts}
    ctx.daily_mean = {key: float(forecast["mu"].mean()) for key, forecast in ctx.forecasts.items()}
    warehouse_ids = list(ctx.facilities[ctx.facilities.demand_mult == 0].index)
    for warehouse_id in warehouse_ids:
        for medicine_id in ctx.medicines.index:
            district = sum(
                mean
                for (facility_id, other_medicine), mean in ctx.daily_mean.items()
                if other_medicine == medicine_id and facility_id not in warehouse_ids
            )
            ctx.daily_mean[(warehouse_id, medicine_id)] = WAREHOUSE_ISSUE_SHARE * district


def _expiry_totals(expiry: pd.DataFrame, key: Key) -> tuple[int, float]:
    """Units and value of one series' stock projected to expire unused."""
    if expiry.empty:
        return 0, 0.0
    facility_id, medicine_id = key
    rows = expiry[(expiry.facility_id == facility_id) & (expiry.medicine_id == medicine_id)]
    if rows.empty:
        return 0, 0.0
    return int(rows.projected_waste.sum()), float(rows.waste_value.sum())


def _risk_row(ctx: RunContext, key: Key, expiry: pd.DataFrame, backtest_wape: float, receives_closure: bool) -> Record:
    """Probabilities, expected stockout, waste, confidence and drivers for one facility x medicine."""
    facility_id, medicine_id = key
    simulation = ctx.simulations[key]
    forecast = ctx.forecasts[key]
    mean_demand = ctx.daily_mean[key]
    usable = ctx.usable(key)
    batches = ctx.dataset.batches
    on_hand = int(batches[(batches.facility_id == facility_id) & (batches.medicine_id == medicine_id)].quantity.sum())
    days_of_stock = usable / mean_demand if mean_demand > 0 else None
    p7, p14, p30 = simulation.p_stockout(7), simulation.p_stockout(14), simulation.p_stockout(30)
    stockout_date = ctx.as_of + timedelta(days=int(np.median(simulation.first_stockout))) if p30 >= 0.5 else None
    waste_units, waste_value = _expiry_totals(expiry, key)
    return dict(
        facility_id=int(facility_id),
        medicine_id=int(medicine_id),
        stock_on_hand=on_hand,
        usable_stock=usable,
        mean_daily_demand=round(mean_demand, 2),
        demand_sd=round(ctx.demand_sd(key), 2),
        days_of_stock=round(days_of_stock, 1) if days_of_stock is not None else None,
        p_stockout_7=round(p7, 3),
        p_stockout_14=round(p14, 3),
        p_stockout_30=round(p30, 3),
        expected_stockout_date=stockout_date.isoformat() if stockout_date else None,
        expected_stockout_days=round(float(simulation.stockout_days.mean()), 2),
        expected_unmet=round(float(simulation.unmet.mean()), 1),
        projected_waste_units=waste_units,
        projected_waste_value=round(waste_value, 2),
        anomaly=forecast["anomaly"]["flag"],
        spike_ratio=forecast["anomaly"]["ratio"],
        forecast_shifted=forecast["shifted"],
        confidence=_confidence(backtest_wape, forecast["history"] - forecast["censored"], forecast["shifted"]),
        backtest_wape=None if np.isnan(backtest_wape) else round(float(backtest_wape), 3),
        drivers=_drivers(
            forecast, mean_demand, days_of_stock, ctx.arrivals.get(key, []), waste_units, receives_closure
        ),
        stock_p10=[round(level, 1) for level in simulation.stock_p10],
        stock_p50=[round(level, 1) for level in simulation.stock_p50],
        stock_p90=[round(level, 1) for level in simulation.stock_p90],
        forecast=[round(daily, 2) for daily in forecast["mu"]],
    )


def risk_table(
    ctx: RunContext, expiry: pd.DataFrame, champion: str, backtest_per_series: dict[Key, dict[str, float]]
) -> pd.DataFrame:
    """One row per dispensing facility x medicine (closed facilities and the warehouse are left out)."""
    receiving = set(ctx.closures.values())
    rows = [
        _risk_row(
            ctx,
            key,
            expiry,
            backtest_per_series.get(key, {}).get(champion, np.nan),
            receives_closure=key[0] in receiving,
        )
        for key in ctx.simulations
        if ctx.facilities.loc[key[0]].demand_mult != 0 and key[0] not in ctx.closures
    ]
    return pd.DataFrame(rows)


def _drivers(
    forecast: Record,
    mean_demand: float,
    days_of_stock: float | None,
    arrivals: list[Record],
    waste_units: int,
    receives_closure: bool,
) -> list[Record]:
    """Ranked, numeric reasons behind a stockout risk."""
    drivers: list[Record] = []
    spike = forecast["anomaly"]
    if spike["ratio"] >= 1.2:
        suffix = " (forecast switched to the post-spike level)" if forecast["shifted"] else ""
        text = f"Demand over the last 7 days is {spike['ratio']:.1f}x the previous 4-week average{suffix}"
        drivers.append(dict(factor="demand_spike", weight=spike["ratio"], text=text))
    if days_of_stock is not None and days_of_stock < 14:
        text = f"Usable stock covers {days_of_stock:.1f} days at forecast demand ({mean_demand:.1f}/day)"
        drivers.append(dict(factor="low_cover", weight=14 / max(days_of_stock, 0.1), text=text))
    for arrival in (arrival for arrival in arrivals if arrival["delay"] > 0):
        text = (
            f"Next delivery of {arrival['qty']} units from {arrival['supplier']} delayed {arrival['delay']} days "
            f"(now expected in ~{arrival['day']} days)"
        )
        drivers.append(dict(factor="supplier_delay", weight=2 + arrival["delay"] / 5, text=text))
    if not arrivals and mean_demand > 0:
        drivers.append(dict(factor="no_delivery", weight=1.0, text="No replenishment order is scheduled"))
    if waste_units > 0:
        text = f"{waste_units} units are projected to expire before they can be used"
        drivers.append(dict(factor="expiry", weight=1.0, text=text))
    if forecast["censored"]:
        text = f"{forecast['censored']} stocked-out days excluded from the demand estimate"
        drivers.append(dict(factor="censored", weight=0.3, text=text))
    if receives_closure:
        text = "Absorbing patients from a temporarily closed facility"
        drivers.append(dict(factor="closure", weight=2.0, text=text))
    return sorted(drivers, key=lambda driver: -driver["weight"])


def _confidence(wape: float, clean_days: int, shifted: bool) -> str:
    """HIGH / MEDIUM / LOW from backtest error, uncensored history and level shifts."""
    if np.isnan(wape) or clean_days < 60:
        return "LOW"
    if shifted:
        return "MEDIUM"
    if wape < 0.25:
        return "HIGH"
    if wape < 0.45:
        return "MEDIUM"
    return "LOW"

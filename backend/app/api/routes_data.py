"""Read-only endpoints. Every response is wrapped with provenance and the user context."""

from __future__ import annotations

from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, HTTPException, Path, Query

from ..engines import simulator
from ..engines.briefing import build_briefing
from ..engines.types import Record
from ..state import get_state
from .context import FacilityCode, resolve_context, scoped_recommendations
from .rows import procurement_rows, transfer_rows
from .serialize import envelope, label, lookups

router = APIRouter(prefix="/api", tags=["data"])
DISCLAIMER = "Decision-support prototype on simulated data. Not clinically validated."
Payload = dict[str, Any]  # an envelope(): provenance + context + data
ItemId = Annotated[int, Path(ge=1, le=1000)]


@router.get("/health")
def health() -> Payload:
    """Liveness probe for the platform health check."""
    return {"status": "ok"}


@router.get("/meta")
def meta() -> Payload:
    """Reference data: facilities, medicines, suppliers, planted events and the selected forecaster."""
    state = get_state()
    return envelope(
        dict(
            facilities=state.dataset.facilities,
            medicines=state.dataset.medicines,
            suppliers=state.dataset.suppliers,
            events=state.dataset.events,
            champion=state.champion,
            seed=state.seed,
            disclaimer=DISCLAIMER,
        )
    )


@router.get("/briefing")
def briefing(facility: FacilityCode = None) -> Payload:
    """The assistant's daily briefing for the chosen role: headline, prioritised actions and a watch list."""
    ctx = resolve_context(facility)
    run = get_state().run
    data = build_briefing(label(run["risk"]), scoped_recommendations(ctx), run["procurement"], ctx)
    return envelope(data, context=ctx)


def _map_facilities(run: Record) -> list[Record]:
    """Every facility with its highest 7-day risk, number of at-risk items, units it donates and waste value."""
    facilities, _ = lookups()
    all_risk = run["risk"]
    rows = []
    for facility_id, facility in facilities.iterrows():
        risk = all_risk[all_risk.facility_id == facility_id]
        rows.append(
            dict(
                id=facility_id,
                code=facility.code,
                name=facility["name"],
                type=facility.type,
                lat=facility.lat,
                lon=facility.lon,
                max_p7=float(risk.p_stockout_7.max()) if not risk.empty else 0.0,
                at_risk=int((risk.p_stockout_7 >= 0.5).sum()) if not risk.empty else 0,
                donor_units=sum(plan["quantity"] for plan in run["transfers"] if plan["from_id"] == facility_id),
                waste_value=float(risk.projected_waste_value.sum()) if not risk.empty else 0.0,
            )
        )
    return rows


def _kpis(risk: pd.DataFrame, expiry: pd.DataFrame, pending: list[Record], orders: list[Record]) -> Record:
    """Headline figures for the chosen view."""
    state = get_state()
    expiring_soon = expiry[(expiry.days_to_expiry <= 30) & (expiry.days_to_expiry > 0)] if not expiry.empty else expiry
    return dict(
        medicines_tracked=int(state.dataset.medicines.shape[0]),
        facilities=int(state.dataset.facilities.shape[0]),
        at_risk_7d=int((risk.p_stockout_7 >= 0.5).sum()),
        at_risk_14d=int((risk.p_stockout_14 >= 0.5).sum()),
        expiring_30d_batches=len(expiring_soon),
        expiring_30d_units=int(expiring_soon.quantity.sum()) if len(expiring_soon) else 0,
        projected_waste_value=round(float(expiry.waste_value.sum()), 2) if not expiry.empty else 0.0,
        suggested_transfers=sum(1 for rec in pending if rec["type"] == "TRANSFER"),
        urgent_orders=sum(1 for order in orders if order["urgency"] == "URGENT"),
        pending_recommendations=len(pending),
    )


TOP_RISK_COLUMNS = [
    "facility_id",
    "facility",
    "medicine_id",
    "medicine",
    "p_stockout_7",
    "p_stockout_14",
    "days_of_stock",
    "expected_stockout_date",
    "stock_p10",
    "stock_p50",
    "stock_p90",
]


@router.get("/overview")
def overview(facility: FacilityCode = None) -> Payload:
    """Dashboard summary: KPIs, the three most urgent risks, the facility map and pending recommendations."""
    ctx = resolve_context(facility)
    run = get_state().run
    risk, expiry = label(run["risk"]), run["expiry"]
    if ctx["facility_id"] is not None:
        risk = risk[risk.facility_id == ctx["facility_id"]]
        expiry = expiry[expiry.facility_id == ctx["facility_id"]]
    pending = [rec for rec in scoped_recommendations(ctx) if rec["status"] == "PENDING"]
    orders = [
        order
        for order in run["procurement"]
        if ctx["facility_id"] is None or order["facility_id"] == ctx["facility_id"]
    ]
    top = risk.sort_values(["p_stockout_7", "p_stockout_14"], ascending=False).head(3)
    routes = [
        dict(from_id=plan["from_id"], to_id=plan["to_id"], quantity=plan["quantity"], medicine_id=plan["medicine_id"])
        for plan in run["transfers"]
    ]
    return envelope(
        dict(
            kpis=_kpis(risk, expiry, pending, orders),
            top_risks=top[TOP_RISK_COLUMNS],
            facilities=_map_facilities(run),
            routes_proposed=routes,
            recommendations=pending[:4],
        ),
        context=ctx,
    )


@router.get("/risk")
def risk(horizon: Annotated[int, Query(ge=7, le=30)] = 7, facility: FacilityCode = None) -> Payload:
    """Stockout probability for every facility x medicine at the chosen horizon, most at risk first."""
    if horizon not in (7, 14, 30):
        raise HTTPException(422, "horizon must be 7, 14 or 30")
    ctx = resolve_context(facility)
    state = get_state()
    table = label(state.run["risk"])
    if ctx["facility_id"] is not None:
        table = table[table.facility_id == ctx["facility_id"]]
    table = table.sort_values(f"p_stockout_{horizon}", ascending=False)
    method = dict(champion=state.champion, paths=1000, horizon_days=30)
    rows = table.drop(columns=["stock_p10", "stock_p90"])
    return envelope(dict(horizon=horizon, rows=rows, method=method), context=ctx)


@router.get("/series/{facility_id}/{medicine_id}")
def series(facility_id: ItemId, medicine_id: ItemId) -> Payload:
    """The last 60 days of dispensing for one series, with its current risk row."""
    state = get_state()
    consumption = state.dataset.consumption
    history = consumption[(consumption.facility_id == facility_id) & (consumption.medicine_id == medicine_id)]
    all_risk = state.run["risk"]
    row = all_risk[(all_risk.facility_id == facility_id) & (all_risk.medicine_id == medicine_id)]
    if row.empty:
        raise HTTPException(404, "series not found")
    return envelope(dict(history=history.tail(60)[["date", "qty", "stocked_out"]], risk=label(row).iloc[0].to_dict()))


@router.get("/expiry")
def expiry(facility: FacilityCode = None) -> Payload:
    """Batches projected to expire unused under FEFO, with value at risk and suggested actions."""
    ctx = resolve_context(facility)
    batches = get_state().run["expiry"]
    if ctx["facility_id"] is not None:
        batches = batches[batches.facility_id == ctx["facility_id"]]
    rows = label(batches[batches.days_to_expiry <= 180]).sort_values(
        ["projected_waste", "days_to_expiry"], ascending=[False, True]
    )
    return envelope(
        dict(
            rows=rows,
            total_waste_units=int(batches.projected_waste.sum()),
            total_waste_value=round(float(batches.waste_value.sum()), 2),
            method="FEFO projection at forecast mean demand",
        ),
        context=ctx,
    )


@router.get("/redistribution")
def redistribution() -> Payload:
    """The optimizer's transfer plan with explanations and binding constraints."""
    facilities, medicines = lookups()
    unmet = [
        dict(
            facility=facilities.loc[facility_id]["name"],
            medicine=medicines.loc[result["medicine_id"]]["name"],
            units=units,
            reason=result["status"],
        )
        for result in get_state().run["optimizer"]
        for facility_id, units in result["shortfall"].items()
    ]
    return envelope(dict(transfers=transfer_rows(), unmet=unmet, solver="SciPy milp (HiGHS), solved per medicine"))


@router.get("/procurement")
def procurement(facility: FacilityCode = None) -> Payload:
    """Recommended purchase orders (reorder point / order-up-to), urgent ones first."""
    ctx = resolve_context(facility)
    rows = procurement_rows(ctx)
    total = round(sum(order["cost"] for order in rows), 2)
    urgent = sum(1 for order in rows if order["urgency"] == "URGENT")
    return envelope(dict(rows=rows, total_cost=total, urgent=urgent), context=ctx)


@router.get("/recommendations")
def recommendations(
    status: Annotated[str | None, Query(pattern="^(PENDING|APPROVED|REJECTED|EXECUTED)$")] = None,
    facility: FacilityCode = None,
) -> Payload:
    """Recommendations visible to the chosen role, optionally filtered by status."""
    ctx = resolve_context(facility)
    recs = scoped_recommendations(ctx)
    if status:
        recs = [rec for rec in recs if rec["status"] == status]
    return envelope(dict(rows=recs), context=ctx)


@router.get("/audit")
def audit() -> Payload:
    """Append-only log of decisions and pipeline runs."""
    return envelope(dict(rows=list(reversed(get_state().audit))))


@router.get("/forecast-evaluation")
def evaluation() -> Payload:
    """Rolling-origin backtest of every forecaster, the champion and the accuracy audit."""
    state = get_state()
    backtest = state.evaluation
    note = (
        "Rolling-origin backtest on simulated history. The model partly recovers structure that the generator "
        "created; the pipeline, not the score, is the contribution."
    )
    return envelope(
        dict(
            methods=backtest["methods"],
            champion=backtest["champion"],
            origins=backtest["origins"],
            horizon_days=backtest["horizon_days"],
            series=backtest["series_count"],
            accuracy=state.audit_accuracy,
            note=note,
        )
    )


@router.get("/scenarios/presets")
def presets() -> Payload:
    """Ready-made what-if scenarios for the simulator."""
    return envelope(dict(rows=simulator.PRESETS))

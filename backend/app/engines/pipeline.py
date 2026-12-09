"""One pipeline run: forecast -> stockout risk -> expiry -> redistribution -> procurement -> recommendations.

Every number the API returns comes from one run, identified by its run_id. Scenarios are overlays
(see `scenario`). The steps live in `risk` and `planning`; each takes the shared `RunContext`.
"""

from __future__ import annotations

import itertools
from datetime import datetime

import pandas as pd

from ..data.generator import Dataset
from . import expiry as expiry_engine
from . import planning
from . import risk as risk_steps
from .run_context import build_context
from .scenario import apply_scenario
from .types import Key, Record

_run_counter = itertools.count(1)


def run(
    dataset: Dataset,
    champion: str,
    backtest_per_series: dict[Key, dict[str, float]],
    transforms: list[Record] | None = None,
    scenario_name: str = "Baseline",
    decisions: dict[str, Record] | None = None,
) -> Record:
    """Execute the full pipeline once and return every result the API serves."""
    scenario_data, multipliers, closures = apply_scenario(dataset, transforms or [])
    ctx = build_context(scenario_data, closures)
    risk_steps.forecast_demand(ctx, champion, multipliers)
    risk_steps.open_order_arrivals(ctx)
    risk_steps.simulate_risk(ctx)
    expiry = expiry_engine.project(pd.concat(ctx.batches_by_key.values()), ctx.daily_mean, ctx.as_of)
    risk = risk_steps.risk_table(ctx, expiry, champion, backtest_per_series)
    opt_results = planning.optimize(ctx, expiry)
    transfers = planning.plan_transfers(ctx, opt_results)
    procurement = planning.plan_procurement(ctx, risk, transfers, planning.transfer_blocks(ctx, opt_results))
    recs = planning.recommendations(ctx, risk, expiry, transfers, procurement, decisions or {})
    return dict(
        run_id=next(_run_counter),
        generated_at=datetime.now().isoformat(timespec="seconds"),
        as_of=ctx.as_of.isoformat(),
        scenario=scenario_name,
        transforms=transforms or [],
        champion=champion,
        risk=risk,
        expiry=expiry,
        transfers=transfers,
        optimizer=opt_results,
        procurement=procurement,
        recommendations=recs,
        results=ctx.simulations,
        info=ctx.forecasts,
        arrivals=ctx.arrivals,
        closures=ctx.closures,
        mc_input=ctx.mc_input,
        daily_mean=ctx.daily_mean,
    )

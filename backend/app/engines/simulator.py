"""What-if crisis simulator.

A scenario is a list of transforms (demand surge, supplier delay, stock loss, facility closure).
The full pipeline reruns on the transformed copy, then four policies are scored over the 14-day crisis window
on the SAME demand paths (common random numbers), so differences come from the policy alone:

  1. Do nothing            existing orders only
  2. Redistribute          optimizer transfers, no new orders
  3. Emergency procurement emergency orders (2-day lead, 1.5x price) for every series at risk, no transfers
  4. Combined              transfers first, emergency orders only for the residual risk
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

from ..data.generator import Dataset
from . import montecarlo as mc
from . import optimizer as opt
from . import pipeline
from .types import Key, Record

PRESETS = [
    dict(
        id="ors_outbreak",
        name="Diarrhoea outbreak: ORS and zinc +100% at 3 PHCs",
        transforms=[
            dict(
                type="demand",
                multiplier=2.0,
                facility_codes=["PHC-1", "PHC-4", "PHC-5"],
                medicine_codes=["ORS", "ZNC20"],
            )
        ],
    ),
    dict(
        id="demand_50",
        name="District-wide demand +50% (all medicines)",
        transforms=[dict(type="demand", multiplier=1.5)],
    ),
    dict(
        id="demand_100",
        name="District-wide demand +100% (all medicines)",
        transforms=[dict(type="demand", multiplier=2.0)],
    ),
    dict(id="supplier_delay", name="All suppliers delayed 10 days", transforms=[dict(type="supplier_delay", days=10)]),
    dict(
        id="stock_loss",
        name="Cold-chain failure: 40% stock lost at CHC-1",
        transforms=[dict(type="stock_loss", fraction=0.4, facility_codes=["CHC-1"])],
    ),
    dict(
        id="closure",
        name="PHC-4 closed temporarily (patients go to the nearest facility)",
        transforms=[dict(type="closure", facility_code="PHC-4")],
    ),
    dict(
        id="multi",
        name="Respiratory surge +60% antibiotics everywhere + 7-day supplier delay",
        transforms=[
            dict(type="demand", multiplier=1.6, categories=["Antibiotic", "Respiratory"]),
            dict(type="supplier_delay", days=7),
        ],
    ),
]

EMERGENCY_LEAD, EMERGENCY_SD, EMERGENCY_MULT = 2, 0.5, 1.5  # days, days, price multiple
EMERGENCY_TRIGGER_P14 = 0.3  # order in an emergency when P(stockout within 14 days) is above this
AT_RISK_P = 0.5
CRISIS_DAYS = 14
NOTE = (
    "Simulated estimates over the 14-day crisis window on 1,000 shared demand paths per series. "
    "Waste is projected over the remaining shelf life (FEFO). Not measured real-world impact."
)

Results = dict[Key, mc.SeriesResult]
Arrival = tuple[int, int, float, int]  # (quantity, mean arrival day, sd of arrival day, expiry day)


@dataclass
class _TransferEffect:
    """Planned transfers expressed as extra arrivals at recipients and removals from donor batches."""

    arrivals: dict[Key, list[Arrival]] = field(default_factory=dict)
    removals: dict[Key, dict[int, int]] = field(default_factory=dict)
    cost: float = 0.0
    rescued_units: int = 0
    rescued_value: float = 0.0
    count: int = 0

    @classmethod
    def from_transfers(cls, transfers: list[Record]) -> _TransferEffect:
        """Collect what a transfer plan adds to recipients, takes from donors, costs and rescues."""
        effect = cls(count=len(transfers))
        for transfer in transfers:
            medicine_id = transfer["medicine_id"]
            day = math.ceil(transfer["eta_hours"] / 24.0)
            for batch in transfer["batches"]:
                effect.arrivals.setdefault((transfer["to_id"], medicine_id), []).append(
                    (batch["quantity"], day, 0.0, batch["expiry_day"])
                )
                donor = effect.removals.setdefault((transfer["from_id"], medicine_id), {})
                donor[batch["batch_id"]] = donor.get(batch["batch_id"], 0) + batch["quantity"]
            effect.cost += transfer["cost"]
            effect.rescued_units += transfer["rescued_units"]
            effect.rescued_value += transfer["rescued_value"]
        return effect

    def inbound(self) -> dict[Key, int]:
        """Units each series receives in total."""
        return {key: sum(arrival[0] for arrival in arrivals) for key, arrivals in self.arrivals.items()}


def _emergency_orders(
    run: Record, medicines: pd.DataFrame, simulations: Results, extra_stock: dict[Key, int]
) -> tuple[dict[Key, int], float]:
    """Emergency order quantity per at-risk series (rounded to pack size) and the total cost at the premium price."""
    orders: dict[Key, int] = {}
    cost = 0.0
    for row in run["risk"].itertuples():
        key = (int(row.facility_id), int(row.medicine_id))
        if simulations[key].p_stockout(CRISIS_DAYS) <= EMERGENCY_TRIGGER_P14:
            continue
        arriving_soon = sum(arrival["qty"] for arrival in run["arrivals"].get(key, []) if arrival["day"] <= 7)
        need = opt.cover_need(row.mean_daily_demand, row.demand_sd, CRISIS_DAYS) - row.usable_stock
        need -= extra_stock.get(key, 0)
        need -= arriving_soon
        if need <= 0:
            continue
        medicine = medicines.loc[key[1]]
        pack = int(medicine.pack_size) or 1
        orders[key] = int(math.ceil(need / pack) * pack)
        cost += orders[key] * float(medicine.unit_cost) * EMERGENCY_MULT
    return orders, cost


def _rerun(
    run: Record,
    keys: list[Key],
    fallback: Results,
    extra: dict[Key, list[Arrival]],
    removals: dict[Key, dict[int, int]],
) -> Results:
    """Re-simulate only the series a policy changes; reuse `fallback` results for the rest."""
    simulations: Results = {}
    for key in keys:
        if key in extra or key in removals:
            simulations[key] = mc.run(run["mc_input"](key, extra_arrivals=extra.get(key, ()), remove=removals.get(key)))
        else:
            simulations[key] = fallback[key]
    return simulations


def _emergency_arrivals(orders: dict[Key, int], medicines: pd.DataFrame) -> dict[Key, list[Arrival]]:
    """Each emergency order as an arrival from the express supplier, with fresh shelf life."""
    return {
        key: [(qty, EMERGENCY_LEAD, EMERGENCY_SD, int(medicines.loc[key[1]].shelf_life_days))]
        for key, qty in orders.items()
    }


def _score(
    name: str,
    simulations: Results,
    keys: list[Key],
    cost: float,
    orders: int,
    effect: _TransferEffect | None,
    expiry: pd.DataFrame,
) -> Record:
    """Summarise one policy over the crisis window.

    Waste is the FEFO projection over every batch in the scenario, minus the units the policy's transfers rescue.
    """
    at_risk = [key for key in keys if simulations[key].p_stockout(CRISIS_DAYS) >= AT_RISK_P]
    rescued_units = effect.rescued_units if effect else 0
    rescued_value = effect.rescued_value if effect else 0.0
    return dict(
        policy=name,
        expected_stockout_days=round(sum(float(simulations[key].stockout_days_14.mean()) for key in keys), 1),
        expected_unmet_units=round(sum(float(simulations[key].unmet_14.mean()) for key in keys), 0),
        series_at_risk=len(at_risk),
        facilities_at_risk=len({key[0] for key in at_risk}),
        projected_waste_units=max(int(expiry.projected_waste.sum()) - rescued_units, 0),
        projected_waste_value=round(max(float(expiry.waste_value.sum()) - rescued_value, 0.0), 2),
        cost=round(cost, 2),
        emergency_orders=orders,
        transfers=effect.count if effect else 0,
    )


def _policies(run: Record, medicines: pd.DataFrame) -> list[Record]:
    """Score doing nothing, redistributing, ordering in an emergency, and both combined, on the same paths."""
    keys = [(int(row.facility_id), int(row.medicine_id)) for row in run["risk"].itertuples()]
    baseline = run["results"]
    expiry = run["expiry"]

    effect = _TransferEffect.from_transfers(run["transfers"])
    redistributed = _rerun(run, keys, baseline, effect.arrivals, effect.removals)

    emergency_orders, emergency_cost = _emergency_orders(run, medicines, baseline, {})
    emergency = _rerun(run, keys, baseline, _emergency_arrivals(emergency_orders, medicines), {})

    top_up_orders, top_up_cost = _emergency_orders(run, medicines, redistributed, effect.inbound())
    top_up_arrivals = {
        key: list(effect.arrivals.get(key, ())) + arrivals
        for key, arrivals in _emergency_arrivals(top_up_orders, medicines).items()
    }
    top_up_removals = {key: effect.removals[key] for key in top_up_orders if key in effect.removals}
    combined = {
        **redistributed,
        **_rerun(run, list(top_up_orders), redistributed, top_up_arrivals, top_up_removals),
    }

    return [
        _score("Do nothing", baseline, keys, 0.0, 0, None, expiry),
        _score("Redistribute", redistributed, keys, effect.cost, 0, effect, expiry),
        _score("Emergency procurement", emergency, keys, emergency_cost, len(emergency_orders), None, expiry),
        _score("Combined (recommended)", combined, keys, effect.cost + top_up_cost, len(top_up_orders), effect, expiry),
    ]


def simulate(
    dataset: Dataset,
    champion: str,
    backtest_per_series: dict[Key, dict[str, float]],
    transforms: list[Record],
    name: str = "Custom scenario",
) -> Record:
    """Run a scenario through the full pipeline and compare four response policies on shared demand paths."""
    run = pipeline.run(dataset, champion, backtest_per_series, transforms, scenario_name=name)
    policies = _policies(run, dataset.medicines.set_index("id"))
    do_nothing = policies[0]
    for policy in policies:
        policy["stockout_days_prevented"] = round(
            do_nothing["expected_stockout_days"] - policy["expected_stockout_days"], 1
        )
        policy["unmet_units_prevented"] = round(do_nothing["expected_unmet_units"] - policy["expected_unmet_units"], 0)
    return dict(
        run_id=run["run_id"],
        generated_at=run["generated_at"],
        scenario=name,
        transforms=transforms,
        policies=policies,
        top_risks=run["risk"].sort_values("p_stockout_14", ascending=False).head(8),
        transfers=run["transfers"],
        note=NOTE,
    )

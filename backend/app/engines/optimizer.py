"""Expiry-aware redistribution optimizer: a mixed-integer program solved with SciPy's HiGHS (milp).

Solved independently per medicine.

Variables
  x[i,j,b]  integer  units of batch b moved from donor i to recipient j
  y[i,j]    binary   1 if a trip i -> j is used (pays the fixed trip cost)
  s[j]      cont.    unmet need at recipient j (always feasible)

Constraints
  batch limit        sum_j x[i,j,b] <= qty[b]
  donor reserve      sum_{j,b} x[i,j,b] <= usable[i] - reserve[i]   (reserve = 14-day p90 demand)
  recipients         only facilities with P(stockout within 14 days) >= 0.4 and a real cover gap
  coverage           sum_{i,b} x[i,j,b] + s[j] >= need[j]
  no overstock       sum_{i,b} x[i,j,b] <= need[j]
  use before expiry  x[i,j,b] <= recipient daily demand x (days from arrival to expiry of b)
  cold chain         cold-chain medicines only travel on cold-chain routes
  trip linking       min_qty[j] * y[i,j] <= sum_b x[i,j,b] <= need[j] * y[i,j]

Objective (minimise)
  sum_j penalty[VEN] * unit_value * s[j]               (shortage dominates every other term)
  + sum (cost_per_unit + 0.02 * travel_hours) * x
  + sum fixed_trip_cost * y
  - sum 0.8 * unit_cost * x   on batches projected to expire unused   (rescue wasting stock)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from .types import Key, Record

Routes = dict[Key, Record]  # (from_id, to_id) -> distance_km, travel_hours, cost_per_unit, fixed_cost, cold_chain

Z90 = 1.2816  # one-sided 90% normal quantile
COVER_DAYS = 14  # transfers aim to give recipients this many days of p90 cover
RESERVE_DAYS = 14  # donors always keep this many days of p90 cover
RECIPIENT_MIN_P14 = 0.4  # only facilities at least this likely to run out within 14 days receive stock
WAREHOUSE_RESERVE_SHARE = 0.25  # the warehouse keeps a quarter of its stock as district buffer
VEN_WEIGHT = {"V": 40.0, "E": 15.0, "N": 5.0}  # shortage penalty multiplier by criticality
HOURLY_TRANSPORT_COST = 0.02  # per unit-hour, favours shorter trips between equal options
RESCUE_SHARE = 0.8  # share of unit cost credited for moving stock that would otherwise expire
MIN_TRIP_UNITS = 20  # smallest worthwhile trip (or the whole need, if smaller)
SOLVER_TIME_LIMIT_S = 10


def cover_need(mu: float, sd: float, days: int) -> float:
    """Units needed to cover `days` of demand at the 90th percentile (normal approximation)."""
    return mu * days + Z90 * math.sqrt(days) * sd


@dataclass
class _Candidate:
    """One decision variable x[i,j,b]: units of one donor batch that could go to one recipient."""

    donor: int
    recipient: int
    batch: Record
    cap: int
    consumable: int
    route: Record
    cost: float


@dataclass
class _Layout:
    """Column of every decision variable: x per candidate move, then y per trip, then s per recipient."""

    n_moves: int
    trip_column: dict[tuple[int, int], int]
    slack_column: dict[int, int]

    @property
    def width(self) -> int:
        """Total number of decision variables."""
        return self.n_moves + len(self.trip_column) + len(self.slack_column)


@dataclass
class _Rows:
    """Linear constraint rows lo <= A x <= hi, built up one row at a time."""

    width: int
    rows: list[np.ndarray] = field(default_factory=list)
    lo: list[float] = field(default_factory=list)
    hi: list[float] = field(default_factory=list)

    def add(self, row: np.ndarray, low: float, high: float) -> None:
        """Append one row with its bounds."""
        self.rows.append(row)
        self.lo.append(low)
        self.hi.append(high)

    def indicator(self, mask: list[bool]) -> np.ndarray:
        """A full-width row with 1 for every candidate variable where `mask` is true (0 elsewhere)."""
        row = np.zeros(self.width)
        row[: len(mask)] = mask
        return row


def _needs_and_reserves(facilities: list[Record]) -> tuple[dict[int, int], dict[int, float]]:
    """Units each facility needs (0 if not at risk) and the reserve each must keep."""
    need: dict[int, int] = {}
    reserve: dict[int, float] = {}
    for facility in facilities:
        fid = facility["id"]
        if facility["is_warehouse"]:
            reserve[fid] = WAREHOUSE_RESERVE_SHARE * facility["usable"]
            need[fid] = 0
            continue
        reserve[fid] = cover_need(facility["mu"], facility["sd"], RESERVE_DAYS)
        gap = cover_need(facility["mu"], facility["sd"], COVER_DAYS) - facility["usable"] - facility["arrivals_soon"]
        at_risk = facility.get("p_stockout_14", 1.0) >= RECIPIENT_MIN_P14
        need[fid] = math.ceil(gap) if at_risk and gap >= max(3.0, 2 * facility["mu"]) else 0
    return need, reserve


def _candidates(
    medicine: Record, donors: list[Record], recipients: list[Record], need: dict[int, int], routes: Routes
) -> list[_Candidate]:
    """Every feasible (donor, recipient, batch) move, with its upper bound and per-unit cost."""
    candidates: list[_Candidate] = []
    for donor in donors:
        for recipient in recipients:
            route = routes.get((donor["id"], recipient["id"]))
            if route is None or (medicine["cold_chain"] and not route["cold_chain"]):
                continue
            travel_days = math.ceil(route["travel_hours"] / 24.0)
            for batch in donor["batches"]:
                days_left = batch["expiry_day"] - travel_days
                if days_left <= 1 or batch["qty"] <= 0:
                    continue
                consumable = math.floor(recipient["mu"] * days_left)
                cap = min(batch["qty"], consumable, need[recipient["id"]])
                if cap <= 0:
                    continue
                cost = route["cost_per_unit"] + HOURLY_TRANSPORT_COST * route["travel_hours"]
                if batch["projected_waste"] > 0:
                    cost -= RESCUE_SHARE * medicine["unit_cost"]
                candidates.append(_Candidate(donor["id"], recipient["id"], batch, cap, consumable, route, cost))
    return candidates


def _layout(candidates: list[_Candidate], recipients: list[Record]) -> _Layout:
    """Assign a column to every move, every donor -> recipient trip and every recipient's shortfall."""
    pairs = sorted({(move.donor, move.recipient) for move in candidates})
    n_moves, n_trips = len(candidates), len(pairs)
    return _Layout(
        n_moves=n_moves,
        trip_column={pair: n_moves + index for index, pair in enumerate(pairs)},
        slack_column={recipient["id"]: n_moves + n_trips + index for index, recipient in enumerate(recipients)},
    )


def _objective(medicine: Record, candidates: list[_Candidate], routes: Routes, layout: _Layout) -> np.ndarray:
    """Cost of every variable: moves and trips cost money; unmet need costs far more."""
    objective = np.zeros(layout.width)
    objective[: layout.n_moves] = [move.cost for move in candidates]
    for pair, column in layout.trip_column.items():
        objective[column] = routes[pair]["fixed_cost"]
    shortage_penalty = VEN_WEIGHT.get(medicine["ven"], 10.0) * max(5.0, medicine["unit_cost"])
    for column in layout.slack_column.values():
        objective[column] = shortage_penalty
    return objective


def _constraints(
    candidates: list[_Candidate],
    donors: list[Record],
    recipients: list[Record],
    need: dict[int, int],
    reserve: dict[int, float],
    layout: _Layout,
) -> tuple[_Rows, dict[int, int]]:
    """Build every constraint row; also return how much each donor may release."""
    rows = _Rows(layout.width)
    for batch_id in {move.batch["id"] for move in candidates}:  # batch limits
        qty = next(move.batch["qty"] for move in candidates if move.batch["id"] == batch_id)
        rows.add(rows.indicator([move.batch["id"] == batch_id for move in candidates]), -np.inf, qty)
    available: dict[int, int] = {}
    for donor in donors:  # donor reserve
        row = rows.indicator([move.donor == donor["id"] for move in candidates])
        if row.any():
            available[donor["id"]] = math.floor(donor["usable"] - reserve[donor["id"]])
            rows.add(row, -np.inf, available[donor["id"]])
    for recipient in recipients:  # coverage (with slack) and no overstock
        row = rows.indicator([move.recipient == recipient["id"] for move in candidates])
        cover = row.copy()
        cover[layout.slack_column[recipient["id"]]] = 1
        rows.add(cover, need[recipient["id"]], np.inf)
        rows.add(row, -np.inf, need[recipient["id"]])
    for pair, column in layout.trip_column.items():  # trip linking: a trip is unused or carries a worthwhile load
        row = rows.indicator([(move.donor, move.recipient) == pair for move in candidates])
        upper, lower = row.copy(), row.copy()
        upper[column] = -need[pair[1]]
        lower[column] = -min(MIN_TRIP_UNITS, need[pair[1]])
        rows.add(upper, -np.inf, 0)
        rows.add(lower, 0, np.inf)
    return rows, available


def _solve(objective: np.ndarray, rows: _Rows, upper: np.ndarray, layout: _Layout) -> tuple[np.ndarray | None, str]:
    """Run HiGHS on the model.

    Returns:
        The solution (None if none was found within the time limit) and whether it is proven "optimal" or only
        "feasible".
    """
    n_integer = layout.n_moves + len(layout.trip_column)
    solved = milp(
        objective,
        constraints=LinearConstraint(np.array(rows.rows), rows.lo, rows.hi),
        integrality=np.concatenate([np.ones(n_integer), np.zeros(len(layout.slack_column))]),
        bounds=Bounds(np.zeros(layout.width), upper.astype(float)),
        options=dict(time_limit=SOLVER_TIME_LIMIT_S),
    )
    status = "optimal" if solved.status == 0 else "feasible"
    return (None if solved.x is None else np.asarray(solved.x)), status


def _new_trip(move: _Candidate) -> Record:
    """An empty trip on a move's route; batches and costs are added as they are decoded."""
    return dict(
        from_id=move.donor,
        to_id=move.recipient,
        batches=[],
        quantity=0,
        distance_km=move.route["distance_km"],
        travel_hours=move.route["travel_hours"],
        cost=float(move.route["fixed_cost"]),
        rescued_units=0,
    )


def _reserve_limits(
    sent_by_donor: dict[int, int], available: dict[int, int], reserve: dict[int, float]
) -> list[Record]:
    """Donors that released everything above their reserve: the reserve constraint is binding."""
    return [
        dict(
            kind="donor_reserve",
            facility_id=donor,
            detail=f"donor keeps its {RESERVE_DAYS}-day reserve of {math.ceil(reserve[donor])} units; "
            "no more can be released",
        )
        for donor, sent in sent_by_donor.items()
        if donor in available and available[donor] - sent < 1
    ]


def _decode(
    solution: np.ndarray, candidates: list[_Candidate], available: dict[int, int], reserve: dict[int, float]
) -> tuple[list[Record], list[Record]]:
    """Group the solved quantities into trips and report which constraints were binding."""
    trips: dict[tuple[int, int], Record] = {}
    sent_by_donor: dict[int, int] = {}
    binding: list[Record] = []
    for qty, move in zip(np.rint(solution[: len(candidates)]).astype(int), candidates, strict=True):
        if qty <= 0:
            continue
        trip = trips.setdefault((move.donor, move.recipient), _new_trip(move))
        trip["batches"].append(
            dict(
                batch_id=move.batch["id"],
                batch_no=move.batch["batch_no"],
                quantity=int(qty),
                expiry_day=move.batch["expiry_day"],
            )
        )
        trip["quantity"] += int(qty)
        trip["cost"] += qty * move.route["cost_per_unit"]
        trip["rescued_units"] += min(int(qty), move.batch["projected_waste"])
        sent_by_donor[move.donor] = sent_by_donor.get(move.donor, 0) + int(qty)
        if qty >= move.cap and move.cap == move.consumable and move.consumable < move.batch["qty"]:
            detail = (
                f"recipient can only use {move.consumable} units of batch {move.batch['batch_no']} before it expires"
            )
            binding.append(
                dict(
                    kind="use_before_expiry", facility_id=move.recipient, batch_no=move.batch["batch_no"], detail=detail
                )
            )
    binding += _reserve_limits(sent_by_donor, available, reserve)
    return [dict(trip, cost=round(trip["cost"], 2)) for trip in trips.values()], binding


def solve_medicine(medicine: Record, facilities: list[Record], routes: Routes) -> Record:
    """Find the cheapest safe set of transfers for one medicine.

    Args:
        medicine: ``{id, ven, unit_cost, cold_chain}``.
        facilities: one dict per facility with ``id, code, is_warehouse, mu, sd, usable, arrivals_soon,
            p_stockout_14, has_cold_chain`` and ``batches`` (``id, batch_no, qty, expiry_day, projected_waste``).
        routes: ``{(from_id, to_id): {distance_km, travel_hours, cost_per_unit, fixed_cost, cold_chain}}``.

    Returns:
        ``status``, ``trips``, per-facility ``need`` / ``reserve`` / ``shortfall``, and ``binding`` constraints.
    """
    need, reserve = _needs_and_reserves(facilities)
    recipients = [fac for fac in facilities if need[fac["id"]] > 0]
    donors = [fac for fac in facilities if need[fac["id"]] == 0 and fac["usable"] - reserve[fac["id"]] >= 1]
    result = dict(
        medicine_id=medicine["id"],
        need=need,
        reserve=reserve,
        trips=[],
        shortfall={},
        binding=[],
        status="no_need" if not recipients else "no_donor",
    )
    unmet = {fac["id"]: need[fac["id"]] for fac in recipients}
    if not recipients:
        return result
    if not donors:
        return result | dict(shortfall=unmet)
    candidates = _candidates(medicine, donors, recipients, need, routes)
    if not candidates:
        return result | dict(status="infeasible_routes", shortfall=unmet)

    layout = _layout(candidates, recipients)
    rows, available = _constraints(candidates, donors, recipients, need, reserve, layout)
    upper = np.concatenate(
        [[move.cap for move in candidates], np.ones(len(layout.trip_column)), [need[fac["id"]] for fac in recipients]]
    )
    solution, status = _solve(_objective(medicine, candidates, routes, layout), rows, upper, layout)
    if solution is None:
        return result | dict(status="solver_failed", shortfall=unmet)

    trips, binding = _decode(solution, candidates, available, reserve)
    shortfall = {
        fid: math.ceil(solution[column]) for fid, column in layout.slack_column.items() if solution[column] > 0.5
    }
    return result | dict(status=status, trips=trips, binding=binding, shortfall=shortfall, available=available)

"""Planning steps of a run: optimise transfers, plan procurement on the remaining need, explain everything."""

from __future__ import annotations

import math
from datetime import timedelta

import pandas as pd

from . import montecarlo as mc
from . import optimizer as opt
from . import procurement as proc
from .explain import Names, explain_expiry, explain_procurement, explain_transfer
from .run_context import RunContext
from .types import Key, Record

EXPIRY_ACTION_WINDOW_DAYS = 120  # expiring batches flagged for action within this window


def _optimizer_facility(ctx: RunContext, key: Key, facility: pd.Series, waste_by_batch: dict[int, int]) -> Record:
    """What the optimizer needs to know about one facility for one medicine."""
    facility_id, _ = key
    mean_demand = ctx.daily_mean[key]
    return dict(
        id=int(facility_id),
        code=facility.code,
        is_warehouse=bool(facility.demand_mult == 0),
        mu=mean_demand,
        sd=ctx.demand_sd(key),
        usable=ctx.usable(key),
        arrivals_soon=sum(arrival["qty"] for arrival in ctx.arrivals.get(key, []) if arrival["day"] <= 7),
        p_stockout_14=ctx.simulations[key].p_stockout(14) if mean_demand > 0 else 0.0,
        has_cold_chain=int(facility.has_cold_chain),
        batches=[
            dict(
                id=int(batch.id),
                batch_no=batch.batch_no,
                qty=int(batch.quantity),
                expiry_day=int(batch.expiry_day),
                projected_waste=int(waste_by_batch.get(batch.id, 0)),
            )
            for batch in ctx.batches(key).itertuples()
        ],
    )


def optimize(ctx: RunContext, expiry: pd.DataFrame) -> list[Record]:
    """Solve the redistribution MILP for every medicine."""
    routes = {(int(route["from_id"]), int(route["to_id"])): route for route in ctx.dataset.routes.to_dict("records")}
    waste_by_batch = dict(zip(expiry.batch_id, expiry.projected_waste, strict=True)) if not expiry.empty else {}
    results: list[Record] = []
    for medicine_id, medicine in ctx.medicines.iterrows():
        facilities = [
            _optimizer_facility(ctx, (facility_id, medicine_id), facility, waste_by_batch)
            for facility_id, facility in ctx.facilities.iterrows()
        ]
        medicine_info = dict(
            id=int(medicine_id),
            ven=medicine.ven,
            unit_cost=float(medicine.unit_cost),
            cold_chain=int(medicine.cold_chain),
        )
        results.append(opt.solve_medicine(medicine_info, facilities, routes))
    return results


Arrival = tuple[float, float, float, float]  # (quantity, arrival day, sd of arrival day, expiry day)


def _planned_arrivals(opt_results: list[Record]) -> dict[Key, list[Arrival]]:
    """Every planned trip as an arrival at its recipient, so 'after' risk includes all inbound transfers."""
    arrivals: dict[Key, list[Arrival]] = {}
    for result in opt_results:
        for trip in result["trips"]:
            day = math.ceil(trip["travel_hours"] / 24.0)
            arrivals.setdefault((trip["to_id"], result["medicine_id"]), []).extend(
                (batch["quantity"], day, 0.0, batch["expiry_day"]) for batch in trip["batches"]
            )
    return arrivals


def _transfer_record(ctx: RunContext, result: Record, trip: Record, inbound: list[Arrival]) -> Record:
    """One transfer with stock and stockout risk before and after, for both recipient and donor."""
    medicine_id = result["medicine_id"]
    donor, recipient = trip["from_id"], trip["to_id"]
    quantity = int(trip["quantity"])
    recipient_before = ctx.simulations[(recipient, medicine_id)]
    donor_before = ctx.simulations[(donor, medicine_id)]
    recipient_after = mc.run(ctx.mc_input((recipient, medicine_id), extra_arrivals=inbound))
    removed = {batch["batch_id"]: batch["quantity"] for batch in trip["batches"]}
    donor_after = mc.run(ctx.mc_input((donor, medicine_id), remove=removed))
    donor_stock, recipient_stock = ctx.usable((donor, medicine_id)), ctx.usable((recipient, medicine_id))
    codes = ctx.medicines.loc[medicine_id].code, ctx.facilities.loc[donor].code, ctx.facilities.loc[recipient].code
    return dict(
        id="T-{}-{}-{}".format(*codes),
        medicine_id=int(medicine_id),
        from_id=int(donor),
        to_id=int(recipient),
        quantity=quantity,
        batches=[
            dict(batch, expiry_date=(ctx.as_of + timedelta(days=batch["expiry_day"])).isoformat())
            for batch in trip["batches"]
        ],
        distance_km=trip["distance_km"],
        eta_hours=trip["travel_hours"],
        cost=trip["cost"],
        rescued_units=int(trip["rescued_units"]),
        rescued_value=round(trip["rescued_units"] * float(ctx.medicines.loc[medicine_id].unit_cost), 2),
        donor_stock_before=donor_stock,
        donor_stock_after=donor_stock - quantity,
        donor_reserve=math.ceil(result["reserve"].get(donor, 0)),
        recipient_stock_before=recipient_stock,
        recipient_stock_after=recipient_stock + quantity,
        recipient_need=int(result["need"].get(recipient, 0)),
        recipient_p7_before=round(recipient_before.p_stockout(7), 3),
        recipient_p7_after=round(recipient_after.p_stockout(7), 3),
        recipient_p14_before=round(recipient_before.p_stockout(14), 3),
        recipient_p14_after=round(recipient_after.p_stockout(14), 3),
        recipient_p30_before=round(recipient_before.p_stockout(30), 3),
        recipient_p30_after=round(recipient_after.p_stockout(30), 3),
        donor_p14_before=round(donor_before.p_stockout(14), 3),
        donor_p14_after=round(donor_after.p_stockout(14), 3),
        donor_p30_before=round(donor_before.p_stockout(30), 3),
        donor_p30_after=round(donor_after.p_stockout(30), 3),
        binding=[limit for limit in result["binding"] if limit["facility_id"] in (donor, recipient)],
        shortfall_after=int(result["shortfall"].get(recipient, 0)),
    )


def plan_transfers(ctx: RunContext, opt_results: list[Record]) -> list[Record]:
    """Turn optimizer trips into transfers, most urgent recipient first."""
    inbound = _planned_arrivals(opt_results)
    transfers = [
        _transfer_record(ctx, result, trip, inbound[(trip["to_id"], result["medicine_id"])])
        for result in opt_results
        for trip in result["trips"]
    ]
    transfers.sort(key=lambda transfer: (-transfer["recipient_p7_before"], -transfer["quantity"]))
    return transfers


def transfer_blocks(ctx: RunContext, opt_results: list[Record]) -> dict[Key, str]:
    """Plain-language reason why redistribution could not cover a facility's need."""
    blocks: dict[Key, str] = {}
    for result in opt_results:
        cold_chain = bool(ctx.medicines.loc[result["medicine_id"]].cold_chain)
        reasons = {
            "infeasible_routes": "Transfer not possible: no cold-chain capable route reaches this facility"
            if cold_chain
            else "Transfer not possible: no route delivers usable stock before it expires",
            "no_donor": "No facility has surplus that can be released without breaking its own 14-day reserve",
        }
        default = "Redistribution covers only part of the need; donors are at their reserve limit"
        for facility_id in result["shortfall"]:
            blocks[(facility_id, result["medicine_id"])] = reasons.get(result["status"], default)
    return blocks


def _transfer_totals(transfers: list[Record]) -> tuple[dict[Key, int], dict[Key, int]]:
    """Units each series receives and sends under the transfer plan."""
    inbound: dict[Key, int] = {}
    outbound: dict[Key, int] = {}
    for transfer in transfers:
        to_key = (transfer["to_id"], transfer["medicine_id"])
        from_key = (transfer["from_id"], transfer["medicine_id"])
        inbound[to_key] = inbound.get(to_key, 0) + transfer["quantity"]
        outbound[from_key] = outbound.get(from_key, 0) + transfer["quantity"]
    return inbound, outbound


def plan_procurement(
    ctx: RunContext, risk: pd.DataFrame, transfers: list[Record], blocks: dict[Key, str]
) -> list[Record]:
    """Plan purchases on the need that remains after the planned transfers."""
    inbound, outbound = _transfer_totals(transfers)
    emergency_row = ctx.suppliers[ctx.suppliers.is_emergency == 1].reset_index().iloc[0].to_dict()
    emergency = emergency_row | {"id": int(emergency_row["id"])}
    plan: list[Record] = []
    for row in risk.itertuples():
        key = (row.facility_id, row.medicine_id)
        medicine = ctx.medicines.loc[row.medicine_id].to_dict() | {"id": int(row.medicine_id)}
        supplier_id = 1 if row.medicine_id % 2 == 1 else 2
        supplier = ctx.suppliers.loc[supplier_id].to_dict() | {"id": supplier_id}
        on_order = sum(arrival["qty"] for arrival in ctx.arrivals.get(key, []))
        received, sent = inbound.get(key, 0), outbound.get(key, 0)
        position = row.usable_stock + on_order + received - sent
        # stockout probability before a regular order could arrive, after planned transfers
        within_week = int(supplier["lead_mean"]) <= 7
        if received:
            transfer = next(plan for plan in transfers if (plan["to_id"], plan["medicine_id"]) == key)
            p_before = transfer["recipient_p7_after"] if within_week else transfer["recipient_p14_after"]
        else:
            p_before = row.p_stockout_7 if within_week else row.p_stockout_14
        order = proc.plan_item(row.mean_daily_demand, row.demand_sd, position, medicine, supplier, emergency, p_before)
        if order:
            plan.append(
                dict(
                    facility_id=int(row.facility_id),
                    medicine_id=int(row.medicine_id),
                    usable_stock=int(row.usable_stock),
                    on_order=int(on_order),
                    inbound_transfers=int(received),
                    outbound_transfers=int(sent),
                    transfer_block=blocks.get(key),
                    mean_daily_demand=row.mean_daily_demand,
                    p_stockout_before_delivery=round(float(p_before), 3),
                    expected_arrival=(ctx.as_of + timedelta(days=int(order["lead_days"]))).isoformat(),
                    **order,
                )
            )
    plan.sort(key=lambda order: (order["urgency"] != "URGENT", -order["p_stockout_before_delivery"], -order["cost"]))
    return plan


def recommendations(
    ctx: RunContext,
    risk: pd.DataFrame,
    expiry: pd.DataFrame,
    transfers: list[Record],
    procurement: list[Record],
    decisions: dict[str, Record],
) -> list[Record]:
    """Explain transfers, urgent orders and unrescued expiring batches, most important first."""
    names = Names(facilities=ctx.facilities, medicines=ctx.medicines)
    recs = [explain_transfer(transfer, risk, names, ctx.as_of) for transfer in transfers]
    recs += [
        explain_procurement(order, risk, names, ctx.as_of) for order in procurement if order["urgency"] == "URGENT"
    ]
    moved = {batch["batch_id"] for transfer in transfers for batch in transfer["batches"]}
    if not expiry.empty:
        expiring = expiry[(expiry.projected_waste > 0) & (expiry.days_to_expiry <= EXPIRY_ACTION_WINDOW_DAYS)]
        recs += [
            explain_expiry(batch, names, ctx.as_of) for batch in expiring.itertuples() if batch.batch_id not in moved
        ]
    for rec in recs:
        rec["status"] = decisions.get(rec["id"], {}).get("status", "PENDING")
    recs.sort(key=lambda rec: (rec["status"] != "PENDING", rec["priority"]))
    return recs

"""Rule-based decision explanations.

This is NOT a language model. Each answer is a template filled only with values computed by the
forecast, risk, expiry, optimizer and procurement engines. Every recommendation answers:
what is happening, why, who is affected, what to do, what happens if nothing is done, and the impact.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

from .types import Record

ENGINE_LABEL = "Rule-based explanation generated from computed values (no LLM)"
MAX_REASONS = 3  # computed drivers quoted in "why"


@dataclass(frozen=True)
class Names:
    """Lookup tables for display names: facilities and medicines, each indexed by id."""

    facilities: pd.DataFrame
    medicines: pd.DataFrame


def _pct(probability: float) -> str:
    return f"{probability * 100:.0f}%"


def _risk_row(risk: pd.DataFrame, facility_id: int, medicine_id: int) -> pd.Series | None:
    rows = risk[(risk.facility_id == facility_id) & (risk.medicine_id == medicine_id)]
    return rows.iloc[0] if not rows.empty else None


def _top_reasons(risk_row: pd.Series | None) -> list[str]:
    """The strongest computed drivers of a series' stockout risk, as sentences."""
    drivers = risk_row.drivers if risk_row is not None else []
    return [driver["text"] for driver in drivers][:MAX_REASONS]


def _transfer_impact(transfer: Record) -> Record:
    """Before/after risk for recipient and donor, waste avoided and cost."""
    return dict(
        recipient_p7=[transfer["recipient_p7_before"], transfer["recipient_p7_after"]],
        recipient_p30=[transfer["recipient_p30_before"], transfer["recipient_p30_after"]],
        donor_p14=[transfer["donor_p14_before"], transfer["donor_p14_after"]],
        donor_p30=[transfer["donor_p30_before"], transfer["donor_p30_after"]],
        waste_avoided_units=transfer["rescued_units"],
        waste_avoided_value=transfer["rescued_value"],
        transfer_cost=transfer["cost"],
    )


def explain_transfer(transfer: Record, risk: pd.DataFrame, names: Names, as_of: date) -> dict[str, Any]:
    """Six-question explanation of an optimizer transfer, as a TRANSFER recommendation."""
    medicine = names.medicines.loc[transfer["medicine_id"]]
    donor, recipient = names.facilities.loc[transfer["from_id"]], names.facilities.loc[transfer["to_id"]]
    risk_row = _risk_row(risk, transfer["to_id"], transfer["medicine_id"])
    why = _top_reasons(risk_row)
    if transfer["rescued_units"]:
        why.append(f"{donor['name']} holds {transfer['rescued_units']} units it is projected not to use before expiry")
    binding = (
        "; ".join(limit["detail"] for limit in transfer["binding"])
        or "no constraint is binding; the full need is covered"
    )
    stockout = (
        risk_row.expected_stockout_date
        if risk_row is not None and risk_row.expected_stockout_date
        else "beyond 30 days"
    )
    batches = ", ".join(
        f"{batch['batch_no']} ({batch['quantity']} units, expires {batch['expiry_date']})"
        for batch in transfer["batches"]
    )
    wasted = (
        f" {transfer['rescued_units']} units at {donor['name']} expire unused (INR {transfer['rescued_value']:,.0f})."
        if transfer["rescued_units"]
        else ""
    )
    return dict(
        id=transfer["id"],
        type="TRANSFER",
        priority=1 if transfer["recipient_p7_before"] >= 0.5 else 2,
        title=f"Transfer {transfer['quantity']} units of {medicine['name']} "
        f"from {donor['name']} to {recipient['name']}",
        medicine_id=transfer["medicine_id"],
        facility_ids=[transfer["from_id"], transfer["to_id"]],
        what=f"{medicine['name']} at {recipient['name']} has a {_pct(transfer['recipient_p7_before'])} chance of "
        f"stocking out within 7 days "
        f"({risk_row.days_of_stock if risk_row is not None else '?'} days of usable stock).",
        why=why,
        affected=[recipient["name"] + " (shortage risk)", donor["name"] + " (donor)"],
        action=f"Transfer {transfer['quantity']} units [{batches}] from {donor['name']} to {recipient['name']}: "
        f"{transfer['distance_km']} km, ETA {transfer['eta_hours']:.1f} h, cost INR {transfer['cost']:,.0f}.",
        if_no_action=f"Expected stockout at {recipient['name']} on {stockout}; P(stockout in 30 days) = "
        f"{_pct(transfer['recipient_p30_before'])}." + wasted,
        impact=_transfer_impact(transfer),
        constraints=binding
        + ". The donor's 14-day reserve is protected; its routine reorder is raised in the procurement plan.",
        engine=ENGINE_LABEL,
        payload=transfer,
    )


def explain_procurement(order: Record, risk: pd.DataFrame, names: Names, as_of: date) -> dict[str, Any]:
    """Six-question explanation of an urgent purchase order, as an ORDER recommendation."""
    medicine = names.medicines.loc[order["medicine_id"]]
    facility = names.facilities.loc[order["facility_id"]]
    risk_row = _risk_row(risk, order["facility_id"], order["medicine_id"])
    why = _top_reasons(risk_row)
    if order.get("transfer_block"):
        why.append(order["transfer_block"])
    elif order["inbound_transfers"]:
        why.append(f"Redistribution covers only {order['inbound_transfers']} units; no donor can release more")
    else:
        why.append("No facility has surplus that can be transferred without breaking its own reserve")
    if_no_action = (
        f"Expected stockout on {risk_row.expected_stockout_date or 'within the horizon'}; "
        f"expected unmet demand {risk_row.expected_unmet:.0f} units over 30 days."
        if risk_row is not None
        else ""
    )
    return dict(
        id=f"P-{medicine['code']}-{facility['code']}",
        type="EMERGENCY_PROCURE",
        priority=1,
        title=f"Emergency order: {order['quantity']} units of {medicine['name']} for {facility['name']}",
        medicine_id=order["medicine_id"],
        facility_ids=[order["facility_id"]],
        what=f"{medicine['name']} at {facility['name']} has a {_pct(order['p_stockout_before_delivery'])} chance "
        f"of stocking out before a regular order could arrive.",
        why=why,
        affected=[facility["name"]],
        action=f"Order {order['quantity']} units from {order['supplier']} (lead time {order['lead_days']:.0f} days), "
        f"INR {order['cost']:,.0f} incl. INR {order['premium']:,.0f} emergency premium.",
        if_no_action=if_no_action,
        impact=dict(order_cost=order["cost"], premium=order["premium"], quantity=order["quantity"]),
        constraints=f"Reorder point {order['reorder_point']}, order-up-to {order['order_up_to']}, "
        f"service level {order['service_level']:.0%} ({medicine['ven']} class)",
        engine=ENGINE_LABEL,
        payload=order,
    )


def explain_expiry(batch: Any, names: Names, as_of: date) -> dict[str, Any]:
    """Six-question explanation for a batch projected to expire unused (`batch` is an expiry-table row tuple)."""
    medicine = names.medicines.loc[batch.medicine_id]
    facility = names.facilities.loc[batch.facility_id]
    return dict(
        id=f"E-{batch.batch_no}",
        type="EXPIRY_ACTION",
        priority=3,
        title=f"{int(batch.projected_waste)} units of {medicine['name']} at {facility['name']} will expire unused",
        medicine_id=int(batch.medicine_id),
        facility_ids=[int(batch.facility_id)],
        what=f"Batch {batch.batch_no} ({int(batch.quantity)} units) expires on {batch.expiry_date.isoformat()} "
        f"({int(batch.days_to_expiry)} days).",
        why=[
            f"At forecast demand only {int(batch.projected_use)} units will be used first-expiry-first-out "
            "before that date",
            "No facility currently has a shortage this batch could cover before expiry",
        ],
        affected=[facility["name"]],
        action="Dispense this batch first (FEFO), offer it to facilities in the network, or arrange supplier return.",
        if_no_action=f"{int(batch.projected_waste)} units wasted, value INR {float(batch.waste_value):,.0f}.",
        impact=dict(waste_units=int(batch.projected_waste), waste_value=float(batch.waste_value)),
        constraints="No transfer is feasible: recipients could not consume it before expiry or have no need.",
        engine=ENGINE_LABEL,
        payload=dict(batch_id=int(batch.batch_id)),
    )

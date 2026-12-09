"""Procurement planning on the need left after redistribution.

Reorder point (demand and lead-time uncertainty):
    ROP = mu * L + z * sqrt(L * sd^2 + mu^2 * sd_L^2)
Order-up-to level  S = mu * (L + review) + z * sd * sqrt(L + review)
Order quantity     Q = S - (usable stock + open orders + inbound transfers), rounded up to pack size,
                   capped at what can be consumed within 80% of shelf life (overstock guard).
Service level by VEN class: Vital 99%, Essential 95%, Non-essential 90%.
Order is placed when position < ROP + demand over the review period (periodic review).
URGENT when P(stockout before the regular supplier can deliver) > 0.5 -> emergency supplier.
"""

from __future__ import annotations

import math

from .types import Record

SERVICE_LEVEL = {"V": 0.99, "E": 0.95, "N": 0.90}  # by VEN class: vital, essential, non-essential
Z_SCORE = {"V": 2.326, "E": 1.645, "N": 1.2816}  # one-sided normal quantile of each service level
REVIEW_DAYS = 14
SHELF_LIFE_USE = 0.8  # never order more than can be used within 80% of shelf life
URGENT_P = 0.5  # stockout before regular delivery more likely than this -> emergency supplier


def reorder_point(mean: float, sd: float, lead_mean: float, lead_sd: float, z_score: float) -> float:
    """Demand over the lead time plus safety stock for both demand and lead-time variability."""
    return mean * lead_mean + z_score * math.sqrt(lead_mean * sd * sd + mean * mean * lead_sd * lead_sd)


def plan_item(
    mu: float,
    sd: float,
    position: float,
    med: Record,
    supplier: Record,
    emergency: Record,
    p_stockout_before_delivery: float,
) -> Record | None:
    """Plan one purchase order for a facility x medicine, or return None if no order is needed.

    Args:
        mu: mean daily demand.
        sd: standard deviation of daily demand.
        position: usable stock + open orders + inbound transfers, in units.
        med: medicine row (ven, pack_size, unit_cost, shelf_life_days).
        supplier: the regular supplier (id, name, lead_mean, lead_sd, price_mult).
        emergency: the emergency supplier, used when the order is urgent.
        p_stockout_before_delivery: P(stockout before the regular supplier could deliver).
    """
    if mu <= 0:
        return None
    z_score = Z_SCORE.get(med["ven"], 1.645)
    rop = reorder_point(mu, sd, supplier["lead_mean"], supplier["lead_sd"], z_score)
    urgent = p_stockout_before_delivery > URGENT_P
    # periodic review: order now if the position will not last through the next review + lead time
    if position > rop + mu * REVIEW_DAYS and not urgent:
        return None
    chosen = emergency if urgent else supplier
    chosen_lead = chosen["lead_mean"]
    order_up_to = mu * (chosen_lead + REVIEW_DAYS) + z_score * sd * math.sqrt(chosen_lead + REVIEW_DAYS)
    shortfall = min(order_up_to - position, mu * med["shelf_life_days"] * SHELF_LIFE_USE)
    if shortfall <= 0:
        return None
    pack = int(med["pack_size"]) or 1
    quantity = int(math.ceil(shortfall / pack) * pack)
    price = med["unit_cost"] * chosen["price_mult"]
    return dict(
        reorder_point=round(rop, 1),
        order_up_to=round(order_up_to, 1),
        position=round(position, 1),
        quantity=quantity,
        supplier_id=int(chosen["id"]),
        supplier=chosen["name"],
        lead_days=chosen_lead,
        unit_price=round(price, 2),
        cost=round(quantity * price, 2),
        urgency="URGENT" if urgent else "ROUTINE",
        service_level=SERVICE_LEVEL[med["ven"]],
        premium=round(quantity * med["unit_cost"] * (chosen["price_mult"] - 1), 2) if urgent else 0.0,
    )

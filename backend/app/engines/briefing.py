"""Daily briefing: the assistant's summary for whoever is using MedSupply.

Built only from computed results. For the district supply officer it ranks the district's most urgent actions;
for a facility in-charge it lists what matters at that facility and phrases each item as their next step.
"""

from __future__ import annotations

import pandas as pd

from .types import Record

MAX_ACTIONS = 5
WATCH_THRESHOLD = 0.2  # medium risk: worth watching even if no action is due yet


def build_briefing(risk: pd.DataFrame, recommendations: list[Record], procurement: list[Record], ctx: Record) -> Record:
    """Return a headline, prioritised actions and a watch list for the given user context."""
    f_id = ctx.get("facility_id")
    scope = risk if f_id is None else risk[risk.facility_id == f_id]
    pending = [rec for rec in recommendations if rec["status"] == "PENDING"]
    critical = scope[scope.p_stockout_7 >= 0.5].sort_values("p_stockout_7", ascending=False)
    watch = scope[(scope.p_stockout_14 >= WATCH_THRESHOLD) & (scope.p_stockout_7 < 0.5)]
    orders = [order for order in procurement if f_id is None or order["facility_id"] == f_id]
    waste_value = float(scope.projected_waste_value.sum()) if not scope.empty else 0.0

    where = "the district" if f_id is None else ctx["facility_name"]
    if critical.empty:
        headline = f"No medicine at {where} is likely to run out this week."
    else:
        top = critical.iloc[0]
        headline = (
            f"{len(critical)} medicine(s) at {where} are likely to run out within 7 days; "
            f"most urgent: {top.medicine} at {top.facility} ({top.p_stockout_7:.0%} chance)."
        )

    actions = [
        dict(
            rec_id=rec["id"],
            type=rec["type"],
            priority=rec["priority"],
            text=rec.get("your_action") or rec["action"],
            title=rec["title"],
        )
        for rec in sorted(pending, key=lambda rec: rec["priority"])[:MAX_ACTIONS]
    ]
    return dict(
        role=ctx.get("label", "District supply officer"),
        headline=headline,
        actions=actions,
        stats=dict(
            critical=len(critical),
            watch=len(watch),
            pending_decisions=len(pending),
            urgent_orders=sum(1 for order in orders if order["urgency"] == "URGENT"),
            routine_orders=sum(1 for order in orders if order["urgency"] != "URGENT"),
            projected_waste_value=round(waste_value, 2),
        ),
        watch_list=[
            dict(facility=item.facility, medicine=item.medicine, p_stockout_14=float(item.p_stockout_14))
            for item in watch.sort_values("p_stockout_14", ascending=False).head(MAX_ACTIONS).itertuples()
        ],
    )

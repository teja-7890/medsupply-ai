"""Display rows shared by the JSON endpoints and the CSV exports: engine output plus human-readable names."""

from __future__ import annotations

import pandas as pd

from ..engines.types import Record
from ..state import get_state
from .serialize import label, lookups


def transfer_rows() -> list[Record]:
    """Planned transfers with facility and medicine names."""
    facilities, medicines = lookups()
    return [
        transfer
        | dict(
            from_name=facilities.loc[transfer["from_id"]]["name"],
            to_name=facilities.loc[transfer["to_id"]]["name"],
            medicine=medicines.loc[transfer["medicine_id"]]["name"],
        )
        for transfer in get_state().run["transfers"]
    ]


def procurement_rows(ctx: Record) -> list[Record]:
    """Purchase orders visible in the given user context, with names."""
    rows: list[Record] = get_state().run["procurement"]
    if ctx["facility_id"] is not None:
        rows = [order for order in rows if order["facility_id"] == ctx["facility_id"]]
    return label(pd.DataFrame(rows)).to_dict("records") if rows else []

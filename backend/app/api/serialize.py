"""Turn engine results (pandas / numpy / dates) into JSON-safe, labelled API payloads."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, cast

import numpy as np
import pandas as pd

from ..engines.types import Record
from ..state import get_state


def clean(value: Any) -> Any:
    """Convert numpy/pandas/date values into JSON-safe Python values (NaN and infinity become null)."""
    if isinstance(value, dict):
        return {str(key): clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(item) for item in value]
    if isinstance(value, pd.DataFrame):
        return clean(value.to_dict("records"))
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return None if math.isnan(number) or math.isinf(number) else number
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.ndarray):
        return clean(value.tolist())
    if isinstance(value, (date, datetime, pd.Timestamp)):
        return value.isoformat()
    return value


def envelope(data: Any, run: Record | None = None, context: Record | None = None) -> Record:
    """Wrap a payload with provenance (run, scenario, time) and the user context it was computed for."""
    run = run or get_state().run
    return cast(
        Record,
        clean(
            dict(
                run_id=run["run_id"],
                scenario=run["scenario"],
                generated_at=run["generated_at"],
                as_of=run["as_of"],
                context=context or dict(role="district", label="District supply officer"),
                data=data,
            )
        ),
    )


def lookups() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Facilities and medicines indexed by id."""
    state = get_state()
    return state.dataset.facilities.set_index("id"), state.dataset.medicines.set_index("id")


def label(table: pd.DataFrame) -> pd.DataFrame:
    """Add human-readable facility and medicine names to a result table."""
    facilities, medicines = lookups()
    labelled = table.copy()
    if "facility_id" in labelled:
        labelled["facility"] = labelled.facility_id.map(facilities["name"])
        labelled["facility_code"] = labelled.facility_id.map(facilities["code"])
    if "medicine_id" in labelled:
        labelled["medicine"] = labelled.medicine_id.map(medicines["name"])
        labelled["ven"] = labelled.medicine_id.map(medicines["ven"])
        labelled["category"] = labelled.medicine_id.map(medicines["category"])
    return labelled

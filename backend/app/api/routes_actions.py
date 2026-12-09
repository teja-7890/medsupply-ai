"""State-changing endpoints: decisions, simulations and the demo reset.

All are rate limited and, when API_TOKEN is configured, require a bearer token.
"""

from __future__ import annotations

from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from ..config import settings
from ..engines import simulator
from ..engines.types import Record
from ..schemas import REC_ID_PATTERN, DecisionRequest, ScenarioRequest
from ..security import RateLimiter
from ..state import get_state
from .auth import require_token
from .context import may_decide, resolve_context
from .serialize import clean, envelope, label, lookups

rate_limit = RateLimiter(settings.rate_limit_per_minute, trusted_proxies=settings.trusted_proxy_hops)
router = APIRouter(prefix="/api", tags=["actions"], dependencies=[Depends(rate_limit), Depends(require_token)])


@router.post("/recommendations/{rec_id}/decision")
def decide(rec_id: Annotated[str, Path(pattern=REC_ID_PATTERN)], body: DecisionRequest) -> dict[str, Any]:
    """Approve or reject a recommendation. A facility in-charge may only decide on their own facility's items."""
    ctx = resolve_context(body.facility)
    state = get_state()
    with state.lock:
        rec = next((candidate for candidate in state.run["recommendations"] if candidate["id"] == rec_id), None)
        if rec is None:
            raise HTTPException(404, "recommendation not found")
        if not may_decide(rec, ctx):
            raise HTTPException(403, "This recommendation does not involve your facility")
        try:
            result = state.decide(rec_id, body.decision, body.note, actor=ctx["label"])
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
    return envelope(result, context=ctx)


def _check_facility_codes(transforms: list[Record], known: set[str]) -> None:
    """Reject scenarios that name a facility code the district does not have (HTTP 422)."""
    for transform in transforms:
        codes = transform.get("facility_codes", [])
        if "facility_code" in transform:
            codes = [*codes, transform["facility_code"]]
        unknown = [code for code in codes if code not in known]
        if unknown:
            raise HTTPException(422, f"Unknown facility code(s): {', '.join(unknown)}")


SIMULATION_RISK_COLUMNS = [
    "facility",
    "medicine",
    "p_stockout_7",
    "p_stockout_14",
    "days_of_stock",
    "mean_daily_demand",
]


@router.post("/simulate")
def simulate(body: ScenarioRequest) -> dict[str, Any]:
    """Run a what-if scenario through the full pipeline and compare four response policies."""
    state = get_state()
    facilities, medicines = lookups()
    transforms = [transform.model_dump(exclude_none=True) for transform in body.transforms]
    _check_facility_codes(transforms, set(facilities.code))
    result = simulator.simulate(state.dataset, state.champion, state.evaluation["per_series"], transforms, body.name)
    result["top_risks"] = label(result["top_risks"])[SIMULATION_RISK_COLUMNS]
    result["transfers"] = [
        dict(
            from_name=facilities.loc[transfer["from_id"]]["name"],
            to_name=facilities.loc[transfer["to_id"]]["name"],
            medicine=medicines.loc[transfer["medicine_id"]]["name"],
            quantity=transfer["quantity"],
        )
        for transfer in result["transfers"]
    ]
    payload = dict(
        run_id=result["run_id"], scenario=result["scenario"], generated_at=result["generated_at"], data=result
    )
    return cast(dict[str, Any], clean(payload))


@router.post("/reset")
def reset(seed: Annotated[int, Query(ge=1, le=10_000)] = 42) -> dict[str, Any]:
    """Regenerate the demo data and clear all decisions (can be disabled with ENABLE_RESET=false)."""
    if not settings.enable_reset:
        raise HTTPException(403, "Reset is disabled on this deployment")
    state = get_state()
    with state.lock:
        state.reset(seed)
    return envelope(dict(status="reset", seed=seed))

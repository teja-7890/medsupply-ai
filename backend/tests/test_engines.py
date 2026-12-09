"""Invariant and workflow tests for the MedSupply engines and API."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.data.generator import generate
from app.engines import montecarlo as mc
from app.engines import simulator
from app.main import app
from app.state import AppState


@pytest.fixture(scope="module")
def state():
    return AppState(seed=42)


def test_generator_is_deterministic():
    first, second = generate(42), generate(42)
    assert first.batches.equals(second.batches)
    assert first.consumption.qty.sum() == second.consumption.qty.sum()


def test_no_negative_inventory(state):
    assert (state.dataset.batches.quantity >= 0).all()
    assert (state.dataset.consumption.qty >= 0).all()


def test_demo_stockout_detected(state):
    risk = state.run["risk"]
    facilities = state.dataset.facilities.set_index("code")
    medicines = state.dataset.medicines.set_index("code")
    is_case = (risk.facility_id == facilities.loc["PHC-3"].id) & (risk.medicine_id == medicines.loc["AMX500"].id)
    row = risk[is_case].iloc[0]
    assert row.p_stockout_7 > 0.8
    assert any(driver["factor"] == "supplier_delay" for driver in row.drivers)


def test_probabilities_are_monotonic(state):
    risk = state.run["risk"]
    assert (risk.p_stockout_7 <= risk.p_stockout_14 + 1e-9).all()
    assert (risk.p_stockout_14 <= risk.p_stockout_30 + 1e-9).all()


def test_transfers_respect_reserve_and_expiry(state):
    run = state.run
    assert run["transfers"], "expected at least one transfer"
    for transfer in run["transfers"]:
        assert transfer["donor_stock_after"] >= transfer["donor_reserve"] - 1, "donor pushed below its reserve"
        assert transfer["quantity"] > 0
        for batch in transfer["batches"]:
            assert batch["expiry_day"] > transfer["eta_hours"] / 24.0, "expired stock moved"
        assert transfer["recipient_p7_after"] <= transfer["recipient_p7_before"]


def test_cold_chain_blocks_transfer_and_triggers_emergency_order(state):
    ids = [rec["id"] for rec in state.run["recommendations"]]
    assert "P-INSR-PHC-2" in ids
    facilities = state.dataset.facilities
    phc_ids = list(facilities[facilities.type == "PHC"].id)
    assert not any(
        transfer["id"].startswith("T-INSR") and transfer["to_id"] in phc_ids for transfer in state.run["transfers"]
    )


def test_fefo_expiry_projection(state):
    expiry = state.run["expiry"]
    assert (expiry.projected_use + expiry.projected_waste <= expiry.quantity + 1).all()
    assert expiry.projected_waste.sum() > 0


def test_montecarlo_common_random_numbers():
    series = mc.SeriesInput(key=(1, 1), mu=np.full(30, 10.0), k=8, batches=[(50, 100)], seed=7)
    first, second = mc.run(series), mc.run(series)
    assert np.array_equal(first.first_stockout, second.first_stockout)
    more = mc.SeriesInput(
        key=(1, 1), mu=np.full(30, 10.0), k=8, batches=[(50, 100)], arrivals=[(200, 3, 0, 300)], seed=7
    )
    assert mc.run(more).p_stockout(14) <= first.p_stockout(14)


def test_api_approve_flow_updates_risk_and_audit():
    client = TestClient(app)
    client.post("/api/reset")
    recs = client.get("/api/recommendations").json()["data"]["rows"]
    transfer = next(rec for rec in recs if rec["type"] == "TRANSFER")
    before = client.get("/api/overview").json()["data"]["kpis"]["at_risk_7d"]
    response = client.post(f"/api/recommendations/{transfer['id']}/decision", json={"decision": "approve"})
    assert response.status_code == 200
    after = client.get("/api/overview").json()["data"]["kpis"]["at_risk_7d"]
    assert after <= before
    audit = client.get("/api/audit").json()["data"]["rows"]
    events = [entry["event"] for entry in audit if entry["recommendation_id"] == transfer["id"]]
    assert "APPROVED" in events
    assert "OUTCOME" in events
    again = client.post(f"/api/recommendations/{transfer['id']}/decision", json={"decision": "approve"})
    assert again.status_code in (404, 409)


def test_simulator_policies_differ():
    client = TestClient(app)
    response = client.post("/api/simulate", json={"transforms": [{"type": "demand", "multiplier": 2.0}]})
    policies = response.json()["data"]["policies"]
    assert len(policies) == 4
    assert policies[0]["expected_stockout_days"] > policies[3]["expected_stockout_days"]


def test_forecast_near_noise_floor_and_probabilities_calibrated(state):
    accuracy = state.audit_accuracy
    assert accuracy["gap_to_floor"] < 0.15, "champion forecast should be within 15% of the irreducible noise floor"
    assert 0.72 <= accuracy["interval_coverage"] <= 0.88, "80% intervals should cover roughly 80% of held-out days"
    calibration = accuracy["stockout_calibration"]
    assert calibration["brier_skill_score"] > 0.3
    for bin_ in calibration["bins"]:
        assert abs(bin_["predicted"] - bin_["observed"]) < 0.1, f"miscalibrated bin {bin_}"


def test_different_seeds_give_different_districts():
    assert not generate(7).consumption.qty.equals(generate(8).consumption.qty)


def test_monte_carlo_without_any_stock_runs_out_on_the_first_demand_day():
    inp = mc.SeriesInput(key=(1, 1), mu=np.full(mc.HORIZON, 5.0), k=5.0, batches=[], seed=3)
    res = mc.run(inp)
    assert res.p_stockout(1) > 0.95
    assert res.waste.sum() == 0
    assert (res.unmet >= res.unmet_14).all()
    assert (res.stockout_days >= res.stockout_days_14).all()


@pytest.mark.parametrize("preset_id", ["closure", "stock_loss", "multi"])
def test_every_policy_is_consistent_under_disruption(state, preset_id):
    preset = next(candidate for candidate in simulator.PRESETS if candidate["id"] == preset_id)
    out = simulator.simulate(state.dataset, state.champion, state.evaluation["per_series"], preset["transforms"])
    nothing, *_, combined = out["policies"]
    assert combined["expected_stockout_days"] <= nothing["expected_stockout_days"]
    for policy in out["policies"]:
        assert policy["projected_waste_units"] >= 0
        assert policy["projected_waste_value"] >= 0
        assert policy["cost"] >= 0

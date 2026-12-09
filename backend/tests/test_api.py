"""API contract, input validation, security and user-context tests."""

import base64
import hashlib
import re

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import main, security
from app.api import auth
from app.api.exports import safe_cell, to_csv
from app.config import Settings
from app.main import app
from app.security import RateLimiter, client_address, safe_static_file


def _request_from(host: str, forwarded_for: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded_for.encode())] if forwarded_for else []
    return Request({"type": "http", "client": (host, 1), "headers": headers})


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_every_data_response_has_provenance(client):
    for url in ["/api/overview", "/api/risk", "/api/expiry", "/api/procurement", "/api/recommendations"]:
        body = client.get(url).json()
        assert {"run_id", "scenario", "generated_at", "as_of", "context", "data"} <= body.keys(), url


def test_security_headers_present(client):
    headers = client.get("/api/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in headers["content-security-policy"]


@pytest.mark.parametrize(
    "payload",
    [
        {"transforms": [{"type": "demand", "multiplier": 99}]},  # out of range
        {"transforms": [{"type": "supplier_delay", "days": -3}]},  # negative
        {"transforms": [{"type": "stock_loss", "fraction": 1.5}]},  # > 100 %
        {"transforms": [{"type": "unknown"}]},  # bad type
        {"transforms": []},  # empty
        {"transforms": [{"type": "closure", "facility_code": "<script>"}]},  # injection-like code
        {"transforms": [{"type": "demand", "multiplier": 2, "evil": 1}]},  # unknown field
    ],
)
def test_simulate_rejects_invalid_input(client, payload):
    assert client.post("/api/simulate", json=payload).status_code == 422


def test_simulate_rejects_unknown_facility(client):
    response = client.post("/api/simulate", json={"transforms": [{"type": "closure", "facility_code": "PHC-99"}]})
    assert response.status_code == 422


def test_decision_validation(client):
    assert client.post("/api/recommendations/T-X-1-2/decision", json={"decision": "maybe"}).status_code == 422
    assert client.post("/api/recommendations/bad id/decision", json={"decision": "approve"}).status_code in (404, 422)
    assert client.post("/api/recommendations/T-NOPE-1-2/decision", json={"decision": "approve"}).status_code == 404


def test_query_validation(client):
    assert client.get("/api/risk?horizon=9").status_code == 422
    assert client.get("/api/overview?facility=nope").status_code == 422
    assert client.get("/api/overview?facility=PHC-99").status_code == 404


def test_path_traversal_blocked(tmp_path):
    (tmp_path / "index.html").write_text("ok")
    secret = tmp_path.parent / "secret.txt"
    secret.write_text("secret")
    assert safe_static_file(tmp_path, "../secret.txt") is None
    assert safe_static_file(tmp_path, "index.html") == (tmp_path / "index.html").resolve()


def test_rate_limiter_blocks_bursts():
    limiter = RateLimiter(per_minute=3)
    request = _request_from("1.2.3.4")
    for _ in range(3):
        limiter(request)
    with pytest.raises(HTTPException) as refused:
        limiter(request)
    assert refused.value.status_code == 429
    limiter(_request_from("5.6.7.8"))  # other clients are unaffected


@pytest.mark.parametrize(
    ("forwarded", "hops", "expected"),
    [
        ("203.0.113.9", 0, "10.0.0.1"),  # no trusted proxy: forwarding headers are ignored
        ("203.0.113.9", 1, "203.0.113.9"),  # one proxy: the entry it appended
        ("6.6.6.6, 203.0.113.9", 1, "203.0.113.9"),  # a forged entry sent by the client is ignored
        ("6.6.6.6, 203.0.113.9, 10.0.0.7", 2, "203.0.113.9"),  # two proxies
        (None, 1, "10.0.0.1"),  # header missing: fall back to the TCP peer
    ],
)
def test_client_address_cannot_be_spoofed(forwarded, hops, expected):
    assert client_address(_request_from("10.0.0.1", forwarded), hops) == expected


def test_rate_limiter_keys_on_the_real_client_behind_a_proxy():
    limiter = RateLimiter(per_minute=1, trusted_proxies=1)
    limiter(_request_from("10.0.0.1", "1.1.1.1, 203.0.113.9"))
    with pytest.raises(HTTPException):  # rotating the forged entry does not reset the limit
        limiter(_request_from("10.0.0.1", "2.2.2.2, 203.0.113.9"))
    limiter(_request_from("10.0.0.1", "198.51.100.4"))  # a different real client is unaffected


def test_rate_limiter_memory_is_bounded(monkeypatch):
    monkeypatch.setattr(security, "MAX_TRACKED_CLIENTS", 3)
    clock = iter([0.0, 1.0, 2.0, 100.0])
    limiter = RateLimiter(per_minute=5, clock=lambda: next(clock))
    for host in ["10.0.0.1", "10.0.0.2", "10.0.0.3", "10.0.0.4"]:
        limiter(_request_from(host))
    assert list(limiter._hits) == ["10.0.0.4"]  # idle clients were forgotten when the table filled up


def test_facility_context_scopes_and_personalises(client):
    district = client.get("/api/recommendations").json()
    donor = client.get("/api/recommendations?facility=CHC-2").json()
    assert district["context"]["role"] == "district"
    assert donor["context"]["role"] == "facility"
    assert len(donor["data"]["rows"]) <= len(district["data"]["rows"])
    facility_id = donor["context"]["facility_id"]
    assert all(facility_id in rec["facility_ids"] for rec in donor["data"]["rows"])
    transfer = next(rec for rec in donor["data"]["rows"] if rec["type"] == "TRANSFER")
    assert transfer["your_action"].startswith("Pack and dispatch")
    receiver = client.get("/api/recommendations?facility=PHC-3").json()["data"]["rows"]
    assert any(rec["your_action"].startswith("Expect") for rec in receiver)


def test_facility_overview_counts_only_that_facility(client):
    phc3 = client.get("/api/overview?facility=PHC-3").json()["data"]["kpis"]
    district = client.get("/api/overview").json()["data"]["kpis"]
    assert phc3["at_risk_7d"] <= district["at_risk_7d"]


# ---------------------------------------------------------------- assistant briefing and exports
def test_briefing_adapts_to_role(client):
    district = client.get("/api/briefing").json()["data"]
    donor = client.get("/api/briefing?facility=CHC-2").json()["data"]
    assert district["role"] == "District supply officer"
    assert "district" in district["headline"]
    assert district["actions"]
    assert len(district["actions"]) <= 5
    assert donor["role"] == "In-charge, CHC Kheda"
    assert any(action["text"].startswith("Pack and dispatch") for action in donor["actions"])


def test_briefing_headline_names_most_urgent_item(client):
    phc3 = client.get("/api/briefing?facility=PHC-3").json()["data"]
    assert "Amoxicillin" in phc3["headline"]
    assert phc3["stats"]["critical"] >= 1


def test_csv_exports(client):
    orders = client.get("/api/export/procurement.csv")
    assert orders.status_code == 200
    assert orders.headers["content-type"].startswith("text/csv")
    assert "attachment" in orders.headers["content-disposition"]
    header, *rows = orders.text.strip().splitlines()
    assert header.startswith("Urgency,Facility,Medicine")
    assert rows
    transfers = client.get("/api/export/transfers.csv")
    assert "Units saved from expiry" in transfers.text.splitlines()[0]


def test_csv_formula_injection_neutralised():
    assert safe_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert safe_cell("Amoxicillin") == "Amoxicillin"
    assert safe_cell(-5) == -5
    assert "'=1+1" in to_csv([{"a": "=1+1"}], [("a", "A")])


# ---------------------------------------------------------------- authorisation by user context
def test_facility_cannot_decide_for_another_facility(client):
    recs = client.get("/api/recommendations").json()["data"]["rows"]
    transfer = next(rec for rec in recs if rec["type"] == "TRANSFER" and rec["status"] == "PENDING")
    response = client.post(
        f"/api/recommendations/{transfer['id']}/decision", json={"decision": "approve", "facility": "PHC-1"}
    )
    assert response.status_code == 403


def test_decision_records_actor_in_audit(client):
    client.post("/api/reset")
    recs = client.get("/api/recommendations?facility=PHC-2").json()["data"]["rows"]
    rec = next(candidate for candidate in recs if candidate["status"] == "PENDING")
    response = client.post(
        f"/api/recommendations/{rec['id']}/decision", json={"decision": "reject", "facility": "PHC-2"}
    )
    assert response.status_code == 200
    events = client.get("/api/audit").json()["data"]["rows"]
    assert any(entry["recommendation_id"] == rec["id"] and entry["actor"] == "In-charge, PHC Kalpi" for entry in events)


# ---------------------------------------------------------------- token, body size, headers
def test_token_required_when_configured(monkeypatch, client):
    monkeypatch.setattr(auth, "settings", Settings(api_token="s3cret"))
    body = {"transforms": [{"type": "demand", "multiplier": 1.5}]}
    assert client.post("/api/simulate", json=body).status_code == 401
    bad = {"Authorization": "Bearer wrong"}
    assert client.post("/api/simulate", json=body, headers=bad).status_code == 401
    good = {"Authorization": "Bearer s3cret"}
    assert client.post("/api/simulate", json=body, headers=good).status_code == 200


def test_oversized_body_rejected(client):
    big = {"name": "x" * 50_000, "transforms": [{"type": "demand", "multiplier": 2}]}
    assert client.post("/api/simulate", json=big).status_code == 413


def test_hsts_and_csp_without_unsafe_inline(client):
    headers = client.get("/api/health").headers
    assert "max-age" in headers["strict-transport-security"]
    assert "unsafe-inline" not in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store"


def test_every_read_endpoint_responds(client):
    for url in [
        "/api/health",
        "/api/meta",
        "/api/series/7/1",
        "/api/redistribution",
        "/api/audit",
        "/api/forecast-evaluation",
        "/api/scenarios/presets",
        "/api/recommendations?status=PENDING",
        "/api/expiry?facility=CHC-2",
        "/api/procurement?facility=PHC-2",
        "/api/risk?horizon=30&facility=PHC-3",
    ]:
        assert client.get(url).status_code == 200, url
    assert client.get("/api/series/7/999").status_code == 404


def test_api_docs_page_has_its_own_narrow_csp(client):
    page = client.get("/docs")
    assert page.status_code == 200
    csp = page.headers["content-security-policy"]
    inline = re.search(r"<script>(.*?)</script>", page.text, re.DOTALL).group(1)
    digest = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
    assert f"'sha256-{digest}'" in csp  # the one inline script is allowed by hash ...
    assert "unsafe-inline" not in csp  # ... never by 'unsafe-inline'
    assert "https://cdn.jsdelivr.net" in csp
    assert (
        client.get("/api/health")
        .headers["content-security-policy"]
        .startswith("default-src 'self'; script-src 'self';")
    )


def test_single_page_app_served_safely(monkeypatch, tmp_path, client):
    (tmp_path / "index.html").write_text("<!doctype html><title>app</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setattr(main, "settings", Settings(static_dir=tmp_path))
    assert "app" in client.get("/").text
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert "<title>app</title>" in client.get("/risk/deep/link").text  # client-side routes fall back to index
    assert "<title>app</title>" in client.get("/..%2F..%2Fetc%2Fpasswd").text  # traversal never escapes
    assert client.get("/api/does-not-exist").status_code == 404

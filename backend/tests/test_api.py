import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.simulate import SCENARIOS


@pytest.fixture(scope="module")
def client(tmp_path_factory, monkeypatch_module):
    monkeypatch_module.delenv("ANTHROPIC_API_KEY", raising=False)
    with TestClient(create_app(tmp_path_factory.mktemp("data"))) as c:
        yield c


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_health_and_list(client):
    assert client.get("/health").json()["status"] == "ok"
    items = client.get("/experiments").json()
    assert {i["id"] for i in items} == set(SCENARIOS)
    assert all(i["verdict"] == SCENARIOS[i["id"]].expected_verdict for i in items)


def test_experiment_detail_and_404(client):
    r = client.get("/experiments/clear_win").json()
    assert r["analysis"]["decision"]["verdict"] == "ship"
    assert client.get("/experiments/nope").status_code == 404


def test_readout(client):
    r = client.post("/experiments/srm_bug/readout")
    assert r.status_code == 200
    assert "**TL;DR**" in r.json()["readout"]
    assert client.get("/experiments/srm_bug").json()["readout"]["readout"] == r.json()["readout"]


def test_upload_analyse_and_delete(client):
    csv_text = client.get("/scenarios/clear_win.csv").text
    cfg = {
        "name": "My checkout test",
        "primary_metric": "converted",
        "covariates": {"converted": "pre_sessions"},
        "secondary_metrics": ["revenue"],
        "segment_columns": ["device"],
        "mde_relative": 0.05,
    }
    r = client.post(
        "/experiments", files={"file": ("data.csv", csv_text, "text/csv")}, data={"config": json.dumps(cfg)}
    )
    assert r.status_code == 201, r.text
    exp_id = r.json()["id"]
    assert exp_id.startswith("my-checkout-test-")
    assert r.json()["verdict"] == "ship"
    assert client.get("/experiments").json()[0]["id"] == exp_id  # uploads are listed first
    assert client.delete(f"/experiments/{exp_id}").status_code == 204
    assert client.get(f"/experiments/{exp_id}").status_code == 404


def test_bad_upload_is_422(client):
    r = client.post(
        "/experiments",
        files={"file": ("x.csv", "variant,clicks\ncontrol,1\n", "text/csv")},
        data={"config": json.dumps({"name": "x"})},
    )
    assert r.status_code == 422
    assert "Missing column" in r.json()["detail"]


def test_scenarios_cannot_be_deleted(client):
    assert client.delete("/experiments/clear_win").status_code == 400


def test_plan_and_peeking(client):
    r = client.post("/plan", json={"metric_type": "binary", "baseline": 0.2, "mde_relative": 0.05, "daily_users": 8000})
    assert r.json()["n_per_group"] == 25583
    assert (
        client.post(
            "/plan", json={"metric_type": "continuous", "baseline": 50, "mde_relative": 0.05, "daily_users": 8000}
        ).status_code
        == 422
    )
    p = client.get("/peeking?looks=20").json()
    assert p["rows"][-1]["naive_false_positive_rate"] > 0.2
    assert client.get("/peeking?looks=100").status_code == 422

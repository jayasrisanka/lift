"""Every simulated scenario must reach the verdict it was designed to produce."""

import numpy as np
import pytest

from app.analysis import DataError, ExperimentConfig, analyse, read_csv
from app.simulate import SCENARIOS, config_for, generate, to_csv


@pytest.fixture(scope="module")
def results():
    out = {}
    for key, s in SCENARIOS.items():
        out[key] = analyse(generate(s), ExperimentConfig.from_dict(config_for(s)))
    return out


@pytest.mark.parametrize("key", list(SCENARIOS))
def test_scenario_reaches_expected_verdict(results, key):
    assert results[key]["decision"]["verdict"] == SCENARIOS[key].expected_verdict


def test_srm_bug_is_caught_before_anything_else(results):
    r = results["srm_bug"]
    assert r["srm"]["mismatch"]
    assert "sample ratio" in r["decision"]["headline"].lower() or "split" in r["decision"]["headline"].lower()


def test_guardrail_regression_is_flagged(results):
    breached = [g for g in results["guardrail_regression"]["guardrails"] if g["status"] == "breach"]
    assert breached


def test_segment_split_shows_opposite_effects_by_device(results):
    device = results["segment_split"]["segments"]["device"]
    assert device["heterogeneity"]["heterogeneous"]
    by_value = {row["value"]: row["rel_lift"] for row in device["rows"]}
    assert by_value["mobile"] > 0 > by_value["desktop"]


def test_cuped_is_applied_and_helps(results):
    p = results["clear_win"]["primary"]
    assert p["cuped"]
    assert p["variance_reduction"] > 0.05


def test_output_is_plain_json(results):
    import json

    for r in results.values():
        json.dumps(r, allow_nan=False)


def test_csv_round_trip_gives_the_same_answer():
    s = SCENARIOS["clear_win"]
    cols = generate(s)
    again = read_csv(to_csv(cols))
    cfg = ExperimentConfig.from_dict(config_for(s))
    a, b = analyse(cols, cfg), analyse(again, cfg)
    assert a["primary"]["rel_lift"] == pytest.approx(b["primary"]["rel_lift"], rel=1e-6)
    assert a["decision"]["verdict"] == b["decision"]["verdict"]


def test_missing_column_is_a_clear_error():
    cols = {"variant": np.array(["control", "treatment"], dtype=object), "x": np.array([0.0, 1.0])}
    with pytest.raises(DataError, match="Missing column"):
        analyse(cols, ExperimentConfig(name="t", primary_metric="converted"))


def test_wrong_variant_labels_are_a_clear_error():
    cols = {"variant": np.array(["a", "b"], dtype=object), "converted": np.array([0.0, 1.0])}
    with pytest.raises(DataError, match="Variant column"):
        analyse(cols, ExperimentConfig(name="t", date_column=None))

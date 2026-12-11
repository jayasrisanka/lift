"""Check the statistics against textbook values and against simulation, so the numbers can be trusted."""

import math

import numpy as np
import pytest
from scipy import stats as sps

from app import stats as S


def test_sample_size_for_proportions_matches_textbook_formula():
    # 10% baseline, +10% relative (10% -> 11%), alpha 0.05, power 0.8.
    n = S.n_per_group_proportion(0.10, 0.10)
    za, zb = sps.norm.ppf(0.975), sps.norm.ppf(0.8)
    p1, p2 = 0.10, 0.11
    pbar = (p1 + p2) / 2
    expected = (za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / (
        p2 - p1
    ) ** 2
    assert n == math.ceil(expected) == 14751


def test_sample_size_for_means():
    # Detect a shift of 2 when the standard deviation is 60.
    assert S.n_per_group_mean(60, 2) == 14128


def test_plan_days_and_curve():
    out = S.plan("binary", baseline=0.2, mde_relative=0.05, daily_users=8000)
    assert out["n_per_group"] == 25583
    assert out["days"] == math.ceil(2 * 25583 / 8000)
    # Smaller effects need more users.
    sizes = [row["n_per_group"] for row in out["curve"]]
    assert sizes == sorted(sizes, reverse=True)


def test_plan_requires_std_for_continuous_metrics():
    with pytest.raises(ValueError):
        S.plan("continuous", baseline=50, mde_relative=0.05, daily_users=1000)


def test_compare_finds_a_real_lift_and_covers_the_truth():
    rng = np.random.default_rng(3)
    c = rng.binomial(1, 0.20, 40000)
    t = rng.binomial(1, 0.22, 40000)
    r = S.compare("converted", c, t, rng=rng)
    assert r.kind == "binary"
    assert r.p_value < 0.001
    assert r.rel_ci[0] < 0.10 < r.rel_ci[1]
    assert r.prob_treatment_better > 0.99


def test_compare_matches_scipy_welch_test():
    rng = np.random.default_rng(4)
    c = rng.normal(50, 10, 3000)
    t = rng.normal(51, 12, 2500)
    r = S.compare("revenue", c, t)
    ref = sps.ttest_ind(t, c, equal_var=False)
    assert r.p_value == pytest.approx(ref.pvalue, rel=1e-6)


def test_confidence_interval_coverage_is_close_to_95_percent():
    rng = np.random.default_rng(5)
    hits = 0
    runs = 400
    for _ in range(runs):
        c = rng.binomial(1, 0.3, 4000)
        t = rng.binomial(1, 0.3, 4000)
        r = S.compare("x", c, t, rng=rng)
        hits += r.abs_ci[0] <= 0 <= r.abs_ci[1]
    assert 0.92 <= hits / runs <= 0.98


def test_cuped_reduces_variance_without_biasing_the_estimate():
    rng = np.random.default_rng(6)
    n = 20000
    pre = rng.normal(10, 3, 2 * n)
    y = 0.8 * pre + rng.normal(0, 2, 2 * n)
    y[n:] += 0.3  # true difference
    plain = S.compare("y", y[:n], y[n:])
    adjusted = S.compare("y", y[:n], y[n:], covariate_c=pre[:n], covariate_t=pre[n:])
    assert adjusted.variance_reduction > 0.5
    assert adjusted.se < plain.se
    assert adjusted.abs_ci[0] < 0.3 < adjusted.abs_ci[1]


def test_srm_check():
    assert not S.srm_check(50_000, 50_100)["mismatch"]
    assert S.srm_check(50_000, 48_500)["mismatch"]


def test_holm_is_step_down_and_monotone():
    out = S.holm({"a": 0.001, "b": 0.02, "c": 0.04})
    assert out["a"]["significant"]
    assert out["a"]["p_adjusted"] == pytest.approx(0.003)
    assert out["b"]["p_adjusted"] == pytest.approx(0.04)
    assert out["b"]["significant"]
    assert out["c"]["p_adjusted"] == pytest.approx(0.04)
    assert out["c"]["significant"]
    out = S.holm({"a": 0.03, "b": 0.04})
    assert not out["a"]["significant"] and not out["b"]["significant"]


def test_cochran_q_detects_opposite_effects_only():
    assert S.cochran_q([0.08, -0.10], [0.02, 0.02])["heterogeneous"]
    assert not S.cochran_q([0.02, 0.03, 0.025], [0.02, 0.02, 0.02])["heterogeneous"]


def test_peeking_inflates_false_positives_and_obrien_fleming_fixes_it():
    out = S.peeking_simulation(max_looks=20, sims=20000)
    rows = {r["looks"]: r for r in out["rows"]}
    assert 0.04 <= rows[1]["naive_false_positive_rate"] <= 0.06
    assert rows[20]["naive_false_positive_rate"] > 0.2
    assert 0.04 <= rows[20]["obf_false_positive_rate"] <= 0.06
    # The example is an A/A test that crossed the naive line but ended well inside it.
    assert min(p["p_value"] for p in out["example"]) < 0.05
    assert out["example"][-1]["p_value"] > 0.3

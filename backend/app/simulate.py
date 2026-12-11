"""Realistic e-commerce experiments with known ground truth.

Each scenario is a checkout or product change tested on a simulated online store. Users differ by
device, country and whether they are new or returning, and spend in the 30 days *before* the test
(`pre_revenue`) predicts how they behave during it, which is what CUPED exploits.

The scenarios are chosen to show the situations an experimentation analyst has to handle:
  clear_win            a real improvement: ship
  flat                 a big, well-powered test with no real effect: keep the control
  srm_bug              a redirect bug drops treatment users: results can't be trusted
  guardrail_regression conversion goes up but the page gets slower and refunds rise: don't ship
  segment_split        great on mobile, bad on desktop: the average hides two stories
  too_early            a real but small effect checked after 3 days: keep running
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

import numpy as np

COUNTRIES = ["US", "UK", "IN", "DE", "BR"]


@dataclass(frozen=True)
class Scenario:
    key: str
    name: str
    hypothesis: str
    description: str
    expected_verdict: str
    users: int
    days: int
    conv_lift: float = 0.0  # relative lift in conversion for treatment
    mobile_lift: float | None = None  # overrides conv_lift on mobile
    desktop_lift: float | None = None  # overrides conv_lift on desktop
    aov_lift: float = 0.0  # relative lift in order value
    latency_lift: float = 0.0
    refund_lift: float = 0.0
    treatment_drop: float = 0.0  # share of treatment users lost by a bug (causes SRM)
    seed: int = 1


SCENARIOS: dict[str, Scenario] = {
    s.key: s
    for s in [
        Scenario(
            "clear_win",
            "One-page checkout",
            "Collapsing checkout into one page will raise conversion.",
            "A genuine improvement of about 6% in conversion.",
            "ship",
            users=90000,
            days=14,
            conv_lift=0.06,
            seed=11,
        ),
        Scenario(
            "flat",
            "New product-card colours",
            "A refreshed colour palette on product cards will raise conversion.",
            "A large, well-powered test where the change does nothing.",
            "no_effect",
            users=120000,
            days=14,
            seed=12,
        ),
        Scenario(
            "srm_bug",
            "Recommendations carousel",
            "Showing a recommendations carousel on the cart page will raise conversion.",
            "A redirect bug silently drops about 3% of treatment users, mostly low-intent mobile visitors.",
            "investigate",
            users=90000,
            days=14,
            conv_lift=0.02,
            treatment_drop=0.03,
            seed=13,
        ),
        Scenario(
            "guardrail_regression",
            "Autoplay product videos",
            "Autoplaying product videos will raise conversion.",
            "Conversion rises, but pages load 12% slower and refunds increase.",
            "dont_ship",
            users=90000,
            days=14,
            conv_lift=0.05,
            latency_lift=0.12,
            refund_lift=0.35,
            seed=14,
        ),
        Scenario(
            "segment_split",
            "Sticky add-to-cart bar",
            "A sticky add-to-cart bar will raise conversion.",
            "Helps on small mobile screens, gets in the way on desktop. The average hides two opposite effects.",
            "investigate",
            users=120000,
            days=14,
            mobile_lift=0.10,
            desktop_lift=-0.08,
            seed=15,
        ),
        Scenario(
            "too_early",
            "Free-shipping banner",
            "A free-shipping threshold banner will raise conversion.",
            "A real 4% improvement, checked after only 3 days.",
            "keep_running",
            users=15000,
            days=3,
            conv_lift=0.04,
            seed=16,
        ),
    ]
}


def generate(s: Scenario) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(s.seed)
    n = s.users
    device = rng.choice(["mobile", "desktop"], n, p=[0.6, 0.4])
    country = rng.choice(COUNTRIES, n, p=[0.45, 0.15, 0.2, 0.1, 0.1])
    returning = rng.random(n) < 0.62
    user_type = np.where(returning, "returning", "new")
    day = rng.integers(1, s.days + 1, n)
    variant = np.where(rng.random(n) < 0.5, "treatment", "control")

    # A latent "intent" drives behaviour both before and during the test. Pre-period sessions and
    # spend are noisy readings of it, which is exactly what CUPED uses to remove noise.
    intent = rng.gamma(1.2, 2.0, n) * np.where(returning, 1.4, 0.7) * np.where(device == "desktop", 1.15, 1.0)
    pre_sessions = np.where(returning, rng.poisson(1 + 8 * intent), rng.poisson(0.5, n))
    pre_revenue = np.round(np.where(returning, rng.poisson(0.6 * intent) * rng.lognormal(np.log(55), 0.3, n), 0.0), 2)

    p_conv = np.clip(0.03 + 0.06 * intent, 0.01, 0.75)
    lift = np.full(n, s.conv_lift)
    if s.mobile_lift is not None:
        lift[device == "mobile"] = s.mobile_lift
    if s.desktop_lift is not None:
        lift[device == "desktop"] = s.desktop_lift
    treat = variant == "treatment"
    p_conv = np.where(treat, np.clip(p_conv * (1 + lift), 0, 0.95), p_conv)
    converted = (rng.random(n) < p_conv).astype(int)

    aov = rng.lognormal(np.log(62), 0.45, n) * (1 + 0.3 * np.log1p(intent))
    aov = np.where(treat, aov * (1 + s.aov_lift), aov)
    revenue = np.round(converted * aov, 2)

    p_refund = np.where(treat, 0.06 * (1 + s.refund_lift), 0.06)
    refunded = (converted * (rng.random(n) < p_refund)).astype(int)
    latency = rng.lognormal(np.log(np.where(device == "mobile", 1450, 950)), 0.35, n)
    latency = np.round(np.where(treat, latency * (1 + s.latency_lift), latency))
    pages = rng.poisson(2.5 + 1.8 * intent) + 1

    keep = np.ones(n, bool)
    if s.treatment_drop:
        # The bug hits mobile, low-intent treatment users: the survivors look better than they are.
        at_risk = treat & (device == "mobile") & (intent < np.median(intent))
        keep &= ~(at_risk & (rng.random(n) < s.treatment_drop / max(at_risk.mean() / treat.mean(), 1e-9)))

    cols = {
        "user_id": np.array([f"u{i:06d}" for i in range(n)]),
        "day": day,
        "variant": variant,
        "device": device,
        "country": country,
        "user_type": user_type,
        "pre_sessions": pre_sessions,
        "pre_revenue": pre_revenue,
        "converted": converted,
        "revenue": revenue,
        "pages_viewed": pages,
        "refunded": refunded,
        "page_load_ms": latency,
    }
    return {k: v[keep] for k, v in cols.items()}


def config_for(s: Scenario) -> dict:
    return {
        "name": s.name,
        "hypothesis": s.hypothesis,
        "primary_metric": "converted",
        "secondary_metrics": ["revenue", "pages_viewed"],
        "guardrails": [
            {"metric": "page_load_ms", "direction": "lower_is_better", "tolerance": 0.03},
            {"metric": "refunded", "direction": "lower_is_better", "tolerance": 0.10},
        ],
        "covariates": {"converted": "pre_sessions", "revenue": "pre_revenue"},
        "segment_columns": ["device", "user_type", "country"],
        "date_column": "day",
        "alpha": 0.05,
        "mde_relative": 0.05,
    }


def to_csv(cols: dict[str, np.ndarray]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    names = list(cols)
    w.writerow(names)
    for row in zip(*(cols[k] for k in names), strict=True):
        w.writerow(row)
    return buf.getvalue()

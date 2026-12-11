"""Statistics for planning and analysing A/B tests.

Every method here is a standard, citable technique:
  sample size     two-sample z-test (proportions) / t-test approximation (means)
  inference       Welch's t-test with delta-method CIs for relative lift
  CUPED           regression adjustment on a pre-experiment covariate (Deng et al., 2013)
  Bayesian        Beta-Binomial posterior for conversion; normal approximation for means
  SRM             chi-square goodness-of-fit on assignment counts
  multiplicity    Holm-Bonferroni across secondary metrics
  heterogeneity   Cochran's Q across segments
  peeking         Monte Carlo of repeated looks, with O'Brien-Fleming boundaries as the fix
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
from scipy import stats

# Planning --------------------------------------------------------------------------------


def _z(alpha: float, power: float) -> tuple[float, float]:
    return stats.norm.ppf(1 - alpha / 2), stats.norm.ppf(power)


def n_per_group_proportion(baseline: float, mde_relative: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Users per group to detect a relative change in a conversion rate (two-sided)."""
    p1 = baseline
    p2 = baseline * (1 + mde_relative)
    if not 0 < p1 < 1 or not 0 < p2 < 1:
        raise ValueError("baseline and baseline * (1 + mde) must both be between 0 and 1")
    za, zb = _z(alpha, power)
    pbar = (p1 + p2) / 2
    num = za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))
    return math.ceil(num**2 / (p2 - p1) ** 2)


def n_per_group_mean(std: float, mde_absolute: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Users per group to detect an absolute change in a mean."""
    if std <= 0 or mde_absolute == 0:
        raise ValueError("std must be positive and the effect non-zero")
    za, zb = _z(alpha, power)
    return math.ceil(2 * (za + zb) ** 2 * std**2 / mde_absolute**2)


def plan(
    metric_type: str,
    baseline: float,
    mde_relative: float,
    daily_users: float,
    alpha: float = 0.05,
    power: float = 0.8,
    std: float | None = None,
    n_variants: int = 2,
) -> dict:
    def n_for(mde: float) -> int:
        if metric_type == "binary":
            return n_per_group_proportion(baseline, mde, alpha, power)
        if std is None:
            raise ValueError("std is required for continuous metrics")
        return n_per_group_mean(std, baseline * mde, alpha, power)

    n = n_for(mde_relative)
    total = n * n_variants
    days = math.ceil(total / daily_users) if daily_users > 0 else None
    curve = []
    for mde in np.round(np.linspace(max(mde_relative / 3, 0.005), mde_relative * 3, 30), 4):
        try:
            k = n_for(float(mde))
        except ValueError:
            continue
        curve.append(
            {
                "mde_relative": float(mde),
                "n_per_group": k,
                "days": math.ceil(k * n_variants / daily_users) if daily_users > 0 else None,
            }
        )
    return {
        "n_per_group": n,
        "total_users": total,
        "days": days,
        "curve": curve,
        "inputs": {
            "metric_type": metric_type,
            "baseline": baseline,
            "mde_relative": mde_relative,
            "alpha": alpha,
            "power": power,
            "std": std,
            "daily_users": daily_users,
            "n_variants": n_variants,
        },
    }


def detectable_mde(
    metric_type: str, n_per_group: int, baseline: float, std: float | None, alpha: float = 0.05, power: float = 0.8
) -> float:
    """Smallest relative effect the current sample can detect with the given power."""
    za, zb = _z(alpha, power)
    if n_per_group <= 1 or baseline == 0:
        return float("inf")
    if metric_type == "binary":
        sd = math.sqrt(baseline * (1 - baseline))
    else:
        sd = std or 0.0
    return (za + zb) * sd * math.sqrt(2 / n_per_group) / abs(baseline)


# Inference -------------------------------------------------------------------------------


@dataclass
class Comparison:
    metric: str
    kind: str  # binary | continuous
    n_control: int
    n_treatment: int
    mean_control: float
    mean_treatment: float
    abs_diff: float
    abs_ci: tuple[float, float]
    rel_lift: float
    rel_ci: tuple[float, float]
    p_value: float
    se: float
    prob_treatment_better: float
    cuped: bool = False
    variance_reduction: float | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["abs_ci"] = list(self.abs_ci)
        d["rel_ci"] = list(self.rel_ci)
        return d


def _welch(c: np.ndarray, t: np.ndarray) -> tuple[float, float, float]:
    """Difference in means, its standard error and Welch degrees of freedom."""
    vc, vt = c.var(ddof=1) / len(c), t.var(ddof=1) / len(t)
    se = math.sqrt(vc + vt)
    df = (vc + vt) ** 2 / (vc**2 / (len(c) - 1) + vt**2 / (len(t) - 1)) if se > 0 else len(c) + len(t) - 2
    return float(t.mean() - c.mean()), se, df


def compare(
    metric: str,
    control: np.ndarray,
    treatment: np.ndarray,
    alpha: float = 0.05,
    covariate_c: np.ndarray | None = None,
    covariate_t: np.ndarray | None = None,
    rng: np.random.Generator | None = None,
) -> Comparison:
    control = np.asarray(control, dtype=float)
    treatment = np.asarray(treatment, dtype=float)
    kind = "binary" if set(np.unique(np.concatenate([control, treatment]))) <= {0.0, 1.0} else "continuous"
    mc, mt = float(control.mean()), float(treatment.mean())

    yc, yt, reduction = control, treatment, None
    if covariate_c is not None and covariate_t is not None:
        # CUPED: subtract the part of the metric that the pre-period covariate already explains.
        x = np.concatenate([covariate_c, covariate_t]).astype(float)
        y = np.concatenate([control, treatment])
        var_x = x.var(ddof=1)
        if var_x > 0:
            theta = np.cov(y, x, ddof=1)[0, 1] / var_x
            xbar = x.mean()
            yc = control - theta * (np.asarray(covariate_c, float) - xbar)
            yt = treatment - theta * (np.asarray(covariate_t, float) - xbar)
            pooled_before = np.concatenate([control - mc, treatment - mt]).var(ddof=1)
            pooled_after = np.concatenate([yc - yc.mean(), yt - yt.mean()]).var(ddof=1)
            reduction = float(1 - pooled_after / pooled_before) if pooled_before > 0 else 0.0

    diff, se, df = _welch(yc, yt)
    tcrit = float(stats.t.ppf(1 - alpha / 2, df))
    p = float(2 * stats.t.sf(abs(diff / se), df)) if se > 0 else 1.0
    abs_ci = (diff - tcrit * se, diff + tcrit * se)

    # Relative lift with a delta-method interval (treatment mean / control mean - 1).
    base = yc.mean() if reduction is not None else mc
    base = float(base)
    rel = diff / base if base else float("nan")
    var_c = yc.var(ddof=1) / len(yc)
    var_t = yt.var(ddof=1) / len(yt)
    mt_adj = base + diff
    rel_se = math.sqrt(var_t / base**2 + mt_adj**2 * var_c / base**4) if base else float("nan")
    rel_ci = (rel - tcrit * rel_se, rel + tcrit * rel_se)

    if kind == "binary" and reduction is None:
        rng = rng or np.random.default_rng(0)
        sc, st = control.sum(), treatment.sum()
        draws_c = rng.beta(1 + sc, 1 + len(control) - sc, 40000)
        draws_t = rng.beta(1 + st, 1 + len(treatment) - st, 40000)
        prob = float((draws_t > draws_c).mean())
    else:
        prob = float(stats.norm.cdf(diff / se)) if se > 0 else 0.5

    abs_ci = (float(abs_ci[0]), float(abs_ci[1]))
    rel_ci = (float(rel_ci[0]), float(rel_ci[1]))
    return Comparison(
        metric,
        kind,
        len(control),
        len(treatment),
        mc,
        mt,
        diff,
        abs_ci,
        float(rel),
        rel_ci,
        p,
        se,
        prob,
        cuped=reduction is not None,
        variance_reduction=reduction,
    )


def srm_check(n_control: int, n_treatment: int, expected_share: float = 0.5, threshold: float = 0.001) -> dict:
    """Sample ratio mismatch: is the split far from what the randomiser was configured to do?"""
    total = n_control + n_treatment
    expected = np.array([total * (1 - expected_share), total * expected_share])
    chi2, p = stats.chisquare([n_control, n_treatment], expected)
    return {
        "n_control": n_control,
        "n_treatment": n_treatment,
        "expected_share": expected_share,
        "observed_share": round(n_treatment / total, 4) if total else None,
        "chi2": round(float(chi2), 3),
        "p_value": float(p),
        "mismatch": bool(p < threshold),
    }


def holm(p_values: dict[str, float], alpha: float = 0.05) -> dict[str, dict]:
    """Holm-Bonferroni: controls the chance of any false positive across a family of metrics."""
    items = sorted(p_values.items(), key=lambda kv: kv[1])
    m = len(items)
    out, still_rejecting, running_max = {}, True, 0.0
    for i, (name, p) in enumerate(items):
        adjusted = min(1.0, max(running_max, (m - i) * p))
        running_max = adjusted
        reject = still_rejecting and p <= alpha / (m - i)
        still_rejecting = still_rejecting and reject
        out[name] = {"p_value": p, "p_adjusted": adjusted, "significant": reject}
    return out


def cochran_q(effects: list[float], ses: list[float], alpha: float = 0.05) -> dict:
    """Do the segment-level effects differ more than chance would explain?"""
    e, s = np.asarray(effects, float), np.asarray(ses, float)
    ok = s > 0
    e, s = e[ok], s[ok]
    if len(e) < 2:
        return {"q": 0.0, "df": 0, "p_value": 1.0, "heterogeneous": False}
    w = 1 / s**2
    pooled = (w * e).sum() / w.sum()
    q = float((w * (e - pooled) ** 2).sum())
    df = len(e) - 1
    p = float(stats.chi2.sf(q, df))
    return {"q": round(q, 3), "df": df, "p_value": p, "heterogeneous": bool(p < alpha)}


# Peeking ---------------------------------------------------------------------------------


def peeking_simulation(max_looks: int = 20, sims: int = 20000, alpha: float = 0.05, seed: int = 7) -> dict:
    """A/A tests (no real effect) checked repeatedly. How often does someone 'find' a winner?

    The z-statistic after k equally sized batches is the scaled sum of k independent standard normals,
    so whole experiments can be simulated without generating individual users.
    """
    rng = np.random.default_rng(seed)
    increments = rng.standard_normal((sims, max_looks))
    looks = np.arange(1, max_looks + 1)
    z = np.cumsum(increments, axis=1) / np.sqrt(looks)
    zcrit = stats.norm.ppf(1 - alpha / 2)

    def obf_constant(k: int) -> float:
        # O'Brien-Fleming: boundary c * sqrt(k / j) at look j; find c giving an overall error of alpha.
        lo, hi = zcrit, 6.0
        bounds = np.sqrt(k / np.arange(1, k + 1))
        zk = z[:, :k]
        for _ in range(40):
            mid = (lo + hi) / 2
            fpr = (np.abs(zk) > mid * bounds).any(axis=1).mean()
            lo, hi = (mid, hi) if fpr > alpha else (lo, mid)
        return float((lo + hi) / 2)

    rows = []
    for k in (1, 2, 3, 5, 10, 15, 20):
        if k > max_looks:
            continue
        naive = float((np.abs(z[:, :k]) > zcrit).any(axis=1).mean())
        c = obf_constant(k)
        corrected = float((np.abs(z[:, :k]) > c * np.sqrt(k / np.arange(1, k + 1))).any(axis=1).mean())
        rows.append(
            {
                "looks": k,
                "naive_false_positive_rate": round(naive, 4),
                "obf_false_positive_rate": round(corrected, 4),
                "obf_final_boundary": round(float(c), 3),
            }
        )

    # One A/A experiment that would have been wrongly declared a winner by a daily peeker.
    crossed = np.flatnonzero((np.abs(z) > zcrit).any(axis=1) & (np.abs(z[:, -1]) < 1.0))
    example_idx = int(crossed[0]) if crossed.size else 0
    path = z[example_idx]
    c = obf_constant(max_looks)
    example = [
        {
            "look": int(j),
            "z": round(float(path[j - 1]), 3),
            "p_value": round(float(2 * stats.norm.sf(abs(path[j - 1]))), 4),
            "obf_boundary": round(float(c * math.sqrt(max_looks / j)), 3),
        }
        for j in looks
    ]
    return {"alpha": alpha, "sims": sims, "rows": rows, "example": example, "z_critical": round(float(zcrit), 3)}

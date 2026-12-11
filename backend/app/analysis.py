"""Experiment-level analysis: from per-user data and a config to a decision.

The decision follows the order a careful analyst would check things in:
  1. Is the experiment healthy? (sample ratio mismatch makes every number untrustworthy)
  2. Did anything we promised not to break get worse? (guardrail metrics)
  3. Did the primary metric move, by more than chance?
  4. If not, was there enough data to detect the effect we cared about?
Segment differences and secondary metrics are reported as context, with corrections for
testing many things at once.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

import numpy as np

from . import stats as S


@dataclass
class Guardrail:
    metric: str
    direction: str = "lower_is_better"  # or higher_is_better
    tolerance: float = 0.01  # relative change we are willing to accept


@dataclass
class ExperimentConfig:
    name: str
    hypothesis: str = ""
    variant_column: str = "variant"
    control: str = "control"
    treatment: str = "treatment"
    expected_share: float = 0.5
    primary_metric: str = "converted"
    secondary_metrics: list[str] = field(default_factory=list)
    guardrails: list[Guardrail] = field(default_factory=list)
    covariates: dict[str, str] = field(default_factory=dict)  # metric -> pre-experiment column (CUPED)
    segment_columns: list[str] = field(default_factory=list)
    date_column: str | None = "day"
    alpha: float = 0.05
    mde_relative: float = 0.03

    @classmethod
    def from_dict(cls, d: dict) -> ExperimentConfig:
        d = dict(d)
        d["guardrails"] = [g if isinstance(g, Guardrail) else Guardrail(**g) for g in d.get("guardrails", [])]
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})

    def to_dict(self) -> dict:
        return {
            **{k: getattr(self, k) for k in self.__dataclass_fields__ if k != "guardrails"},
            "guardrails": [g.__dict__ for g in self.guardrails],
        }


class DataError(ValueError):
    pass


Columns = dict[str, np.ndarray]


def read_csv(text: str) -> Columns:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise DataError("The CSV has no header row.")
    raw: dict[str, list[str]] = {name.strip(): [] for name in reader.fieldnames}
    for row in reader:
        for name in raw:
            raw[name].append((row.get(name) or "").strip())
    cols: Columns = {}
    for name, values in raw.items():
        try:
            cols[name] = np.array([float(v) if v != "" else np.nan for v in values])
        except ValueError:
            cols[name] = np.array(values, dtype=object)
    return cols


def _require(cols: Columns, cfg: ExperimentConfig) -> None:
    needed = [
        cfg.variant_column,
        cfg.primary_metric,
        *cfg.secondary_metrics,
        *[g.metric for g in cfg.guardrails],
        *cfg.covariates.values(),
        *cfg.segment_columns,
    ]
    missing = [c for c in needed if c not in cols]
    if missing:
        raise DataError(f"Missing column(s): {', '.join(missing)}. Found: {', '.join(cols)}")
    variants = set(cols[cfg.variant_column].astype(str))
    if not {cfg.control, cfg.treatment} <= variants:
        raise DataError(f"Variant column must contain '{cfg.control}' and '{cfg.treatment}', found {sorted(variants)}")


def _split(cols: Columns, cfg: ExperimentConfig, mask: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    v = cols[cfg.variant_column].astype(str)
    m = np.ones(len(v), bool) if mask is None else mask
    return m & (v == cfg.control), m & (v == cfg.treatment)


def _compare(cols: Columns, cfg: ExperimentConfig, metric: str, mask=None, cuped: bool = True) -> S.Comparison:
    ic, it = _split(cols, cfg, mask)
    y = cols[metric].astype(float)
    ok = ~np.isnan(y)
    cov = cfg.covariates.get(metric) if cuped else None
    if cov:
        x = cols[cov].astype(float)
        ok &= ~np.isnan(x)
        return S.compare(metric, y[ic & ok], y[it & ok], cfg.alpha, x[ic & ok], x[it & ok])
    return S.compare(metric, y[ic & ok], y[it & ok], cfg.alpha)


def analyse(cols: Columns, cfg: ExperimentConfig) -> dict:
    _require(cols, cfg)
    ic, it = _split(cols, cfg)
    srm = S.srm_check(int(ic.sum()), int(it.sum()), cfg.expected_share)

    primary_raw = _compare(cols, cfg, cfg.primary_metric, cuped=False)
    primary = _compare(cols, cfg, cfg.primary_metric) if cfg.primary_metric in cfg.covariates else primary_raw

    secondary = [_compare(cols, cfg, m) for m in cfg.secondary_metrics]
    holm = S.holm({c.metric: c.p_value for c in secondary}, cfg.alpha) if secondary else {}

    guardrails = []
    for g in cfg.guardrails:
        c = _compare(cols, cfg, g.metric)
        if g.direction == "lower_is_better":  # e.g. refunds, latency: an increase is harm
            significant_harm, harmful_point = c.rel_ci[0] > 0, c.rel_lift > g.tolerance
        else:  # e.g. retention: a decrease is harm
            significant_harm, harmful_point = c.rel_ci[1] < 0, c.rel_lift < -g.tolerance
        status = "breach" if significant_harm else ("watch" if harmful_point and c.p_value < 0.2 else "ok")
        guardrails.append({**c.to_dict(), "direction": g.direction, "tolerance": g.tolerance, "status": status})

    segments = {}
    for col in cfg.segment_columns:
        rows, effects, ses = [], [], []
        for value in sorted(set(cols[col].astype(str))):
            mask = cols[col].astype(str) == value
            sc, st = _split(cols, cfg, mask)
            if sc.sum() < 50 or st.sum() < 50:
                continue
            c = _compare(cols, cfg, cfg.primary_metric, mask=mask, cuped=False)
            rows.append(
                {
                    "value": value,
                    "n": int(sc.sum() + st.sum()),
                    "control_mean": c.mean_control,
                    "treatment_mean": c.mean_treatment,
                    "rel_lift": c.rel_lift,
                    "rel_ci": list(c.rel_ci),
                    "p_value": c.p_value,
                }
            )
            effects.append(c.abs_diff)
            ses.append(c.se)
        # Bonferroni across segment columns: slicing by many dimensions finds "differences" by chance.
        het_alpha = cfg.alpha / max(len(cfg.segment_columns), 1)
        segments[col] = {"rows": rows, "heterogeneity": {**S.cochran_q(effects, ses, het_alpha), "alpha": het_alpha}}

    timeline = []
    if cfg.date_column and cfg.date_column in cols:
        days = cols[cfg.date_column]
        for i, d in enumerate(sorted(set(days.tolist())), start=1):
            ic_d, it_d = _split(cols, cfg, days <= d)
            if ic_d.sum() < 30 or it_d.sum() < 30:
                continue
            c = _compare(cols, cfg, cfg.primary_metric, mask=days <= d, cuped=False)
            timeline.append(
                {
                    "day": i,
                    "label": str(d),
                    "n": c.n_control + c.n_treatment,
                    "rel_lift": c.rel_lift,
                    "rel_ci": list(c.rel_ci),
                    "p_value": c.p_value,
                }
            )

    n_group = min(primary.n_control, primary.n_treatment)
    std = float(np.nanstd(cols[cfg.primary_metric].astype(float)[ic], ddof=1))
    mde_now = S.detectable_mde(primary.kind, n_group, primary.mean_control, std, cfg.alpha)
    if primary.variance_reduction:
        mde_now *= float(np.sqrt(1 - primary.variance_reduction))
    try:
        if primary.kind == "binary":
            required = S.n_per_group_proportion(primary.mean_control, cfg.mde_relative, cfg.alpha)
        else:
            required = S.n_per_group_mean(std, primary.mean_control * cfg.mde_relative, cfg.alpha)
        required = int(np.ceil(required * (1 - (primary.variance_reduction or 0.0))))  # CUPED needs fewer users
    except ValueError:
        required = None
    power = {
        "detectable_mde": mde_now,
        "target_mde": cfg.mde_relative,
        "enough_data": bool(mde_now <= cfg.mde_relative),
        "users_per_group": n_group,
        "required_per_group": required,
    }

    result = {
        "config": cfg.to_dict(),
        "srm": srm,
        "primary": primary.to_dict(),
        "primary_unadjusted": primary_raw.to_dict(),
        "secondary": [{**c.to_dict(), **holm[c.metric]} for c in secondary],
        "guardrails": guardrails,
        "segments": segments,
        "timeline": timeline,
        "power": power,
    }
    result["decision"] = decide(result, cfg)
    return _plain(result)


def _plain(obj):
    """Convert NumPy scalars/arrays to plain Python and NaN/inf to None, so results are valid JSON."""
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plain(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [_plain(v) for v in obj.tolist()]
    if isinstance(obj, np.generic):
        obj = obj.item()
    if isinstance(obj, float) and not np.isfinite(obj):
        return None
    return obj


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def decide(r: dict, cfg: ExperimentConfig) -> dict:
    p = r["primary"]
    reasons, warnings = [], []
    metric = cfg.primary_metric.replace("_", " ")
    lift_text = f"{metric} {_pct(p['rel_lift'])} (95% CI {_pct(p['rel_ci'][0])} to {_pct(p['rel_ci'][1])})"

    for col, seg in r["segments"].items():
        if seg["heterogeneity"]["heterogeneous"]:
            neg = [row["value"] for row in seg["rows"] if row["rel_ci"][1] < 0]
            pos = [row["value"] for row in seg["rows"] if row["rel_ci"][0] > 0]
            detail = f" It helps {', '.join(pos)}" if pos else ""
            detail += f" and hurts {', '.join(neg)}." if neg else ("." if pos else "")
            warnings.append(
                f"The effect differs by {col} (Cochran's Q p = {seg['heterogeneity']['p_value']:.3f}).{detail}"
            )
    for s in r["secondary"]:
        if s["p_value"] < cfg.alpha and not s["significant"]:
            warnings.append(
                f"{s['metric'].replace('_', ' ')} looked significant (p = {s['p_value']:.3f}) "
                "but not after correcting for multiple metrics (Holm)."
            )

    if r["srm"]["mismatch"]:
        verdict = "investigate"
        headline = "Don't trust these results yet: the traffic split is broken."
        reasons.append(
            f"Sample ratio mismatch: {r['srm']['observed_share']:.1%} of users are in treatment versus "
            f"{cfg.expected_share:.0%} expected (p = {r['srm']['p_value']:.1e}). Usually a bug in "
            "assignment, redirects or logging; fix it and rerun."
        )
        return {"verdict": verdict, "headline": headline, "reasons": reasons, "warnings": warnings}

    breaches = [g for g in r["guardrails"] if g["status"] == "breach"]
    if breaches:
        names = ", ".join(f"{g['metric'].replace('_', ' ')} {_pct(g['rel_lift'])}" for g in breaches)
        headline = "Don't ship: a guardrail metric got significantly worse."
        reasons.append(f"Guardrail breached: {names}.")
        if p["p_value"] < cfg.alpha and p["rel_lift"] > 0:
            reasons.append(f"The primary metric did improve ({lift_text}), but not at the cost of a guardrail.")
        return {"verdict": "dont_ship", "headline": headline, "reasons": reasons, "warnings": warnings}
    for g in r["guardrails"]:
        if g["status"] == "watch":
            warnings.append(
                f"Guardrail {g['metric'].replace('_', ' ')} moved the wrong way ({_pct(g['rel_lift'])}) "
                "but not significantly."
            )

    for col, seg in r["segments"].items():
        helps = [row["value"] for row in seg["rows"] if row["rel_ci"][0] > 0]
        hurts = [row["value"] for row in seg["rows"] if row["rel_ci"][1] < 0]
        if seg["heterogeneity"]["heterogeneous"] and helps and hurts:
            headline = f"Mixed result: helps {', '.join(helps)}, hurts {', '.join(hurts)}."
            reasons.append(
                f"Overall {lift_text}, but the effect differs sharply by {col} "
                f"(Cochran's Q p = {seg['heterogeneity']['p_value']:.1e})."
            )
            reasons.append(
                f"Don't ship to everyone. Run a follow-up test targeted at {', '.join(helps)} to confirm "
                "before a segment-only rollout; slicing after the fact can mislead."
            )
            return {"verdict": "investigate", "headline": headline, "reasons": reasons, "warnings": warnings}

    if p["p_value"] < cfg.alpha and p["rel_lift"] > 0:
        headline = f"Ship it: {metric} improved by {_pct(p['rel_lift'])}."
        prob = p["prob_treatment_better"]
        prob_text = "over 99.9%" if prob > 0.999 else f"{prob:.1%}"
        reasons.append(f"{lift_text}, p = {p['p_value']:.4f}. Probability treatment is better: {prob_text}.")
        if p.get("cuped"):
            reasons.append(f"CUPED variance reduction of {p['variance_reduction']:.0%} using pre-experiment data.")
        return {"verdict": "ship", "headline": headline, "reasons": reasons, "warnings": warnings}

    if p["p_value"] < cfg.alpha and p["rel_lift"] < 0:
        headline = f"Don't ship: {metric} got worse."
        reasons.append(f"{lift_text}, p = {p['p_value']:.4f}.")
        return {"verdict": "dont_ship", "headline": headline, "reasons": reasons, "warnings": warnings}

    if not r["power"]["enough_data"]:
        headline = "Keep running: not enough data to detect the effect you care about yet."
        reasons.append(
            f"{lift_text}, p = {p['p_value']:.3f}. With {r['power']['users_per_group']:,} users per group "
            f"the test can only detect changes of about {_pct(r['power']['detectable_mde'])[1:]}; the "
            f"target was {cfg.mde_relative:.0%}."
        )
        reasons.append(
            "Decide on the stopping point in advance; stopping as soon as p < 0.05 inflates false positives."
        )
        return {"verdict": "keep_running", "headline": headline, "reasons": reasons, "warnings": warnings}

    headline = "No meaningful effect: keep the control."
    reasons.append(
        f"{lift_text}, p = {p['p_value']:.3f}. The test had enough data to detect a "
        f"{cfg.mde_relative:.0%} change and didn't find one."
    )
    return {"verdict": "no_effect", "headline": headline, "reasons": reasons, "warnings": warnings}

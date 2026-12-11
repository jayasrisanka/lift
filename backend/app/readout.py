"""AI experiment readout: the summary a product manager actually reads.

Claude gets the structured analysis (never raw user data) and writes a short readout. The decision
itself comes from the statistics, not the model: the readout explains it. Without an API key, a
template produces the same sections so the app works offline.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

SYSTEM = """You are a senior data scientist writing an A/B test readout for product managers and leadership.

Use ONLY the numbers in the analysis JSON. Do not invent results, segments or causes.
The decision has already been made by the statistical analysis; explain it, do not change it.
Write Markdown with exactly these sections:
**TL;DR**: one sentence with the decision and the headline number.
**What we tested**: one sentence from the hypothesis.
**Results**: 3-5 bullets: the primary metric with its confidence interval, then the secondary and
guardrail metrics that matter.
**Is the test trustworthy?** 1-3 bullets on sample ratio, statistical power and any multiple-testing caveats.
**Recommendation and next steps**: 2-3 bullets.
Use plain language; explain any statistical term in a few words. Keep it under 250 words."""


def _name(metric: str) -> str:
    return metric.replace("_", " ")


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def summary(a: dict) -> dict:
    """The compact, structured facts the readout is allowed to use."""
    p = a["primary"]
    return {
        "experiment": a["config"]["name"],
        "hypothesis": a["config"]["hypothesis"],
        "decision": a["decision"],
        "primary_metric": {
            "name": p["metric"],
            "control": round(p["mean_control"], 4),
            "treatment": round(p["mean_treatment"], 4),
            "relative_lift": round(p["rel_lift"], 5),
            "ci_95": [round(x, 5) for x in p["rel_ci"]],
            "p_value": round(p["p_value"], 5),
            "prob_treatment_better": round(p["prob_treatment_better"], 3),
            "cuped_variance_reduction": p["variance_reduction"],
        },
        "secondary_metrics": [
            {
                "name": s["metric"],
                "relative_lift": round(s["rel_lift"], 4),
                "p_value": round(s["p_value"], 4),
                "p_adjusted": round(s["p_adjusted"], 4),
                "significant_after_correction": s["significant"],
            }
            for s in a["secondary"]
        ],
        "guardrails": [
            {
                "name": g["metric"],
                "relative_change": round(g["rel_lift"], 4),
                "status": g["status"],
                "direction": g["direction"],
            }
            for g in a["guardrails"]
        ],
        "sample_ratio": {
            "observed_treatment_share": a["srm"]["observed_share"],
            "p_value": a["srm"]["p_value"],
            "mismatch": a["srm"]["mismatch"],
        },
        "power": a["power"],
        "users": p["n_control"] + p["n_treatment"],
    }


def next_steps(s: dict) -> list[str]:
    d, pw = s["decision"], s["power"]
    verdict = d["verdict"]
    if verdict == "ship":
        return ["Roll out to 100% of users.", "Keep watching the guardrail metrics for two weeks after launch."]
    if verdict == "dont_ship":
        return [
            "Keep the control experience.",
            "Find out why the guardrail or primary metric got worse before iterating.",
        ]
    if verdict == "no_effect":
        return ["Stop the test and keep the control.", "Record the result so the idea isn't retested without changes."]
    if verdict == "keep_running":
        need = pw.get("required_per_group")
        more = f" until each group has about {need:,} users" if need else ""
        return [f"Keep the test running{more}, then analyse once.", "Don't stop early just because p dips below 0.05."]
    if s["sample_ratio"]["mismatch"]:
        return ["Don't use these numbers.", "Find and fix the assignment or logging bug, then rerun the test."]
    return d["reasons"][1:2] or ["Investigate before deciding."]


def _template(s: dict) -> str:
    d, p = s["decision"], s["primary_metric"]
    results = [
        f"- **{_name(p['name'])}**: {p['control']:.2%} → {p['treatment']:.2%} ({_pct(p['relative_lift'])}, "
        f"95% CI {_pct(p['ci_95'][0])} to {_pct(p['ci_95'][1])}, p = {p['p_value']:.4f})"
    ]
    for m in s["secondary_metrics"]:
        sig = "significant" if m["significant_after_correction"] else "not significant after correction"
        results.append(f"- {_name(m['name'])}: {_pct(m['relative_lift'])} ({sig})")
    for g in s["guardrails"]:
        results.append(f"- Guardrail {_name(g['name'])}: {_pct(g['relative_change'])} ({g['status']})")
    sr = s["sample_ratio"]
    trust = [
        f"- Traffic split: {sr['observed_treatment_share']:.1%} in treatment "
        + ("(**mismatch**: results are unreliable)" if sr["mismatch"] else "(as expected)"),
        f"- With {s['power']['users_per_group']:,} users per group the test could detect changes of about "
        f"{s['power']['detectable_mde']:.1%} (target {s['power']['target_mde']:.0%}).",
    ]
    if p["cuped_variance_reduction"]:
        trust.append(f"- CUPED used pre-experiment data to cut noise by {p['cuped_variance_reduction']:.0%}.")
    steps = [f"- {x}" for x in next_steps(s)] + [f"- Note: {w}" for w in d["warnings"][:2]]
    return (
        f"**TL;DR**: {d['headline']}\n\n"
        f"**What we tested**: {s['hypothesis'] or s['experiment']}\n\n"
        f"**Results**:\n" + "\n".join(results) + "\n\n"
        "**Is the test trustworthy?**\n" + "\n".join(trust) + "\n\n"
        "**Recommendation and next steps**:\n" + "\n".join(steps)
    )


class ReadoutWriter:
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = api_key if api_key is not None else os.getenv("ANTHROPIC_API_KEY") or None
        self.model = model or os.getenv("LIFT_MODEL", "claude-sonnet-5-5")
        self._client = None
        if self.api_key:
            import anthropic

            self._client = anthropic.Anthropic(api_key=self.api_key, max_retries=2, timeout=45)

    @property
    def mode(self) -> str:
        return "claude" if self._client else "template"

    def write(self, analysis: dict) -> dict:
        s = summary(analysis)
        if not self._client:
            text, model = _template(s), "offline template (set ANTHROPIC_API_KEY to use Claude)"
        else:
            resp = self._client.messages.create(
                model=self.model,
                max_tokens=900,
                system=SYSTEM,
                messages=[{"role": "user", "content": "Analysis:\n" + json.dumps(s, indent=1, default=float)}],
            )
            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
            model = resp.model
        return {"readout": text, "model": model, "created_at": datetime.now(UTC).isoformat(timespec="seconds")}

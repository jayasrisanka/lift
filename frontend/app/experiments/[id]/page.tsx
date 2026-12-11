"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Forest, LineChart, type ForestRow } from "@/components/Charts";
import { Markdown } from "@/components/Markdown";
import { api, fmtMean, fmtP, metricName, pct, VERDICTS, type Experiment } from "@/lib/api";

export default function ExperimentPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [exp, setExp] = useState<Experiment | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [writing, setWriting] = useState(false);

  useEffect(() => {
    api.experiment(id).then(setExp, (e) => setError(e instanceof Error ? e.message : String(e)));
  }, [id]);

  async function readout() {
    if (!exp) return;
    setWriting(true);
    try {
      const r = await api.readout(exp.id);
      setExp({ ...exp, readout: r });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setWriting(false);
    }
  }

  async function remove() {
    if (!exp || !window.confirm(`Delete “${exp.name}”? This can't be undone.`)) return;
    await api.remove(exp.id);
    router.push("/");
  }

  if (error) return <div className="page"><div className="banner error">{error}</div></div>;
  if (!exp) return <div className="page"><p className="muted">Loading analysis…</p></div>;

  const a = exp.analysis;
  const p = a.primary;
  const raw = a.primary_unadjusted;
  const v = VERDICTS[a.decision.verdict];
  const ciShrink = p.cuped ? 1 - (p.rel_ci[1] - p.rel_ci[0]) / (raw.rel_ci[1] - raw.rel_ci[0]) : 0;
  const tone = (lo: number, hi: number, lowerBetter = false): ForestRow["tone"] =>
    lo > 0 ? (lowerBetter ? "bad" : "good") : hi < 0 ? (lowerBetter ? "good" : "bad") : "neutral";
  const progress = a.power.required_per_group ? Math.min(a.power.users_per_group / a.power.required_per_group, 1) : 1;

  const metricRows: ForestRow[] = [
    {
      label: <strong>{metricName(p.metric)}</strong>,
      sub: `primary${p.cuped ? " · CUPED" : ""}`,
      est: p.rel_lift, lo: p.rel_ci[0], hi: p.rel_ci[1], tone: tone(p.rel_ci[0], p.rel_ci[1]),
      right: <span className="mono small">{pct(p.rel_lift)} <span className="muted">p {fmtP(p.p_value)}</span></span>,
    },
    ...a.secondary.map((s) => ({
      label: metricName(s.metric),
      sub: `secondary · Holm p ${fmtP(s.p_adjusted)}`,
      est: s.rel_lift, lo: s.rel_ci[0], hi: s.rel_ci[1],
      tone: s.significant ? tone(s.rel_ci[0], s.rel_ci[1]) : ("muted" as const),
      right: <span className="mono small">{pct(s.rel_lift)} <span className="muted">{s.significant ? "significant" : "n.s."}</span></span>,
    })),
    ...a.guardrails.map((g) => ({
      label: metricName(g.metric),
      sub: `guardrail · ${g.direction === "lower_is_better" ? "lower is better" : "higher is better"}`,
      est: g.rel_lift, lo: g.rel_ci[0], hi: g.rel_ci[1],
      tone: g.status === "breach" ? ("bad" as const) : g.status === "watch" ? ("neutral" as const) : ("muted" as const),
      right: <span className={`status ${g.status}`}>{g.status}</span>,
    })),
  ];

  return (
    <div className="page">
      <Link href="/" className="back">← All experiments</Link>
      <header className="exp-head">
        <div>
          <h1>{exp.name}</h1>
          <p className="muted">{exp.hypothesis}</p>
        </div>
        <div className="head-actions">
          {exp.scenario && (
            <a className="btn small" href={api.scenarioCsv(exp.scenario)}>
              Download data (CSV)
            </a>
          )}
          {exp.source === "upload" && (
            <button className="btn small danger-outline" onClick={remove}>
              Delete
            </button>
          )}
        </div>
      </header>

      <section className={`decision ${v.tone}`}>
        <div className="decision-top">
          <span className={`verdict big ${v.tone}`}>{v.label}</span>
          <h2>{a.decision.headline}</h2>
        </div>
        <ul>
          {a.decision.reasons.map((r, i) => (
            <li key={i}>{r}</li>
          ))}
        </ul>
        {a.decision.warnings.length > 0 && (
          <div className="warnings">
            {a.decision.warnings.map((w, i) => (
              <div key={i}>⚠ {w}</div>
            ))}
          </div>
        )}
        {exp.expected_verdict && (
          <div className="muted tiny">
            Simulated scenario: {exp.description} Expected verdict: {VERDICTS[exp.expected_verdict].label}.
          </div>
        )}
      </section>

      <section className="health">
        <div className={`card health-card ${a.srm.mismatch ? "bad" : "good"}`}>
          <div className="muted tiny">Traffic split (SRM check)</div>
          <strong>{(a.srm.observed_share * 100).toFixed(2)}% treatment</strong>
          <div className="small">
            expected {(a.srm.expected_share * 100).toFixed(0)}% · p = {a.srm.p_value.toExponential(1)}
          </div>
          <div className="tiny muted">{a.srm.mismatch ? "Mismatch: assignment is broken" : "Healthy split"}</div>
        </div>
        <div className={`card health-card ${a.power.enough_data ? "good" : "wait"}`}>
          <div className="muted tiny">Statistical power</div>
          <strong>Detects ±{(a.power.detectable_mde * 100).toFixed(1)}%</strong>
          <div className="small">target {(a.power.target_mde * 100).toFixed(0)}% · {a.power.users_per_group.toLocaleString()} users/group</div>
          <div className="progress"><span style={{ width: `${progress * 100}%` }} /></div>
        </div>
        <div className="card health-card neutral">
          <div className="muted tiny">CUPED variance reduction</div>
          <strong>{p.cuped && p.variance_reduction !== null ? `${(p.variance_reduction * 100).toFixed(0)}% less noise` : "Not used"}</strong>
          <div className="small">
            {p.cuped ? `CI ${(ciShrink * 100).toFixed(0)}% narrower using ${a.config.covariates[p.metric]}` : "Add a pre-experiment covariate"}
          </div>
        </div>
        <div className="card health-card neutral">
          <div className="muted tiny">Bayesian view</div>
          <strong>{p.prob_treatment_better > 0.999 ? "> 99.9%" : p.prob_treatment_better < 0.001 ? "< 0.1%" : `${(p.prob_treatment_better * 100).toFixed(1)}%`}</strong>
          <div className="small">probability treatment beats control</div>
        </div>
      </section>

      <section className="grid-2">
        <div className="card">
          <h2>Metrics</h2>
          <p className="muted small">Relative change vs. control with 95% confidence intervals. Bars crossing 0 are not significant.</p>
          <div className="means">
            <span className="muted small">{metricName(p.metric)}:</span>{" "}
            <span className="mono">{fmtMean(p.mean_control, p.kind, p.metric)}</span> → <span className="mono">{fmtMean(p.mean_treatment, p.kind, p.metric)}</span>
          </div>
          <Forest rows={metricRows} />
        </div>

        <div className="card">
          <h2>Lift over time</h2>
          <p className="muted small">
            Cumulative estimate by day. Early days swing wildly; that&apos;s why you fix the sample size in advance instead of stopping
            the first time p &lt; 0.05.
          </p>
          {a.timeline.length > 1 && (
            <LineChart
              series={[{ points: a.timeline.map((t) => ({ x: t.day, y: t.rel_lift })), className: "primary", band: a.timeline.map((t) => ({ lo: t.rel_ci[0], hi: t.rel_ci[1] })) }]}
              refLines={[{ y: 0, label: "no effect" }]}
              xLabel="day"
              yLabel="relative lift"
              yFormat={(y) => `${(y * 100).toFixed(0)}%`}
            />
          )}
          {a.timeline.length > 1 && (
            <LineChart
              series={[{ points: a.timeline.map((t) => ({ x: t.day, y: Math.max(t.p_value, 1e-6) })), className: "pval" }]}
              refLines={[{ y: 0.05, label: "p = 0.05", className: "alpha" }]}
              xLabel="day"
              yLabel="p-value"
              log
              height={170}
              yDomain={[Math.min(0.0005, ...a.timeline.map((t) => Math.max(t.p_value, 1e-6))), 1]}
              yFormat={(y) => (y >= 0.01 ? y.toFixed(2) : y.toExponential(0))}
            />
          )}
        </div>
      </section>

      <section className="card">
        <h2>Segments</h2>
        <p className="muted small">
          Effect on {metricName(p.metric)} within each group. A significant heterogeneity test (Cochran&apos;s Q, Bonferroni-corrected) means the
          average hides different stories.
        </p>
        <div className="segments">
          {Object.entries(a.segments).map(([col, seg]) => (
            <div key={col} className="segment-block">
              <div className="row-between">
                <h3>{metricName(col)}</h3>
                <span className={seg.heterogeneity.heterogeneous ? "status breach" : "status ok"}>
                  {seg.heterogeneity.heterogeneous ? "effects differ" : "consistent"} · Q p {fmtP(seg.heterogeneity.p_value)}
                </span>
              </div>
              <Forest
                rows={seg.rows.map((r) => ({
                  label: r.value,
                  sub: `${r.n.toLocaleString()} users`,
                  est: r.rel_lift, lo: r.rel_ci[0], hi: r.rel_ci[1], tone: tone(r.rel_ci[0], r.rel_ci[1]),
                  right: <span className="mono small">{pct(r.rel_lift)}</span>,
                }))}
              />
            </div>
          ))}
        </div>
      </section>

      <section className="card readout">
        <div className="row-between">
          <div>
            <h2>Experiment readout</h2>
            <p className="muted small">A summary for product managers, written from the analysis above. The statistics make the decision; the AI explains it.</p>
          </div>
          {!exp.readout && (
            <button className="btn primary" onClick={readout} disabled={writing}>
              {writing ? "Writing…" : "✍ Write readout"}
            </button>
          )}
        </div>
        {exp.readout && (
          <>
            <Markdown text={exp.readout.readout} />
            <div className="muted tiny">Written by {exp.readout.model}.</div>
          </>
        )}
      </section>
    </div>
  );
}

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, fmtP, metricName, pct, VERDICTS, type ExperimentSummary } from "@/lib/api";

export default function ExperimentsPage() {
  const [items, setItems] = useState<ExperimentSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.experiments().then(setItems, (e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  const uploads = items?.filter((i) => i.source === "upload") ?? [];
  const scenarios = items?.filter((i) => i.source === "scenario") ?? [];

  return (
    <div className="page">
      <header className="hero">
        <h1>Every A/B test ends with a decision.</h1>
        <p className="muted">
          Lift checks whether an experiment is trustworthy, measures the effect with honest uncertainty, applies CUPED to
          cut noise, guards against the classic mistakes (peeking, broken splits, testing too many metrics) and writes the
          readout for you.
        </p>
      </header>

      {error && <div className="banner error">{error}</div>}
      {!items && !error && <p className="muted">Loading experiments…</p>}

      {uploads.length > 0 && (
        <section>
          <h2 className="section-title">Your experiments</h2>
          <div className="cards">
            {uploads.map((e) => (
              <ExperimentCard key={e.id} e={e} />
            ))}
          </div>
        </section>
      )}

      {scenarios.length > 0 && (
        <section>
          <h2 className="section-title">
            Example experiments <span className="muted small">simulated online-store tests, each showing a different lesson</span>
          </h2>
          <div className="cards">
            {scenarios.map((e) => (
              <ExperimentCard key={e.id} e={e} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function ExperimentCard({ e }: { e: ExperimentSummary }) {
  const v = VERDICTS[e.verdict];
  return (
    <Link href={`/experiments/${e.id}`} className="card exp-card">
      <div className="row-between">
        <span className={`verdict ${v.tone}`}>{v.label}</span>
        <span className="muted tiny">{e.users.toLocaleString()} users</span>
      </div>
      <h3>{e.name}</h3>
      <p className="muted small clamp">{e.description || e.hypothesis}</p>
      <div className="exp-stat">
        <span className="muted tiny">{metricName(e.primary_metric)}</span>
        <strong className={e.rel_ci[0] > 0 ? "good" : e.rel_ci[1] < 0 ? "bad" : ""}>{pct(e.rel_lift)}</strong>
        <span className="muted tiny">
          [{pct(e.rel_ci[0])}, {pct(e.rel_ci[1])}] · p {fmtP(e.p_value)}
        </span>
      </div>
      <p className="headline small">{e.headline}</p>
    </Link>
  );
}

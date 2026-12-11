"use client";

import { useEffect, useState } from "react";
import { LineChart } from "@/components/Charts";
import { api, type Peeking } from "@/lib/api";

export default function PeekingPage() {
  const [data, setData] = useState<Peeking | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.peeking(20).then(setData, (e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  const last = data?.rows[data.rows.length - 1];
  const crossed = data?.example.find((e) => e.p_value < data.alpha);

  return (
    <div className="page">
      <header>
        <h1>The peeking problem</h1>
        <p className="muted">
          Checking an A/B test every day and stopping when p &lt; 0.05 feels harmless. It isn&apos;t. Below, {data ? data.sims.toLocaleString() : "20,000"} simulated
          A/A tests (both groups identical, so <em>any</em> &ldquo;winner&rdquo; is a false positive) are checked repeatedly.
        </p>
      </header>
      {error && <div className="banner error">{error}</div>}

      {data && last && (
        <>
          <section className="health">
            <div className="card health-card neutral">
              <div className="muted tiny">Check once at the end</div>
              <strong>{(data.rows[0].naive_false_positive_rate * 100).toFixed(1)}%</strong>
              <div className="small">false positives, as promised by α = {data.alpha}</div>
            </div>
            <div className="card health-card bad">
              <div className="muted tiny">Peek {last.looks} times, stop at p &lt; 0.05</div>
              <strong>{(last.naive_false_positive_rate * 100).toFixed(1)}%</strong>
              <div className="small">false positives: about 1 in {Math.round(1 / last.naive_false_positive_rate)} &ldquo;wins&rdquo; is fake</div>
            </div>
            <div className="card health-card good">
              <div className="muted tiny">Peek {last.looks} times with O&apos;Brien-Fleming</div>
              <strong>{(last.obf_false_positive_rate * 100).toFixed(1)}%</strong>
              <div className="small">back to the promised error rate</div>
            </div>
          </section>

          <section className="grid-2">
            <div className="card">
              <h2>False positives grow with every look</h2>
              <LineChart
                series={[
                  { points: data.rows.map((r) => ({ x: r.looks, y: r.naive_false_positive_rate })), className: "bad" },
                  { points: data.rows.map((r) => ({ x: r.looks, y: r.obf_false_positive_rate })), className: "good" },
                ]}
                refLines={[{ y: data.alpha, label: "promised 5%", className: "alpha" }]}
                xLabel="number of looks"
                yLabel="false positive rate"
                yDomain={[0, Math.max(0.3, last.naive_false_positive_rate)]}
                yFormat={(v) => `${(v * 100).toFixed(0)}%`}
              />
              <div className="legend">
                <span><i className="lg bad" /> stop at first p &lt; 0.05</span>
                <span><i className="lg good" /> O&apos;Brien-Fleming boundaries</span>
              </div>
            </div>
            <div className="card">
              <h2>One fake winner, up close</h2>
              <p className="muted small">
                A single A/A test. {crossed ? `On look ${crossed.look} the p-value dipped to ${crossed.p_value.toFixed(3)}: a daily peeker would have shipped. ` : ""}
                By the end it&apos;s nowhere near significant.
              </p>
              <LineChart
                series={[
                  { points: data.example.map((e) => ({ x: e.look, y: Math.abs(e.z) })), className: "primary" },
                  { points: data.example.map((e) => ({ x: e.look, y: e.obf_boundary })), className: "good dashed" },
                ]}
                refLines={[{ y: data.z_critical, label: "naive line (p = 0.05)", className: "alpha", labelAt: "start" }]}
                xLabel="look"
                yLabel="|z| statistic"
                yDomain={[0, Math.max(5, ...data.example.map((e) => Math.abs(e.z)))]}
                yFormat={(v) => v.toFixed(1)}
              />
              <div className="legend">
                <span><i className="lg primary" /> test statistic</span>
                <span><i className="lg good" /> O&apos;Brien-Fleming boundary (strict early, relaxed late)</span>
              </div>
            </div>
          </section>

          <section className="card">
            <h2>How to peek safely</h2>
            <ul className="tips">
              <li><strong>Fix the sample size first</strong> with the planner, and make the decision once, at the end.</li>
              <li><strong>Need to look early?</strong> Use a sequential design such as O&apos;Brien-Fleming boundaries: very strict early on, close to the usual threshold at the end.</li>
              <li><strong>Monitor guardrails continuously</strong> (crashes, latency) but don&apos;t treat early swings in the success metric as a decision.</li>
            </ul>
          </section>
        </>
      )}
    </div>
  );
}

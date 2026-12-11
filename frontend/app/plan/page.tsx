"use client";

import { useEffect, useState } from "react";
import { LineChart } from "@/components/Charts";
import { api, type Plan } from "@/lib/api";

type Form = { metric_type: "binary" | "continuous"; baseline: string; mde: string; daily: string; alpha: string; power: string; std: string };

export default function PlanPage() {
  const [form, setForm] = useState<Form>({ metric_type: "binary", baseline: "20", mde: "5", daily: "8000", alpha: "0.05", power: "0.8", std: "40" });
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const t = window.setTimeout(async () => {
      const binary = form.metric_type === "binary";
      try {
        setPlan(
          await api.plan({
            metric_type: form.metric_type,
            baseline: binary ? Number(form.baseline) / 100 : Number(form.baseline),
            mde_relative: Number(form.mde) / 100,
            daily_users: Number(form.daily),
            alpha: Number(form.alpha),
            power: Number(form.power),
            std: binary ? null : Number(form.std),
          }),
        );
        setError(null);
      } catch (e) {
        setPlan(null);
        setError(e instanceof Error ? e.message : String(e));
      }
    }, 250);
    return () => window.clearTimeout(t);
  }, [form]);

  const set = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value });
  const binary = form.metric_type === "binary";

  return (
    <div className="page">
      <header>
        <h1>Plan a test</h1>
        <p className="muted">
          Decide the sample size before launching. It&apos;s the single best protection against false wins: you analyse once, at the end,
          instead of stopping whenever the numbers look good.
        </p>
      </header>

      <div className="grid-plan">
        <div className="card form">
          <label>
            Metric type
            <select value={form.metric_type} onChange={set("metric_type")}>
              <option value="binary">Conversion rate (yes/no)</option>
              <option value="continuous">Average value (e.g. revenue per user)</option>
            </select>
          </label>
          <label>
            {binary ? "Current conversion rate (%)" : "Current average"}
            <input type="number" value={form.baseline} onChange={set("baseline")} min="0" step="any" />
          </label>
          {!binary && (
            <label>
              Standard deviation
              <input type="number" value={form.std} onChange={set("std")} min="0" step="any" />
            </label>
          )}
          <label>
            Smallest change worth detecting (relative %)
            <input type="number" value={form.mde} onChange={set("mde")} min="0.1" step="any" />
          </label>
          <label>
            Users per day entering the test
            <input type="number" value={form.daily} onChange={set("daily")} min="1" step="any" />
          </label>
          <div className="row">
            <label>
              Significance (α)
              <input type="number" value={form.alpha} onChange={set("alpha")} step="0.01" min="0.001" max="0.2" />
            </label>
            <label>
              Power
              <input type="number" value={form.power} onChange={set("power")} step="0.05" min="0.5" max="0.99" />
            </label>
          </div>
        </div>

        <div className="card">
          {error && <div className="banner error">{error}</div>}
          {plan && (
            <>
              <div className="plan-result">
                <div>
                  <span className="muted tiny">Users per group</span>
                  <strong>{plan.n_per_group.toLocaleString()}</strong>
                </div>
                <div>
                  <span className="muted tiny">Total users</span>
                  <strong>{plan.total_users.toLocaleString()}</strong>
                </div>
                <div>
                  <span className="muted tiny">Run for</span>
                  <strong>{plan.days} days</strong>
                </div>
              </div>
              <p className="small">
                To detect a <strong>{form.mde}%</strong> relative change {binary ? `from a ${form.baseline}% conversion rate` : ""} with{" "}
                {Math.round(Number(form.power) * 100)}% power at α = {form.alpha}, run until each group has{" "}
                <strong>{plan.n_per_group.toLocaleString()}</strong> users. Round up to whole weeks so weekday and weekend behaviour are
                both covered.
              </p>
              <h3>Smaller effects need far more data</h3>
              <LineChart
                series={[{ points: plan.curve.filter((c) => c.days !== null).map((c) => ({ x: c.mde_relative * 100, y: c.days ?? 0 })), className: "primary" }]}
                xLabel="smallest detectable change (%)"
                yLabel="days needed"
                xFormat={(v) => `${v.toFixed(1)}%`}
                yFormat={(v) => v.toFixed(0)}
                log
              />
              <p className="muted tiny">Halving the effect you want to detect roughly quadruples the sample size.</p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

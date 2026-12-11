"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api, metricName } from "@/lib/api";

type Guard = { metric: string; direction: "lower_is_better" | "higher_is_better" };

export default function NewExperimentPage() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [columns, setColumns] = useState<string[]>([]);
  const [name, setName] = useState("");
  const [hypothesis, setHypothesis] = useState("");
  const [variantCol, setVariantCol] = useState("variant");
  const [control, setControl] = useState("control");
  const [treatment, setTreatment] = useState("treatment");
  const [primary, setPrimary] = useState("");
  const [secondary, setSecondary] = useState<string[]>([]);
  const [guards, setGuards] = useState<Guard[]>([]);
  const [covariate, setCovariate] = useState("");
  const [segments, setSegments] = useState<string[]>([]);
  const [dateCol, setDateCol] = useState("");
  const [mde, setMde] = useState("5");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function pick(f: File | null) {
    setFile(f);
    setError(null);
    if (!f) return;
    const head = (await f.slice(0, 64 * 1024).text()).split(/\r?\n/)[0];
    const cols = head.split(",").map((c) => c.trim().replace(/^"|"$/g, "")).filter(Boolean);
    setColumns(cols);
    const find = (...names: string[]) => cols.find((c) => names.includes(c.toLowerCase())) ?? "";
    setVariantCol(find("variant", "group", "arm", "bucket") || cols[0]);
    setPrimary(find("converted", "conversion", "purchased") || "");
    setDateCol(find("day", "date"));
    if (!name) setName(f.name.replace(/\.csv$/i, "").replace(/[_-]+/g, " "));
  }

  const toggle = (list: string[], set: (v: string[]) => void, c: string) => set(list.includes(c) ? list.filter((x) => x !== c) : [...list, c]);
  const others = columns.filter((c) => c !== variantCol && c !== primary);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file || !primary) return;
    setBusy(true);
    setError(null);
    try {
      const exp = await api.upload(file, {
        name: name || "Untitled experiment",
        hypothesis,
        variant_column: variantCol,
        control,
        treatment,
        primary_metric: primary,
        secondary_metrics: secondary,
        guardrails: guards.map((g) => ({ ...g, tolerance: 0.02 })),
        covariates: covariate ? { [primary]: covariate } : {},
        segment_columns: segments,
        date_column: dateCol || null,
        mde_relative: Number(mde) / 100,
      });
      router.push(`/experiments/${exp.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  return (
    <div className="page narrow">
      <header>
        <h1>Analyse your experiment</h1>
        <p className="muted">
          Upload one row per user: which variant they saw, the metrics you care about, and optionally a pre-experiment value for CUPED and
          columns to segment by. Want to try it? Download any example experiment&apos;s CSV from its page.
        </p>
      </header>
      {error && <div className="banner error">{error}</div>}

      <form className="card form" onSubmit={submit}>
        <label>
          CSV file (up to 50 MB)
          <input type="file" accept=".csv,text/csv" onChange={(e) => pick(e.target.files?.[0] ?? null)} />
        </label>

        {columns.length > 0 && (
          <>
            <label>
              Experiment name
              <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
            </label>
            <label>
              Hypothesis
              <input value={hypothesis} onChange={(e) => setHypothesis(e.target.value)} placeholder="Changing X will improve Y because…" />
            </label>
            <div className="row">
              <label>
                Variant column
                <select value={variantCol} onChange={(e) => setVariantCol(e.target.value)}>
                  {columns.map((c) => <option key={c}>{c}</option>)}
                </select>
              </label>
              <label>
                Control label
                <input value={control} onChange={(e) => setControl(e.target.value)} />
              </label>
              <label>
                Treatment label
                <input value={treatment} onChange={(e) => setTreatment(e.target.value)} />
              </label>
            </div>
            <div className="row">
              <label>
                Primary metric
                <select value={primary} onChange={(e) => setPrimary(e.target.value)} required>
                  <option value="">Choose…</option>
                  {columns.filter((c) => c !== variantCol).map((c) => <option key={c}>{c}</option>)}
                </select>
              </label>
              <label>
                Smallest change worth detecting (%)
                <input type="number" value={mde} onChange={(e) => setMde(e.target.value)} min="0.1" step="any" />
              </label>
            </div>
            <label>
              Pre-experiment covariate for CUPED (optional)
              <select value={covariate} onChange={(e) => setCovariate(e.target.value)}>
                <option value="">None</option>
                {others.map((c) => <option key={c}>{c}</option>)}
              </select>
            </label>
            <fieldset>
              <legend>Secondary metrics</legend>
              {others.map((c) => (
                <label key={c} className="check">
                  <input type="checkbox" checked={secondary.includes(c)} onChange={() => toggle(secondary, setSecondary, c)} /> {metricName(c)}
                </label>
              ))}
            </fieldset>
            <fieldset>
              <legend>Guardrails: metrics that must not get worse</legend>
              {others.map((c) => {
                const g = guards.find((x) => x.metric === c);
                return (
                  <div key={c} className="check-row">
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={!!g}
                        onChange={() => setGuards(g ? guards.filter((x) => x.metric !== c) : [...guards, { metric: c, direction: "lower_is_better" }])}
                      />{" "}
                      {metricName(c)}
                    </label>
                    {g && (
                      <select
                        value={g.direction}
                        onChange={(e) => setGuards(guards.map((x) => (x.metric === c ? { ...x, direction: e.target.value as Guard["direction"] } : x)))}
                      >
                        <option value="lower_is_better">lower is better</option>
                        <option value="higher_is_better">higher is better</option>
                      </select>
                    )}
                  </div>
                );
              })}
            </fieldset>
            <fieldset>
              <legend>Segment by</legend>
              {others.map((c) => (
                <label key={c} className="check">
                  <input type="checkbox" checked={segments.includes(c)} onChange={() => toggle(segments, setSegments, c)} /> {metricName(c)}
                </label>
              ))}
            </fieldset>
            <label>
              Date or day column (for the over-time chart)
              <select value={dateCol} onChange={(e) => setDateCol(e.target.value)}>
                <option value="">None</option>
                {others.map((c) => <option key={c}>{c}</option>)}
              </select>
            </label>
            <button className="btn primary" disabled={busy || !primary}>
              {busy ? "Analysing…" : "Analyse experiment"}
            </button>
          </>
        )}
      </form>
    </div>
  );
}

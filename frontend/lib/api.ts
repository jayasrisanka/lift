// Typed client for the Lift API (backend/app/main.py).

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8200").replace(/\/$/, "");

export type Verdict = "ship" | "dont_ship" | "keep_running" | "no_effect" | "investigate";

export type Comparison = {
  metric: string;
  kind: "binary" | "continuous";
  n_control: number;
  n_treatment: number;
  mean_control: number;
  mean_treatment: number;
  abs_diff: number;
  abs_ci: [number, number];
  rel_lift: number;
  rel_ci: [number, number];
  p_value: number;
  se: number;
  prob_treatment_better: number;
  cuped: boolean;
  variance_reduction: number | null;
};

export type Secondary = Comparison & { p_adjusted: number; significant: boolean };
export type GuardrailResult = Comparison & { direction: string; tolerance: number; status: "ok" | "watch" | "breach" };

export type SegmentRow = {
  value: string;
  n: number;
  control_mean: number;
  treatment_mean: number;
  rel_lift: number;
  rel_ci: [number, number];
  p_value: number;
};

export type Analysis = {
  config: {
    name: string;
    hypothesis: string;
    primary_metric: string;
    alpha: number;
    mde_relative: number;
    expected_share: number;
    covariates: Record<string, string>;
  };
  srm: { n_control: number; n_treatment: number; expected_share: number; observed_share: number; chi2: number; p_value: number; mismatch: boolean };
  primary: Comparison;
  primary_unadjusted: Comparison;
  secondary: Secondary[];
  guardrails: GuardrailResult[];
  segments: Record<string, { rows: SegmentRow[]; heterogeneity: { q: number; df: number; p_value: number; heterogeneous: boolean; alpha: number } }>;
  timeline: { day: number; n: number; rel_lift: number; rel_ci: [number, number]; p_value: number }[];
  power: { detectable_mde: number; target_mde: number; enough_data: boolean; users_per_group: number; required_per_group: number | null };
  decision: { verdict: Verdict; headline: string; reasons: string[]; warnings: string[] };
};

export type ExperimentSummary = {
  id: string;
  name: string;
  hypothesis: string;
  source: "scenario" | "upload";
  scenario: string | null;
  expected_verdict: Verdict | null;
  description: string;
  created_at: string;
  verdict: Verdict;
  headline: string;
  primary_metric: string;
  rel_lift: number;
  rel_ci: [number, number];
  p_value: number;
  users: number;
};

export type Readout = { readout: string; model: string; created_at: string };
export type Experiment = ExperimentSummary & { analysis: Analysis; readout: Readout | null };

export type Plan = {
  n_per_group: number;
  total_users: number;
  days: number | null;
  curve: { mde_relative: number; n_per_group: number; days: number | null }[];
};

export type Peeking = {
  alpha: number;
  sims: number;
  z_critical: number;
  rows: { looks: number; naive_false_positive_rate: number; obf_false_positive_rate: number; obf_final_boundary: number }[];
  example: { look: number; z: number; p_value: number; obf_boundary: number }[];
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new Error(`Can't reach the Lift API at ${API_URL}. Is the backend running?`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON body */
    }
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const api = {
  experiments: () => request<ExperimentSummary[]>("/experiments"),
  experiment: (id: string) => request<Experiment>(`/experiments/${id}`),
  readout: (id: string) => request<Readout>(`/experiments/${id}/readout`, { method: "POST" }),
  remove: (id: string) => request<void>(`/experiments/${id}`, { method: "DELETE" }),
  upload: (file: File, config: object) => {
    const form = new FormData();
    form.append("file", file);
    form.append("config", JSON.stringify(config));
    return request<ExperimentSummary>("/experiments", { method: "POST", body: form });
  },
  plan: (body: object) =>
    request<Plan>("/plan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  peeking: (looks = 20) => request<Peeking>(`/peeking?looks=${looks}`),
  scenarioCsv: (key: string) => `${API_URL}/scenarios/${key}.csv`,
};

export const pct = (v: number, digits = 1, sign = true) => `${sign && v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
export const fmtP = (p: number) => (p < 0.0001 ? "< 0.0001" : p.toFixed(4));
export const metricName = (m: string) => m.replace(/_/g, " ");

export const VERDICTS: Record<Verdict, { label: string; tone: string }> = {
  ship: { label: "Ship", tone: "good" },
  dont_ship: { label: "Don't ship", tone: "bad" },
  keep_running: { label: "Keep running", tone: "wait" },
  no_effect: { label: "No effect", tone: "neutral" },
  investigate: { label: "Investigate", tone: "alert" },
};

export function fmtMean(v: number, kind: "binary" | "continuous", metric: string) {
  if (kind === "binary") return `${(v * 100).toFixed(2)}%`;
  if (/revenue|amount|spend|value/i.test(metric)) return `$${v.toFixed(2)}`;
  return v.toFixed(v >= 100 ? 0 : 2);
}

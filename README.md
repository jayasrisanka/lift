# Lift: an A/B testing platform that tells you when not to trust the result

Lift plans experiments, analyses them, and explains the decision in plain English. Each analysis runs the checks that experimentation teams use before believing a "win": sample ratio mismatch, statistical power, guardrail metrics, multiple-testing correction, variance reduction with CUPED, and segment heterogeneity. Each experiment ends in one of five verdicts: **Ship**, **Don't ship**, **Investigate**, **Keep running** or **No effect**.

The statistics make the decision. Claude only writes the readout for product managers, and it is given the analysis and told to use only those numbers.

![Experiment report](docs/screenshots/report.png)

## Six experiments, six different answers

Lift ships with six simulated e-commerce experiments (90k–120k users each, ~20% baseline conversion). Each one is built to show a different way that A/B tests go wrong or right, and the test suite checks that every one reaches the verdict it was designed for.

| Experiment | What's really going on | Lift's verdict |
| --- | --- | --- |
| One-page checkout | A real conversion improvement (+6% built in, measured +4.2%, 95% CI +1.7% to +6.7%) | **Ship** |
| New product-card colours | Nothing; a large, well-powered test of a change that does nothing | **No effect** |
| Recommendations carousel | A redirect bug drops ~3% of treatment users, so 49.4% land in treatment instead of 50% (p = 0.0001) | **Investigate**: results not trusted |
| Autoplay product videos | Conversion rises +6.3%, but pages load 12% slower and refunds jump | **Don't ship**: guardrails breached |
| Sticky add-to-cart bar | +8% on mobile, −11% on desktop; the average (+1%) hides both | **Investigate**: effects differ by device |
| Free-shipping banner | A real improvement, but only 3 days of data | **Keep running**: can detect ±8.6%, target was 5% |

| The SRM check catching a broken split | Segments revealing opposite effects |
| --- | --- |
| ![SRM](docs/screenshots/srm.png) | ![Segments](docs/screenshots/segments.png) |

## What it does

- **Plan a test.** Sample size and run time from baseline rate, smallest change worth detecting, daily traffic, α and power, with a curve showing how fast the required data grows for smaller effects. For a 20% conversion rate, detecting a 5% relative change takes 25,583 users per group.
- **Analyse an experiment.** Upload any user-level CSV, map the columns (variant, primary metric, secondary metrics, guardrails, pre-period covariates, segments, date), and get the full report.
- **Trust checks first.** A sample ratio mismatch (chi-square, p < 0.001) stops the analysis from recommending anything, because a broken split makes every other number unreliable.
- **CUPED.** Pre-experiment behaviour (sessions, spend) removes noise from the metric. On the built-in scenarios this removes 12–13% of the variance on conversion, giving a confidence interval about 6% narrower, which is the same as running the test with ~14% more users.
- **Guardrails.** Metrics that must not get worse (latency, refunds) with a tolerance. A significant move the wrong way blocks the launch; a worrying but non-significant one is flagged as *watch*.
- **Multiple metrics, handled honestly.** Secondary metrics are corrected with Holm-Bonferroni, so testing five metrics doesn't quietly produce a false win.
- **Segments.** Effects by device, user type and country, with Cochran's Q to test whether segment effects really differ (Bonferroni-corrected across segment columns) instead of eyeballing slices.
- **Lift over time.** The cumulative effect and p-value by day, to show how much early results swing.
- **Peeking lab.** 20,000 simulated A/A tests show that checking daily and stopping at p < 0.05 makes about 1 in 4 "winners" fake (24.9% false positives over 20 looks), and that O'Brien-Fleming boundaries bring it back to 5.0%.
- **AI readout.** One click writes a PM-ready summary (TL;DR, results, trustworthiness, next steps) with Claude. Without an API key, an offline template writes the same sections.

| Plan a test | Peeking lab |
| --- | --- |
| ![Planner](docs/screenshots/planner.png) | ![Peeking](docs/screenshots/peeking.png) |

## How it works

```mermaid
flowchart LR
    CSV["User-level CSV<br/>upload or built-in scenario"] --> MAP["Column mapping<br/>variant · metrics · guardrails<br/>covariates · segments · date"]
    MAP --> SRM{"SRM check<br/>chi-square"}

    subgraph Analysis["Statistical analysis"]
        SRM --> PRI["Primary metric<br/>Welch t-test + CUPED<br/>delta-method relative CI<br/>Bayesian P(better)"]
        SRM --> SEC["Secondary metrics<br/>Holm correction"]
        SRM --> GR["Guardrails<br/>breach / watch / ok"]
        SRM --> SEG["Segments<br/>Cochran's Q"]
        SRM --> PWR["Power<br/>detectable effect now"]
    end

    PRI --> DEC{"Decision rules"}
    SEC --> DEC
    GR --> DEC
    SEG --> DEC
    PWR --> DEC
    DEC --> UI["Next.js report"]
    DEC --> AI["Claude readout<br/>explains, never decides"]
    AI --> UI
```

**The decision is rule-based and ordered.** Broken split → *Investigate*. Guardrail breached → *Don't ship*. Segments moving in opposite directions → *Investigate*. Significant improvement → *Ship*. Significant harm → *Don't ship*. Not enough data to detect the target effect → *Keep running*. Otherwise → *No effect*. The order matters: a significant lift means nothing if the split is broken.

**Correct statistics, tested against references.** Sample sizes match the textbook two-proportion formula (14,751 per group for 10% → 11%). p-values match SciPy's Welch t-test. Confidence intervals cover the true value about 95% of the time in simulation, and CUPED narrows the interval without biasing the estimate.

**A simulator with real structure.** Each user has a hidden "intent" that drives both their pre-period behaviour and their conversion, which is what makes CUPED work, as it does on real product data. Scenarios layer effects on top: device-specific lifts, slower pages, more refunds, or a bug that drops low-intent mobile users from treatment.

## Quick start

**Docker:**

```bash
cp .env.example .env     # optional: add ANTHROPIC_API_KEY for Claude readouts
docker compose up --build
```

Open http://localhost:3000. The API is at http://localhost:8200/docs.

**Without Docker:**

```bash
# Backend (Python 3.11+)
cd backend
pip install -r requirements-dev.txt
uvicorn app.main:app --port 8200

# Frontend (Node 20+), in another terminal
cd frontend
npm install
npm run dev
```

To try the upload flow, download any scenario's data from its report page (**Download data (CSV)**) and upload it on **Analyse your data**.

## Your own data

One row per user. Lift needs a variant column and a metric; everything else is optional.

```csv
user_id,day,variant,device,country,user_type,pre_sessions,pre_revenue,converted,revenue,pages_viewed,refunded,page_load_ms
u000001,4,treatment,mobile,IN,returning,66,373.23,1,329.85,12,0,1306.0
```

Metrics can be binary (0/1) or continuous. Covariates should be measured **before** the experiment started, otherwise CUPED can remove part of the real effect.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/experiments` | All experiments with their verdicts |
| `GET` | `/experiments/{id}` | Full analysis and readout |
| `POST` | `/experiments` | Upload a CSV (multipart `file`) with a JSON `config` |
| `DELETE` | `/experiments/{id}` | Delete an uploaded experiment |
| `POST` | `/experiments/{id}/readout` | Write the readout (Claude or offline template) |
| `GET` | `/scenarios/{key}.csv` | Download a built-in scenario's data |
| `POST` | `/plan` | Sample size, run time and the effect-size curve |
| `GET` | `/peeking?looks=20` | Peeking simulation with O'Brien-Fleming boundaries |

## Project structure

```
backend/app/
  stats.py      sample size, Welch t-test, CUPED, delta-method CI, Bayesian view,
                SRM, Holm, Cochran's Q, peeking simulation
  analysis.py   experiment config, CSV parsing, full analysis and decision rules
  simulate.py   six e-commerce scenarios with known ground truth
  readout.py    Claude readout with offline template
  main.py       FastAPI app
backend/tests/  statistics vs reference values, scenario verdicts, readout, API
frontend/       Next.js 16 + TypeScript (hand-rolled SVG charts, no chart library)
```

## Testing

```bash
cd backend && pytest -q && ruff check .
cd frontend && npm run typecheck && npm run build
```

36 tests check the statistics against textbook formulas, SciPy and simulation (CI coverage, CUPED bias, peeking error rates), that all six scenarios reach their intended verdicts, that CSV upload gives the same answer as the built-in data, and that the Claude request contains only the analysis summary, using the real SDK against a mock transport.

## Ideas for next steps

- Sequential testing (mSPRT / always-valid p-values) for continuous monitoring
- Ratio metrics such as revenue per session, with the delta method
- Multi-arm tests and Dunnett's correction
- Warehouse connectors (BigQuery, Snowflake) instead of CSV upload

## License

MIT © 2026 Jayasri Sanka. All data is synthetic.

# MedSupply — Predict. Plan. Prevent.

**The Last-Mile Healthcare Crisis: Preventing Essential Medicine Stockouts Before They Happen**

[![CI](https://github.com/teja-7890/medsupply-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/teja-7890/medsupply-ai/actions/workflows/ci.yml)

MedSupply is a decision-support assistant for a network of healthcare facilities. It forecasts demand and computes the **probability** that each medicine runs out at each facility. It also finds stock that will expire unused, and an optimizer moves that stock to where it is needed without pushing any donor below its safety reserve. Whatever transfers cannot cover becomes a procurement plan.

Each morning it briefs the person using it, a district supply officer or a facility in-charge, with their next actions. Every recommendation explains what is happening, why, who is affected, what to do, what happens otherwise, and the expected impact. A crisis simulator reruns the whole pipeline under outbreaks, supplier delays, stock loss or facility closures, and compares four responses.

> Decision-support prototype running on **simulated data**. Not clinically validated and not deployed in any real facility. All impact figures are simulated estimates.

**Live demo:** https://medsupply-ai-02iq.onrender.com. It runs on a free instance, so the first load after a period of inactivity can take about a minute.

![Overview with the daily briefing](docs/overview.jpg)

## Contents

- [Chosen vertical](#chosen-vertical)
- [Approach and logic](#approach-and-logic)
- [How the solution works](#how-the-solution-works)
- [How it meets the challenge](#how-it-meets-the-challenge)
- [Run it](#run-it)
- [Testing and code quality](#testing-and-code-quality)
- [Security](#security)
- [Accessibility](#accessibility)
- [Efficiency](#efficiency)
- [Assumptions](#assumptions)
- [How the numbers are computed](#how-the-numbers-are-computed)
- [Known limitations](#known-limitations)

## Chosen vertical

**Healthcare supply chain: The Last-Mile Healthcare Crisis, preventing essential medicine stockouts before they happen.**

The assistant is designed around two personas, and adapts its content and wording to whichever one is using it:

| Persona | What they need | What MedSupply gives them |
| --- | --- | --- |
| **District supply officer** (default) | See every facility; decide which transfers and orders to authorise | A district-wide briefing, risk across all facilities, the optimized transfer plan, the procurement plan, the crisis simulator and the audit trail |
| **Facility in-charge** (choose a facility under **Viewing as**) | Know what is about to run out *here* and what to do today | Only that facility's risks, batches and orders, with every recommendation rewritten as *their* next step. A facility may only approve or reject recommendations that involve it. |

For example, the same transfer reads differently for each role:

| Role | Next step shown |
| --- | --- |
| District supply officer | "Approve moving 274 units of Amoxicillin from CHC Kheda to PHC Moti Nagar, then notify both facilities." |
| In-charge, CHC Kheda (donor) | "Pack and dispatch 274 units of Amoxicillin to PHC Moti Nagar; you keep at least 376 units in reserve." |
| In-charge, PHC Moti Nagar (recipient) | "Expect 274 units of Amoxicillin from CHC Kheda in about 0.9 h; dispense the earliest-expiring batch first." |

## Approach and logic

MedSupply makes decisions the way a careful supply officer would, but with numbers behind every step:

1. **Predict demand honestly.** Three transparent forecasting methods are backtested on held-out weeks, and the winner is used. Days when a facility was already out of stock are excluded, because zero dispensing during a stockout is not zero demand. A detected demand spike switches the forecast to the new level.
2. **Turn forecasts into risk.** For each facility × medicine, 1,000 simulated futures model random demand, delivery delays, and batches used oldest-expiry-first. They give the *probability* of running out within 7, 14 and 30 days, along with the reasons.
3. **Find waste before it happens.** A first-expiry-first-out (FEFO) projection shows which batches will expire unused.
4. **Fix with what already exists first.** An optimizer moves stock, preferring batches that would otherwise expire. It never takes a donor below its own 14-day reserve, never moves stock that would expire before it can be used, and never sends cold-chain medicines on non-refrigerated routes.
5. **Buy only the remainder.** Procurement orders what transfers cannot cover. It uses the emergency supplier only when a regular order would arrive too late.
6. **Brief, explain and let a human decide.** The daily briefing ranks the next actions for the current role. Every recommendation answers six questions, and a person approves or rejects it. Approval updates stock, reruns everything, and is written to the audit trail under that person's role.
7. **Stress-test the plan.** The crisis simulator reruns the whole loop under outbreaks, delays, stock loss or closures. It compares four responses on identical random futures, so the comparison is fair.

## How the solution works

### Core features → where they live

| Official feature | Method | Code | API | UI page |
| --- | --- | --- | --- | --- |
| **1. Predictive Stockout Intelligence** | <ul><li>Backtested demand forecast: the best of seasonal naive, 28-day moving average and EWMA.</li><li>Spike detection: robust z-score and the ratio of the last 7 days to the last 28.</li><li>**Monte Carlo** of 1,000 negative-binomial demand paths per facility × medicine, with FEFO batch use and supplier lead-time noise.</li><li>Outputs: P(stockout) at 7/14/30 days, expected stockout date, days of stock, confidence and ranked drivers.</li></ul> | `backend/app/engines/forecast.py`, `montecarlo.py`, `pipeline.py` | `GET /api/risk`, `GET /api/series/{f}/{m}`, `GET /api/forecast-evaluation` | Risk & Expiry, Overview |
| **2. Medicine Expiry Intelligence** | Batch-level FEFO projection against forecast demand, giving the units and ₹ projected to expire unused. Wasting batches get a rescue bonus in the optimizer. | `backend/app/engines/expiry.py` | `GET /api/expiry` | Risk & Expiry |
| **3. Smart Resource Redistribution** | **Mixed-integer program** per medicine (SciPy `milp` / HiGHS), with these constraints:<ul><li>donor 14-day reserve</li><li>batch limits</li><li>use-before-expiry</li><li>cold chain</li><li>transport cost, fixed trip cost and a minimum transfer size</li></ul>It reports which constraints were binding, plus before/after risk for both recipient and donor. | `backend/app/engines/optimizer.py` | `GET /api/redistribution`, `GET /api/export/transfers.csv` | Redistribution |
| **4. Intelligent Procurement Planning** | Runs on the need left **after** redistribution:<ul><li>reorder point `μL + z√(Lσ² + μ²σ_L²)` and an order-up-to level</li><li>service levels set by VEN class (vital, essential, non-essential)</li><li>pack-size rounding and a shelf-life cap against overstocking</li><li>the emergency supplier only when P(stockout before delivery) > 0.5</li></ul> | `backend/app/engines/procurement.py` | `GET /api/procurement`, `GET /api/export/procurement.csv` | Procurement |
| **5. AI Decision Intelligence** | <ul><li>Role-aware daily briefing.</li><li>Rule-based explanation engine filled only with computed values: 6 questions per recommendation.</li><li>Approve/reject workflow, with role-based permission, that applies the action and reruns the pipeline.</li><li>Full audit trail.</li></ul> | `backend/app/engines/briefing.py`, `explain.py`, `backend/app/api/context.py`, `backend/app/state.py` | `GET /api/briefing`, `GET /api/recommendations`, `POST /api/recommendations/{id}/decision`, `GET /api/audit` | Overview, Decisions & Audit |
| **What-if Crisis Simulator** | Applies scenario changes to an in-memory copy, reruns the full pipeline, and scores 4 policies on the *same* demand paths (common random numbers). | `backend/app/engines/simulator.py` | `GET /api/scenarios/presets`, `POST /api/simulate` | Crisis Simulator |

The explanation and briefing engines are **not** language models, and the UI says so. They cannot invent facts, because every sentence is filled from computed results.

### The brief's example, handled end to end

The brief describes Facility A running out of Medicine X in four days while Facility B has surplus, some of which may expire. The synthetic dataset plants exactly this case. The numbers below are produced by running the code (seed 42):

1. **Prediction.** PHC Moti Nagar has 140 usable Amoxicillin capsules. Demand jumped to about 1.5× its 4-week average, so the forecast switches to the post-spike level of 34.6 a day. That gives **4.0 days of stock, P(stockout ≤ 7 days) = 100%, and an expected stockout on 2026-12-11.** Its next delivery (600 units from MedLife Distributors) is delayed by 10 days.
2. **Expiry.** CHC Kheda holds batch AMX500-24194 (520 units), which expires in 12 days. The FEFO projection says 283 will be used, so **237 units (₹498) will expire unused.**
3. **Redistribution.** The optimizer moves **274 units of that expiring batch** from CHC Kheda to PHC Moti Nagar. It stops at 274 because **the donor reserve constraint is binding**: CHC Kheda must keep 376 units, its 14-day p90 cover. It then adds **116 units from PHC Sonpur**. PHC Moti Nagar's P(stockout ≤ 7 days) drops from **100% to 0%**, and 237 units are rescued from expiry.
4. **Procurement.** PHC Sonpur, the second donor, gets a routine reorder, because outgoing transfers count against its inventory position. Separately, PHC Kalpi has about 2 days of insulin left. Insulin cannot travel on a non-cold-chain route, so no transfer is feasible, and the engine raises an **urgent emergency order of 14 vials (₹3,360, including a ₹1,120 premium).**
5. **Decision.** Approving a recommendation applies it to the simulated inventory and reruns the pipeline. The audit trail records DETECTED → GENERATED → APPROVED (with the approver's role) → OUTCOME.

### Architecture

```mermaid
flowchart LR
  UI["React + TypeScript frontend<br/>6 pages, role selector"] -- "REST / JSON<br/>?facility=context" --> API["FastAPI routers<br/>app/api/"]
  API --> SEC["security.py · schemas.py · auth.py<br/>headers, validation, token, rate limit"]
  API --> ST["AppState<br/>dataset, decisions, audit"]
  ST --> P["pipeline.run()<br/>scenario → risk → planning"]
  subgraph Engines["Engines (pure functions)"]
    F["forecast.py<br/>backtest + champion"] --> MC["montecarlo.py<br/>1,000 paths, FEFO"]
    MC --> E["expiry.py<br/>FEFO waste"]
    E --> O["optimizer.py<br/>MILP (HiGHS)"]
    O --> PR["procurement.py<br/>ROP, order-up-to"]
    PR --> X["explain.py + briefing.py<br/>6 questions, daily briefing"]
  end
  P --> F
  SIM["simulator.py<br/>scenario overlay, 4 policies"] --> P
  API --> SIM
  GEN["data/generator.py<br/>seeded synthetic network"] --> ST
```

| Path | Responsibility |
| --- | --- |
| `backend/app/engines/` | Forecasting, Monte Carlo, expiry, optimization, procurement, explanations, briefing, simulator: pure functions over pandas DataFrames. One run is orchestrated by `pipeline.py` from `scenario.py`, `run_context.py`, `risk.py` and `planning.py` |
| `backend/app/api/` | Routers (`routes_data.py` read-only, `routes_exports.py` CSV, `routes_actions.py` state-changing), user context, auth, serialisation |
| `backend/app/schemas.py`, `security.py`, `config.py` | Request validation, HTTP hardening, environment configuration |
| `backend/app/state.py`, `data/generator.py` | In-memory state and audit trail; deterministic synthetic data |
| `frontend/src/pages/`, `components/` | Six pages; reusable accessible components (`ui.tsx`), briefing, map, recommendation card, series detail, forecast accuracy and simulation results, all in strict TypeScript |
| `frontend/src/types.ts`, `chartTheme.ts` | Types of every API payload (mirroring the FastAPI responses), and one chart theme for every chart |
| `backend/tests/`, `frontend/src/test/` | 51 backend tests and 26 frontend tests |

Design rules:

- Stock is derived only from batches, so no separate stock counter can drift out of step.
- Scenarios never modify the base data.
- Every API response carries `run_id`, `scenario`, `generated_at` and the user `context`.

## How it meets the challenge

| Challenge expectation | Evidence in this repository |
| --- | --- |
| **Smart, dynamic assistant** | A daily briefing ranks the next actions. Recommendations update live after every decision. The crisis simulator reruns the whole analysis on demand. |
| **Logical decision making based on user context** | The `facility` context changes what is shown, how each action is worded, and what the user may approve. Each decision comes from explicit rules: reserves, expiry, cold chain, service levels and lead times. |
| **Practical, real-world usability** | <ul><li>One-click approve/reject with an audit trail.</li><li>CSV exports for the procurement office and for dispatch.</li><li>Works on phones (responsive layout).</li><li>Offline-capable map.</li><li>Plain-language explanations.</li></ul> |
| **Clean, maintainable code** | Small modules with one job each and pure engine functions. The backend passes `mypy --strict`; the frontend is strict TypeScript with typed API payloads. Lint enforces docstrings on every function and complexity of at most 10. `ruff` and typescript-eslint (strict, type-checked) run with zero warnings, plus Prettier formatting, and CI runs on every push. |

| Evaluation focus area | Where to look |
| --- | --- |
| Code quality | [Testing and code quality](#testing-and-code-quality), `backend/pyproject.toml` (ruff, mypy), `frontend/tsconfig.json`, `frontend/eslint.config.js`, `.editorconfig` |
| Security | [Security](#security), [`SECURITY.md`](SECURITY.md), `backend/app/security.py`, `schemas.py`, `api/auth.py`, `backend/requirements.txt` (hash-locked), `Dockerfile` |
| Efficiency | [Efficiency](#efficiency) |
| Testing | `backend/tests/`, `frontend/src/test/`, `.github/workflows/ci.yml` |
| Accessibility | [Accessibility](#accessibility), `frontend/src/components/ui.tsx`, `frontend/src/test/` |
| Problem statement alignment | [Core features](#core-features--where-they-live) and [the brief's example](#the-briefs-example-handled-end-to-end) |

## Run it

You need Python 3.12+ and Node 20.19+.

**Backend** (terminal 1)

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install --require-hashes -r requirements-dev.txt   # exact, hash-checked versions
uvicorn app.main:app --reload --port 8000
```

**Frontend** (terminal 2)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The data is generated in memory at startup (seed 42, about 4 seconds), so there is no database to set up. The API documentation is at http://localhost:8000/docs.

**Deploy.** One container serves both the React app and the API; the live demo runs this on Render. To deploy on Google Cloud Run instead:

```bash
gcloud run deploy medsupply --source . --region asia-south1 --allow-unauthenticated --memory 1Gi
```

The `Dockerfile` builds the frontend with Node, then serves it from FastAPI on the platform's `$PORT` as an unprivileged user. Base images are pinned to exact releases, Python packages are installed from the hash-locked `requirements.txt`, and a `HEALTHCHECK` probes `/api/health`. The same image deploys on Render (New → Web Service → Docker).

**Configuration** (all optional; see [`SECURITY.md`](SECURITY.md) for production values):

| Variable | Default | Effect |
| --- | --- | --- |
| `API_TOKEN` | unset (open demo) | When set, approve/reject, simulate and reset require `Authorization: Bearer <token>` |
| `ENABLE_RESET` | `true` | Allow `POST /api/reset` |
| `ALLOWED_ORIGINS` | local dev ports | CORS allow-list |
| `RATE_LIMIT_PER_MINUTE` | `30` | Per-client limit on write endpoints |
| `MAX_BODY_BYTES` | `16384` | Larger request bodies get HTTP 413 |
| `TRUSTED_PROXY_HOPS` | `0` (`1` in the Docker image) | How many reverse proxies may report the client address in `X-Forwarded-For`; entries a client adds itself are ignored |

## Testing and code quality

```bash
cd backend  && ruff check app tests && ruff format --check app tests && mypy && python -m pytest --cov=app
cd backend  && pip-audit -r requirements.txt --require-hashes --disable-pip
cd frontend && npm run typecheck && npm run lint && npm run format:check && npm test && npm run build
```

**Backend: 51 pytest tests, 95% line and branch coverage.** CI fails below 90%.

- *Engines:*
  - forecast accuracy against the noise floor, interval coverage and probability calibration
  - determinism, and no negative inventory
  - detection of the planted stockout, and monotonic probabilities
  - donor reserve and expiry constraints on transfers, and the cold-chain block
  - FEFO consistency and common random numbers
  - the approve → rerun → audit flow, and simulator policy ordering
  - every policy under closure, stock-loss and combined disruptions (never negative waste or cost)
  - the no-stock Monte Carlo path
- *API:*
  - provenance on every response, and every endpoint responding
  - security headers, including a strict CSP and HSTS, and the API docs page's hash-based CSP exception
  - 7 kinds of invalid scenario input, unknown facility codes, and query and decision validation
  - token authentication, oversize bodies, rate limiting (including its bounded memory), path traversal and safe page serving
  - client addresses that cannot be spoofed with a forged `X-Forwarded-For` header
  - CSV export and formula-injection neutralisation
  - the role-aware briefing, context scoping, and facility-level authorisation, including the actor recorded in the audit trail

**Frontend: 26 Vitest + Testing Library tests.**

- helpers and API error handling
- every shared component's behaviour, plus the series detail, forecast-accuracy and simulation-result panels
- the scenario form: each control becomes exactly the transform the API validates
- approve/reject requests that carry the user context, and the confirmation banner that stays visible after a decision
- the app shell: skip link, landmarks, navigation, page titles and the role switch
- **automated axe-core accessibility checks** on each component and on the full overview

**Static analysis:**

- `ruff` enforces 18 rule families with zero findings, plus `ruff format`:
  - correctness and style: pyflakes, pycodestyle, isort, bugbear, pyupgrade, simplify, comprehensions, naming, returns, pylint, pytest style
  - **flake8-bandit security rules**
  - **docstrings on every public module, class and function** (Google convention)
  - **type annotations on every function**
  - **cyclomatic complexity of at most 10 per function**. The optimizer, data generator, simulator, Monte Carlo and pipeline were split into small, typed modules, and regression checks confirmed byte-identical results.
- **`mypy --strict`** type-checks the whole backend with zero errors (pandas, which ships no type information, is the only untyped library).
- The frontend is **strict TypeScript** (`strict`, `noUncheckedIndexedAccess`, no unused code). Every API payload has a type in `types.ts`, and `npm run build` refuses to build if type-checking fails.
- ESLint runs **typescript-eslint's strict type-checked** rules plus the React, hooks and **jsx-a11y strict** rule sets, with zero warnings allowed, and Prettier formats everything.
- **Descriptive names throughout:** single-letter variable names are gone (ESLint `id-length` enforces this in the frontend; only `x`/`y` map coordinates are allowed), and every backend function is under 55 lines including its docstring. A readability pass renamed every abbreviation in the engines (`fac` → `facilities`, `ds` → `dataset`, and so on), and regression checks again confirmed byte-identical engine and API output.

**CI:** `.github/workflows/ci.yml` runs, on every push: lint, format, `mypy --strict` and `tsc`, tests with coverage, `pip-audit` and `npm audit`, and the production build.

## Security

Full details are in [`SECURITY.md`](SECURITY.md).

- **Strict input validation** (`backend/app/schemas.py`):
  - Every request body is a Pydantic model that rejects unknown fields.
  - Numbers are range-checked: demand multiplier 0.1–5, delays 0–60 days, loss 0–100%.
  - Codes must match `^[A-Z0-9-]{2,12}$` and must exist.
  - Lists and text are length-limited.
  - Path and query parameters are validated too.
- **Authorisation:**
  - An optional bearer token (`API_TOKEN`) protects every state-changing endpoint, compared in constant time.
  - A facility in-charge can only decide on recommendations that involve their facility (HTTP 403 otherwise).
  - Every decision is logged with the actor's role.
- **Abuse protection:** a per-client rate limit on the CPU-heavy write endpoints, and a 16 KB request-body limit (HTTP 413).
- **Security headers** on every response:
  - a Content-Security-Policy with `default-src 'self'`, no inline scripts or styles, and `frame-ancestors 'none'`
  - HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and `Permissions-Policy`
  - CORP/COOP, and `Cache-Control: no-store` on API responses
  - the interactive API docs (`/docs`) get their own policy: only Swagger UI's CDN and the SHA-256 hash of its single inline script, never `'unsafe-inline'`
- **CORS** is limited to `ALLOWED_ORIGINS`; production is same-origin.
- **No path traversal:** the page route resolves every path and refuses anything outside the built frontend folder.
- **Safe exports:** CSV cells that a spreadsheet would run as formulas are neutralised (CWE-1236).
- **No information leaks:** clients get a generic error message, and details are logged server-side only. The server header is hidden.
- **Supply chain and runtime:**
  - The container runs as an unprivileged user, from base images pinned to exact releases.
  - Python dependencies, including transitive ones, are locked to exact versions with SHA-256 hashes and installed with `--require-hashes`.
  - `pip-audit` and `npm audit` run in CI and report 0 known vulnerabilities.
  - Frontend packages are installed with lifecycle scripts disabled in the image build.
  - The rate limiter identifies clients only by addresses our own proxy reports, so a forged `X-Forwarded-For` header cannot bypass it.
  - No secrets are needed or stored.

## Accessibility

Audited with **axe-core against WCAG 2.2 AA plus best practices on all six pages, in both roles, at desktop (1440 px) and phone (390 px) widths: 0 violations.** The same rules run automatically in the frontend test suite, and ESLint enforces `jsx-a11y` strict rules.

- **Structure:** a skip link, landmark regions (`header`, `nav`, `main`), one `h1` per page and a logical heading order. Page changes update the document title, move focus to the main region, and are linkable (`#/risk`).
- **Labels:** every control has a visible label, including the role selector, filters, sliders (with `aria-valuetext` and live `output` values) and grouped form fields.
- **Keyboard:** real links and buttons, toggle buttons with `aria-pressed`, the current page marked with `aria-current`, focusable scrollable tables, and a high-visibility focus ring.
- **Text alternatives:** charts and the facility map have descriptive labels, an expandable data table, and a screen-reader list of every facility and transfer.
- **Not colour alone:** every probability is shown as a number with a spoken "high / medium / low risk" label, and chart lines also differ by dash pattern.
- **Announcements:** loading, results, approvals and errors are announced with live regions (`role="status"`, `role="alert"`).
- **Visual:** text contrast meets AA, and content reflows to one column on small screens (WCAG 1.4.10). `prefers-reduced-motion` turns animations off, and forced-colours mode keeps borders visible.

## Efficiency

| Area | Measure |
| --- | --- |
| Startup | Data, backtest, accuracy audit and the first pipeline run take about **4 s**. They are built once, in the background, under a lock, so concurrent first requests never duplicate the work. |
| Monte Carlo | 96 series × 1,000 paths × 30 days, fully vectorised in NumPy. A full pipeline rerun takes about **1 s**. |
| Optimizer | Small per-medicine MILPs that solve in milliseconds, with a 10-second safety limit. |
| Crisis simulator | Four policies share one set of demand paths. A full simulation takes about **1.2 s**. |
| Requests | Results are cached per run and only recomputed when data or decisions change. Batches are pre-indexed by facility × medicine. |
| Frontend | Libraries are split into separately cached chunks (React, charts, icons), the app code is 14 kB gzipped, and chart animations are off. |
| Footprint | No database and no external services; about 160 MB of memory; a slim multi-stage Docker image. |

## Assumptions

- **Simulated data only.** No real patient or facility data is used. All data is generated in memory from a fixed seed.
- **Network:** a fictional Navgarh district with 1 warehouse, 1 district hospital, 2 CHCs and 5 PHCs, each with lat/lon coordinates.
  - Road distance is 1.3× straight-line distance, and travel speed is 35 km/h.
  - A trip costs ₹400 + ₹14/km, plus ₹0.15 per unit.
  - Only routes between cold-chain facilities (warehouse, hospital, CHCs) carry cold-chain medicines.
- **Medicines:** 12 essential medicines across 9 categories, each with a unit cost in ₹, a VEN class, a shelf life and a pack size.
- **Demand:** 180 days of daily consumption per facility × medicine. Draws are negative binomial (shape 8), scaled by facility size, with a weekday profile, a small random trend, and a 10% seasonal bump for antibiotics and respiratory medicines.
- **Stock:** 1–2 batches per facility × medicine, covering 14–55 days of demand, with staggered expiry dates.
- **Orders:** about 25% of items have an open order from one of two suppliers, with lead times of 7±2 and 9±2.5 days. An emergency supplier delivers in 2 days at 1.5× the price.
- **Warehouse:** for its expiry projection, the warehouse is assumed to issue about 50% of district consumption per day.
- **Policy rules:**
  - Every donor keeps a 14-day p90 reserve.
  - Transfers aim for 14 days of p90 cover.
  - Service levels are 99% for vital, 95% for essential and 90% for non-essential medicines.
  - The emergency supplier is used only when P(stockout before a regular delivery) > 0.5.
- **People stay in charge.** The system only recommends; nothing changes until a user approves.
- **Roles:** the "Viewing as" selector personalises the interface; it is not authentication. In production, the role would come from the signed-in identity.
- **Planted demonstration cases:**
  - an imminent stockout plus a demand spike (PHC Moti Nagar, Amoxicillin)
  - surplus about to expire (CHC Kheda)
  - a supplier delay (MedLife, +10 days)
  - an ORS shortage (PHC Tirthpura)
  - an insulin shortage that cold-chain rules block from being solved by transfer (PHC Kalpi)
  - near-expiry Oxytocin (district hospital)
  - a historical stockout recorded as censored demand (PHC Kalpi, Paracetamol)

## How the numbers are computed

- **Censored demand.** Days marked as stocked-out are excluded from every demand estimate, because zero dispensing during a stockout is not zero demand.
- **Forecast evaluation.** A rolling-origin backtest with 4 weekly cut-offs and a 7-day horizon, over 96 series:

  | Method | MAE | WAPE | MASE |
  | --- | --- | --- | --- |
  | Seasonal naive | 12.96 | 43.0% | 1.005 |
  | **28-day moving average (champion)** | **9.74** | **32.3%** | **0.755** |
  | EWMA (half-life 7 days) | 9.78 | 32.4% | 0.758 |

- **Accuracy audit.** Uses held-out weeks only; see `forecast.accuracy_audit`. The results are shown on the Risk & Expiry page and enforced by tests.

  | Check | Result | What it means |
  | --- | --- | --- |
  | Gap to noise floor | **5.4%** (WAPE 32.3% vs 30.7%) | The generator's hidden true demand rate gives the lowest error any forecast could reach on this data. The champion is within 5.4% of it, so the remaining error is mostly irreducible day-to-day randomness. |
  | 80% prediction-interval coverage | **82.4%** of held-out days | The negative-binomial demand spread is calibrated, neither over- nor under-confident. |
  | Stockout-probability calibration | Brier **0.098** vs 0.240 for no skill (**59% skill**), 1,920 cases | Predicted vs observed stockout frequency per bin: 2% vs 4%, 19% vs 22%, 36% vs 37%, 62% vs 63%, 81% vs 79%, 99% vs 98%. |

  The hidden true rate is used only for this evaluation, never by the forecasting or risk engines. On synthetic data, a model partly recovers structure that the generator created, so these scores show the method works rather than proving real-world accuracy.
- **Stockout probability.** The share of the 1,000 simulated paths in which demand goes unmet on or before day *d*. Expired batches are written off on their expiry day, stock is used FEFO, and arrivals land on a sampled day.
- **Confidence.** HIGH, MEDIUM or LOW, based on the series' backtest WAPE, the amount of uncensored history, and whether a level shift was detected.
- **Simulator.** Each policy is scored over a 14-day crisis window on the same random demand paths. In the preset *Diarrhoea outbreak: ORS and zinc +100% at 3 PHCs*:
  - "Do nothing" gives 38 expected stockout-days.
  - Redistribution alone gives 5.5.
  - The combined policy gives 1.8, at ₹6,514, with 237 fewer units wasted.

## Screenshots

| | |
| --- | --- |
| ![Risk and expiry with the accuracy audit](docs/risk.jpg) | ![Redistribution with before/after risk](docs/redistribution.jpg) |
| ![Procurement plan with CSV export](docs/procurement.jpg) | ![Crisis simulator comparing four policies](docs/simulator.jpg) |

## Known limitations

- All data is synthetic, so the forecast scores and impact estimates are not evidence of real-world performance.
- The forecast uses transparent statistical methods. A gradient-boosted global model is future work, and would have to beat these methods in the same backtest to be adopted.
- Routine replenishment beyond existing orders is not simulated inside the 30-day risk horizon. P(stockout ≤ 30 days) therefore means "if no new order is placed", which is why the simulator uses a 14-day crisis window.
- Transport cost and time are estimated from straight-line distance. A recipient's consumption of transferred batches ignores its own older batches.
- State is held in memory and resets when the server restarts. "Reset demo" on the Decisions page regenerates it.
- The role selector is not authentication (see [Assumptions](#assumptions)).
- A real deployment would need integration with existing stock systems, validation against real consumption records, and review by pharmacists and supply officers.

## License

[MIT](LICENSE)

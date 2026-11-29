# Vistara — Intelligence in Every Move.

**Attendee-growth command center for CampusFest 2025 (New Delhi)**  
RISA Labs · Growth APM assignment · Challenge A (Attendee Growth) · **Ritvika Kulshreshtha**

> **Live Deployed Product (Google Cloud Run):** **https://vistara.cloud.run/**  
> **Live Mirror (Vercel):** **https://vistara-campusfest.vercel.app**  
> **GitHub Repository:** **https://github.com/Kritvi0208/Vistara**

| Deliverable | Location / Link |
|---|---|
| **Live working product (Cloud Run + Vercel)** | **https://vistara.cloud.run/** · **https://vistara-campusfest.vercel.app** (`app/` source) |
| **Three-slide growth strategy (PDF)** | [`docs/Growth_Strategy.pdf`](docs/Growth_Strategy.pdf) |
| **Three-slide strategy (editable PowerPoint)** | [`docs/Growth_Strategy.pptx`](docs/Growth_Strategy.pptx) |
| **Original dataset (unmodified)** | [`data/original/Attendee Dataset.xlsx`](data/original/Attendee%20Dataset.xlsx) |
| **Automated test suite (54 passing)** | `tests/` (§23) |
| **Product screenshots** | [`docs/screenshots/`](docs/screenshots/) |

**Provenance labels used throughout** (in this README, the slides and the product UI):
**[A] Actual** = computed from the supplied workbook · **[U] Adjusted** = an edit made in the live workspace · **[D] Derived** = arithmetic on actuals · **[P] Projection / assumption** = a planning input or model output. All workbook records are **synthetic data supplied with the assignment**.

---

## 1. Project overview

Vistara is the operating system a small festival growth team would use between the **15 March 2025 planning cutoff** and the **12–13 April 2025 festival**. It has five areas:

| Area | Purpose |
|---|---|
| **Vistara Command Center** | Funnel KPIs, target vs actual, trends, campaign efficiency, budget use, alerts, diagnosis |
| **Vistara Campaigns** | Manage historical channels, the five growth bets and new campaigns: owners, budgets, status, scores, levers, logged data corrections |
| **Vistara Growth Simulator** | Deterministic cohort model with budget, capacity and consent-pool feasibility checks; scenarios can be saved |
| **Execution** | Task board (owners, deadlines, priority, campaign links, overdue/upcoming) and experiment tracker with scale/change/stop gates |
| **Data & Audit** | Workbook checksum, 19 data-quality checks, revision history, logged adjustments, metric definitions, reset |
| **Vistara AI Analyst** | Gemini-powered analyst that answers only from Python tool results and stages confirmation-gated actions |

## 2. Problem statement

CampusFest 2025 finished with **2,050 verified unique external attendees [A]** against a revised goal of **2,200 [A]** after **₹2,74,000 [A]** of net marketing spend. The task: from the position the team was in on 15 March, set an ambitious but defensible target, choose where to invest the remaining **₹1,10,425 [A]**, and run the campaign with a dashboard, management tool and AI copilot that respond to changing data.

## 3. Strategic thesis

> **Optimise for verified unique external attendees — people who actually walk through the gates — not impressions, reach or registrations.**

On 15 March the constraint was conversion and efficiency, not awareness:
- **734 [A]** identified people with no registration and no recorded opt-out, plus **176 [A]** interested/waitlisted registrations, were unconverted.
- Historically, Paid Social + Creator Partners took **55.5% [A]** of final spend for **25.1% of all attendees** (515 of 2,050) and **26.8% of campaign-attributed attendees** (515 of 1,925), with ~40% of their confirmed registrants not attending [A]. *(Wording correction: the brief described 25.1% as the share of "attributed" attendees; it is the share of all attendees.)* This is first-touch, observational evidence — not proof of causal incrementality.

## 4. Chosen challenge and city

**Challenge A — Attendee Growth**: the workbook contains verified gate check-ins, so the North Star can be measured directly.

**New Delhi (Delhi-NCR)** — *planning rationale, not a dataset fact*: a dense inter-college circuit (DU North and South Campus, DTU, NSUT, IIIT-D, Jamia) connected by the Delhi Metro makes travel cheap and lets student societies distribute passes peer-to-peer. The dataset contains no college field, so the campus network is a hypothesis validated by the Campus Takeover pilot (§13).

## 5. Dataset

`data/original/Attendee Dataset.xlsx` (SHA-256 stored at ingestion and re-verified on every Data & Audit load). Sheets: Read me, Field guide, Event, Targets, Campaigns, Daily Marketing, People, Interest and Engagement, Registrations, Registration History, Check-ins. History 15 Jan – 20 Apr 2025, all timestamps `+05:30`. Two target plans: **launch plan** (effective 15 Jan: ₹2,40,000 budget, 1,800 visitor goal) and **revised plan** (effective 15 Mar 09:00: ₹3,00,000, 2,200 visitors, 3,200 registrations, 3,600 identified).

## 6. Data cleaning and validation

The workbook is ingested once into read-only `source_*` tables; edits never touch them. Rules follow the workbook's own guidance and were **re-verified with an independent pandas script** (no app code) before being encoded as tests:

| Table | Raw | Clean | Rule |
|---|---:|---:|---|
| Daily Marketing | 483 | **481** | Deduplicate `activity_id` (import retries); keep 4 negative vendor-credit rows |
| People | 3,685 | **3,625 external** | `person_type='external'`; excludes 40 internal, 10 staff, 10 test |
| Registrations | 2,840 | **2,800** | Registrations of external people only |
| Registration History | 5,911 | **5,907** | Deduplicate `history_id`; latest `(effective_at, history_id)` strictly before next-day 00:00 IST |
| Final confirmations | 2,540 | **2,500** | External registrations whose latest status is `confirmed` |
| Check-ins | 3,390 | **3,370** | Deduplicate `event_id` |
| Verified admissions | — | **3,250** | `result='admitted'` AND `verification='verified'` AND external |
| Unique verified attendees | — | **2,050** | `COUNT(DISTINCT person_id)` across both days |

Further checks (all pass, see Data & Audit page): Day 1 **1,430** unique (1,905 admissions — re-entries), Day 2 **1,345**, both days **725** → 1,430 + 1,345 − 725 = 2,050. **125** attendees have no registration (walk-ins) and no first-touch campaign; the other **1,925** were all confirmed registrants. Snapshot isolation: a date means end of that day IST; nothing dated later is visible (no check-ins exist before 16 Mar, so pre-event attendance is 0, not "unknown → 2,050"). Timezone handling uses ISO strings compared against `YYYY-MM-DD+1T00:00:00+05:30`.

**Discrepancies traced:** an earlier ad-hoc count gave 3,270 verified admissions because it skipped `event_id` de-duplication; 3,250 is correct. On 15 Mar, **133** identified people had opted out; 97 of them were unregistered (831 − 97 = 734 eligible).

## 7. Historical performance [A] (20 Apr 2025, first-touch attribution)

| Campaign | Spend | Identified | Regs | Confirmed | Attended | Show-up | CPA |
|---|---:|---:|---:|---:|---:|---:|---:|
| C05 Student Referrals | ₹19,000 | 410 | 350 | 320 | 275 | 85.9% | **₹69** |
| C06 Organic Search | ₹14,000 | 290 | 250 | 225 | 195 | 86.7% | **₹72** |
| C04 College Partnerships | ₹31,000 | 500 | 450 | 420 | 385 | **91.7%** | **₹81** |
| C07 Community Groups | ₹16,000 | 250 | 200 | 185 | 165 | 89.2% | ₹97 |
| C01 Campus Ambassadors | ₹42,000 | 600 | 520 | 480 | 390 | 81.2% | ₹108 |
| C02 Paid Social | ₹93,000 | 960 | 680 | 580 | 340 | 58.6% | ₹274 |
| C03 Creator Partners | ₹59,000 | 490 | 350 | 290 | 175 | 60.3% | ₹337 |
| **Total** | **₹2,74,000** | 3,500* | 2,800 | 2,500 | 1,925 + 125 walk-ins | **77.0%** | **₹133.66** |

\*Identified people with a first-touch campaign. Show-up = attended ÷ confirmed (walk-ins excluded). Overall show-up = 1,925 ÷ 2,500 = 77.0%; blended CPA = 2,74,000 ÷ 2,050 = ₹133.66.

**15 March snapshot [A]:** 2,393 identified · 1,562 registrations (1,279 confirmed, 128 interested, 48 waitlisted, 107 cancelled) · 831 unregistered, 734 eligible · spend ₹1,89,575 · remaining ₹1,10,425 of ₹3,00,000. Spend by channel to 15 Mar: C01 30,100 · C02 67,200 · C03 42,700 · C04 17,325 · C05 13,650 · C06 9,800 · C07 8,800.

## 8. Attendance calculations (reproducible)

Base case [P]:
```
Retained confirmed         1,279 × 0.95               = 1,215.05
Interested/waitlisted recovered                       =    90
Existing unregistered      400 × 0.85                 =   340
New BAU leads              1,200 × 0.70 × 0.85        =   714
New bet leads              450 × 0.70 × 0.90          =   283.5
Confirmations C                                       = 2,642.55
Attendees A = min(2,600, 2,642.55 × 0.85 + 75)        = 2,321.17 → 2,321
```
No-new-bets [P]: recovered 50, existing 300, bet leads 0, show-up 0.80 → C = 2,234.05 → 2,234.05 × 0.80 + 75 = **1,862**.
Stretch [P]: recovered 120, existing 480, bet leads 700, show-up 0.90 → C = 2,898.05 → 2,898.05 × 0.90 + 75 = 2,683.25 uncapped → **2,600** capped.

Acquisition layer [P]: reach → identified at 5% (24,000 → 1,200 BAU; +9,000 → +450 base; +14,000 → +700 stretch); identified → registration 70%. Cumulative registrations = 1,562 + existing converted + 70% × new leads: 2,702 / 3,117 / 3,372. Recovered interested/waitlisted are already registered and are not added again. Reach figures assume deduplicated pools and need campus inventory validation — they are not measured populations.

Uplift: base +459 vs no-bets; +13.2% (2,321 ÷ 2,050 − 1) and +26.8% (2,600 ÷ 2,050 − 1) vs historical.

Capacity [P]: 2,600 unique and 1,800 distinct visitors/day are planning assumptions. Feasible stretch split: 1,750 Day 1 + 1,750 Day 2 − 900 repeat = 2,600. The simulator warns when the historical Day-1 share (69.8%) would exceed the daily cap (stretch: ~1,814).

## 9. Mathematical model

```
C = C0·r_retain + C_recovered + R_existing·r_conf,existing + N_bau·r_reg·r_conf,bau + N_bets·r_reg·r_conf,bets
A = min(K_cap, C·r_show + W)
Committed spend = spent_to_date + BAU + bets;   headroom = budget − committed
Blended CPA = committed ÷ A;   bets incremental CPA = bets budget ÷ (A − A_no_bets)
```
The cohorts are disjoint, so nothing is counted twice. Before the festival the base case is **linked to the live portfolio**: it starts from the no-new-bets parameters and adds each *active* bet's modelled levers (show-up pp, recovered, existing unregistered, new leads). Pausing or stopping a bet removes its levers; new campaigns can declare levers. **No spend-to-volume elasticity** is assumed — changing a budget changes cost and feasibility only.

## 10. Five strategic bets [P]

| # | Initiative | Lever (sequential attribution) | +Attendees | Budget | Marginal CPA | Owner · timeline |
|---|---|---|---:|---:|---:|---|
| 1 | ShowUp Engine — T−48h itinerary, Metro route, 1-click reconfirm | +5 pp show-up × 2,643 C | 132 | ₹9,000 | ₹68 | Nisha Rao · T−14 → event |
| 2 | Last-Mile Conversion Lab — consent-checked segmented nudges + form fixes | (100 × 0.85 + 40) × 0.80 | 100 | ₹8,000 | ₹80 | Arjun Verma · T−28 → T−3 |
| 3 | Campus Takeover Network — society captains, group passes, verified-visit rewards | 250 × 0.70 × 0.90 × 0.80 | 126 | ₹22,000 | ₹175 | Meera Iyer · T−28 → T−3 |
| 4 | SquadPass — friend invites rewarded only on verified check-in | 150 × 0.70 × 0.90 × 0.80 | 76 | ₹13,000 | ₹171 | Dev Malhotra · T−21 → event |
| 5 | Intent Capture — capped high-intent search, ₹2,000 tranche first | 50 × 0.70 × 0.90 × 0.80 | 25 | ≤ ₹8,000 | ₹320 | Arjun Verma · T−21 pilot |
| | **Total** | 132.1 + 100 + 126 + 75.6 + 25.2 = 458.9 | **459** | **₹60,000** | **₹131** | |

Bets #2–#5 are valued at the 80% baseline show-up; only #1 is credited with the +5 pp across all confirmations, so contributions sum exactly to the 2,321 − 1,862 gap. Marginal CPA = budget ÷ rounded contribution.

**Decisions:** double down on #1–#3 (₹39,000 → +358); scale #4 only after referral ID de-duplication; release ₹2,000 of #5 first (its ₹320 projected CPA sits in the *change* band) and stop above ₹350, moving the remaining ₹6,000 to #1/#3 and re-forecasting; reject broad Paid Social (₹274, 58.6% show-up), creator sponsorships (₹337, 60.3%) and celebrity marketing.

## 11. Weighted prioritisation

`Score = 0.35·Impact + 0.25·Efficiency + 0.20·Confidence + 0.10·Speed + 0.10·Feasibility` (each 1–5, 5 = favourable; structured planning judgements, not measurements).

| Bet | I | E | C | S | F | Score |
|---|---|---|---|---|---|---:|
| ShowUp Engine | 5 | 5 | 3 | 5 | 4 | 4.50 |
| Conversion Lab | 4 | 5 | 4 | 5 | 5 | 4.45 |
| Campus Takeover | 5 | 3 | 4 | 3 | 4 | 4.00 |
| SquadPass | 3 | 4 | 4 | 4 | 4 | 3.65 |
| Intent Capture | 2 | 2 | 3 | 4 | 4 | 2.60 |

Scores are editable per campaign and recomputed live.

## 12. Budget allocation [A]+[P]

₹1,89,575 spent [A] + ₹50,000 BAU continuation on efficient historical channels [P] + ₹60,000 bets [P] = ₹2,99,575 committed; **₹425 reserve** — deliberately thin, flagged as an execution risk (alert in the Command Center). Base blended CPA = 2,99,575 ÷ 2,321 = **₹129**. Keep separate: historical CPA (₹134), projected marginal CPA per bet, bets' incremental CPA (₹131) and blended CPA (₹129). After the festival the forward plan no longer applies and is not added on top of actual spend.

## 13. Experimentation framework

Hypothesis → test → leading indicator → evidence gate → decision → corrective action. Leading indicators are proxies (e.g. reconfirmation lift is not attendance lift; projected incremental CPA uses experimentally estimated incremental registrations × stated downstream rates until attendance is observed). Historical first-touch CPA is for hypotheses only. Cadence: T−28 baseline, launch #2/#3 · T−21 review, start #4 and #5 pilot · T−14 reallocate, launch #1 · T−7 forecast, reconfirms, day split · T−2 itinerary and arrival ops · event days: verified entries vs 1,800/day · post-event: validate lift and CPA.

## 14. Decision thresholds

| Experiment | Min evidence | Scale (incl. =) | Change | Stop |
|---|---|---|---|---|
| ShowUp holdout — reconfirm lift | ≥100 per arm | ≥ +8 pp | +3 to < 8 pp | < +3 pp |
| Conversion Lab A/B — 7-day conversion | ≥100 per arm | ≥ 20% | 10% to < 20% | < 10% |
| Campus Takeover — incremental CPA | ≥5 campuses | ≤ ₹180 | > ₹180 to ₹250 | > ₹250 |
| SquadPass — incremental CPA | ≥100 per arm | ≤ ₹180 | > ₹180 to ₹250 | > ₹250 |
| Intent Capture — incremental CPA | ≥30 attributed regs | ≤ ₹200 | > ₹200 to ₹350 | > ₹350 |

Scale includes the boundary; Change excludes the scale boundary and includes the stop boundary. Below the sample gate the decision is *Continue testing (insufficient evidence)*. A CPA observation ≤ 0 (no positive incremental conversions) is *not calculable* and never scales. These are operational rules, not significance tests. Every boundary is covered by tests.

## 15. System architecture

```
Browser (index.html + app.js + Chart.js, vendored)          ── same origin ──┐
FastAPI app (app/main.py)                                                      │
 ├─ routes/analytics.py   overview, campaigns, trends, diagnosis, alerts, data-quality, workspace
 ├─ routes/workspace.py   campaigns CRUD, adjustments, constraints, simulator, scenarios, tasks, experiments, audit, reset
 ├─ routes/ai.py          chat, history, actions confirm/reject, AI status, definitions
 ├─ services/             snapshots (as-of isolation) · analytics · simulation · diagnostics · alerts · quality · prioritization · team · ingestion
 └─ ai/                   llm.py (Gemini + scripted adapters) · copilot.py (tool loop) · tools.py (18 tools) · actions.py (staging/confirm) · prompts.py
SQLAlchemy → SQLite (default) / PostgreSQL via DATABASE_URL
```
Rule: **Python calculates, Gemini interprets, the user authorises, the database persists.**

## 16. Database design

*Immutable source tables:* `source_metadata` (checksum, ingestion audit), `source_dictionary`, `source_targets`, `source_campaigns`, `source_daily_marketing`, `source_people`, `source_interactions`, `source_registrations`, `source_registration_history`, `source_checkins`.
*Mutable workspace tables:* `workspaces` (snapshot date, mode, **revision**, active scenario), `campaign_records` (budgets, status, owners, scores, modelled levers), `spend_adjustments` (logged spend and funnel corrections), `constraint_overrides`, `scenario_configs`, `tasks`, `experiments`, `action_requests` (staged AI actions with revision), `chat_messages`, `audit_log`. Every write bumps the revision and writes an audit entry. Additive column migrations run at start-up so older databases keep working.

## 17. API overview

| Method | Path | Notes |
|---|---|---|
| GET | `/health`, `/api/ai/status`, `/api/definitions` | status, AI availability, metric definitions |
| GET/POST | `/api/snapshot` | read / change snapshot date and live/baseline mode |
| GET | `/api/overview`, `/api/campaigns[/{id}]`, `/api/trends`, `/api/diagnosis`, `/api/alerts` | `?as_of=YYYY-MM-DD&mode=live|baseline` |
| GET | `/api/data-quality`, `/api/workspace`, `/api/audit`, `/api/team` | provenance, revision, history |
| POST/PATCH/DELETE | `/api/campaigns` | create, edit (budget, status, owner, scores, levers), archive |
| GET/POST/DELETE | `/api/adjustments` | logged spend/funnel corrections |
| GET/PATCH | `/api/constraints` | budget, goals, capacity caps |
| POST | `/api/simulate`, `/api/scenarios/apply`; GET `/api/scenarios/compare` | projections and saved scenarios |
| GET/POST/PATCH/DELETE | `/api/tasks` | with overdue/upcoming flags |
| GET/PATCH | `/api/experiments` | observations, status, notes, gate decision |
| POST | `/api/chat`; GET/DELETE `/api/chat/history` | AI Analyst |
| GET | `/api/actions`; POST `/api/actions/{id}/confirm|reject` | confirmation gate |
| POST | `/api/reset` | restore the seeded workspace |

All writes are rejected with 409 in Baseline mode. Interactive docs: `/docs`.

## 18. AI Analyst architecture

`copilot.chat_with_copilot` builds a context line (snapshot date, mode, revision, active scenario, any pending action), loads the last 12 messages (with a note of which tools grounded each earlier answer, for follow-ups) and runs up to 8 model ↔ tool rounds. Tools (all deterministic Python on the live workspace, each returning `source_type`, `snapshot_date`, `workspace_revision`):

`get_overview · get_metric_definition · check_data_availability · compare_campaigns · get_trends · diagnose_performance · get_alerts · get_constraints · calculate · simulate_scenario · compare_scenarios · evaluate_initiative · recommend_allocation · get_tasks · get_experiments · create_task* · update_task* · update_campaign*` (*staging only).

Honest uncertainty: `check_data_availability` refuses topics the workbook cannot answer (colleges/universities, ticket revenue, demographics, causal lift, venue limits, weather, satisfaction, sponsorship) and otherwise searches the workbook's field guide. Unknown tools and bad arguments are returned to the model as errors, never hidden. Rate limits (429), auth errors and network failures return a clear status instead of a 500, and failed turns are not saved to history.

The model sits behind a small adapter (`ai/llm.py`): `GeminiAdapter` (google-genai, function calling, automatic calling disabled) and `ScriptedAdapter` used by tests. **Without `GEMINI_API_KEY`, the panel says the Analyst is offline and no answers are simulated**; every other feature keeps working.

## 19. Confirmation-gated actions

`create_task`, `update_task` and `update_campaign` validate inputs (owner resolution — "Arjun" → Arjun Verma, campaign by ID or name, ISO dates, allowed statuses, non-negative budgets) and write an `action_requests` row tied to the current workspace revision. The UI shows title, owner, campaign, deadline and priority (or before → after values) with **Confirm & save / Cancel**. Confirm: rejected in Baseline mode; **idempotent** (a second confirm creates nothing); **stale** if the revision changed since staging (409, marked expired). Cancel leaves the database and revision untouched.

## 20. Technologies used

Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2, SQLite (with PostgreSQL `DATABASE_URL` support), openpyxl, `google-genai` (Gemini `gemini-2.5-flash` via Google AI Studio free tier), Uvicorn, pytest, httpx; vanilla HTML/CSS/JavaScript with **Chart.js 4.4.6 vendored** in `app/static/vendor/` (MIT licence included, no CDN). The 3-slide deck was exported via `pptxgenjs` and LibreOffice to PDF. Hosted on **Google Cloud Run** (`https://vistara.cloud.run/`), **Vercel** (`https://vistara-campusfest.vercel.app`), and **GitHub** (`https://github.com/Kritvi0208/Vistara`). No paid services are required.

**Implementation & verification:** All application modules — Excel ingestion, IST snapshot isolation, analytics, cohort simulator, data-quality checks, alerts, UI, Gemini tool orchestration, and the 54-test suite — were custom-built and verified directly against the original workbook.

## 21. Local installation

```bash
cd vistara
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # optionally add GEMINI_API_KEY
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000. The first start ingests the workbook (a few seconds) into `data/vistara.db`.

## 22. Environment configuration

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | blank | Google AI Studio key. Blank → AI Analyst offline (clearly shown) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Any function-calling Gemini model on your key |
| `DATABASE_URL` | `sqlite:///data/vistara.db` | e.g. `postgresql+psycopg://…` (install `psycopg[binary]`) |
| `CORS_ORIGINS` | blank | Extra origins allowed to call the API; the bundled UI is same-origin |

Blank values fall back to defaults. `.env` and `.env.local` are git-ignored and excluded from the submission bundle.

## 23. Testing

```bash
python -m pytest -q
```
Result at submission: **54 passed** (3 files: `test_vistara_core.py`, `test_vistara_product.py`, `test_ai_workflow.py`). Coverage includes: ingestion counts and checksum; snapshot isolation; every baseline KPI and campaign CPA; scenario outputs (1,862 / 2,321 / 2,600 / 2,683), per-bet contributions and marginal CPAs; budget shortfall, capacity and pool warnings; portfolio changes flowing into projections; custom scenario persistence; campaign, task, constraint and adjustment persistence and validation; Baseline read-only; post-event budget plan; experiment gates at exact boundaries (incl. insufficient evidence and not-calculable); alerts; reset; branding and secret hygiene; and the AI workflow — offline honesty, tool grounding, follow-up history, staging, confirm, idempotent re-confirm, reject, stale revision, baseline block, error handling, Gemini response parsing.

The AI tests replace only the language model with `tests/scripted_model.py`, which chooses real tools and writes replies solely from their outputs. Browser QA was run with Playwright/Chrome at 1600 px, 900 px and 390 px (every section, campaign edit + reload, simulator + apply + reload, task create, experiment gate, reset, full chat workflow, baseline mode): no console errors, no failed API calls, no horizontal overflow.

## 24. Deployment

- **Primary Live Production Deployment (Google Cloud Run):** **https://vistara.cloud.run/** — containerized via [`Dockerfile`](Dockerfile) (`uvicorn app.main:app --host 0.0.0.0 --port 8000`) with `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-2.5-flash` configured in Cloud Run environment variables.
- **Live Serverless Mirror (Vercel):** **https://vistara-campusfest.vercel.app** — configured via [`vercel.json`](vercel.json) using Vercel's native FastAPI runner (`app/main.py`). Without an external `DATABASE_URL`, serverless/container SQLite resets on cold restarts; attach a persistent volume or set `DATABASE_URL` to hosted PostgreSQL with `psycopg[binary]` for permanent cross-restart persistence.
- **Render Blueprint:** [`render.yaml`](render.yaml) is also included (health check `/health`).

## 25. Demonstration workflow

With a Gemini key configured, open the AI Analyst (the empty chat lists these prompts):
1. *How is the attendee funnel looking right now?* → `get_overview` (2,393 / 1,562 / 1,279 at 15 Mar).
2. *Where is the biggest bottleneck, and what is the evidence?* → `diagnose_performance`.
3. *Why does that matter for attendance — how much could it be worth?* → follow-up resolved from history; simulator runs.
4. *Compare the no-new-bets, base and stretch scenarios.* → `compare_scenarios` (1,862 / 2,321 / 2,600).
5. *We have 734 eligible unregistered people. What should we prioritize?* → `evaluate_initiative` (Conversion Lab: +100 for ₹8,000, ₹80/attendee, consent caveat).
6. *Create a task for Arjun to investigate this, due 18 March, high priority.* → staged card.
7. Press **Confirm & save**.
8. Open **Execution** — the task appears tagged *AI-confirmed*.
9. Command Center task counts, the campaign's task links and **Data & Audit → Revision history** update.
10. *Which colleges do our attendees come from?* → "the dataset cannot answer this".

Also try: edit a campaign budget or log a spend/registration correction (Campaigns → Log data), stop a bet and watch the base projection drop, switch to Baseline mode, move the snapshot to 20 Apr, then **Reset to baseline**.

## 26. Data sources and assumptions

| Item | Type |
|---|---|
| All historical counts, spend, statuses, check-ins, targets | [A] supplied synthetic workbook |
| Shares, CPAs, show-up rates, day overlap | [D] |
| New Delhi choice and campus list | [P] planning rationale |
| Reach pools, 5% reach→identified, 70% registration, 85–90% confirmation, 80/85/90% show-up, 75 walk-ins, 95% retention | [P] |
| 2,600 unique / 1,800 daily capacity | [P] unverified venue assumption |
| Bet levers, budgets, owners, timelines, scores, thresholds, sample gates | [P] |
| Vistara AI Analyst outputs | Grounded in Python tool results |

No external research, campus population statistics, past experiments or user interviews were used or are implied.

## 27. Known limitations

- The data is synthetic and contains no college, ticket revenue, demographic or venue fields, so those questions cannot be answered.
- Campaign comparisons are first-touch and observational; true incrementality needs the planned experiments.
- Projections assume fixed conversion rates and no spend elasticity; partial funding is not modelled as partial volume.
- Logged funnel adjustments are aggregate corrections, not person-level records, so they don't change person-level pools (e.g. eligible unregistered).
- The AI Analyst is verified both by automated deterministic tool tests (54/54 passing) and live against Gemini 2.5 Flash on the deployed Vercel app; Google AI Studio free-tier rate limits (5 RPM) can interrupt rapid consecutive turns, and the UI surfaces this clearly.
- Single-workspace design with no authentication — suitable for a demo, not multi-user production.
- Free-tier Gemini rate limits can interrupt long conversations; the UI reports this clearly.

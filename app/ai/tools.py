"""Deterministic Python tools exposed to the Vistara AI Analyst.

Each tool reads the live workspace at the active snapshot and returns provenance
(`source_type`, `snapshot_date`, `workspace_revision`). Mutating tools only stage
ActionRequests that the user must confirm in the UI.
"""
import re
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from app.ai.actions import stage_action_request
from app.models import CampaignRecord, ExperimentItem, SourceDictionary, TaskItem
from app.schemas import SimulationRequest
from app.services.alerts import compute_alerts
from app.services.analytics import compute_campaigns, compute_overview, compute_trends
from app.services.diagnostics import compute_diagnostics
from app.services.prioritization import evaluate_experiment_gate
from app.services.simulation import compare_scenarios as _compare_scenarios
from app.services.simulation import run_simulation
from app.services.snapshots import get_workspace
from app.services.team import TEAM, resolve_owner

METRIC_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "unique_verified_external_attendees": {
        "formula": "COUNT(DISTINCT person_id) in Check-ins where person is external, result='admitted', verification='verified', occurred before next-day 00:00 IST",
        "unit": "people",
        "notes": "Each visitor counted once across both festival days. Final value 2,050 incl. 125 unregistered walk-ins.",
    },
    "verified_admissions": {
        "formula": "COUNT(*) of verified admitted external check-in events (deduplicated by event_id)",
        "unit": "admission events",
        "notes": "3,250 events for 2,050 people — re-entries and two-day visitors create multiple events per person.",
    },
    "confirmed_registrations": {
        "formula": "Registrations of external people whose latest Registration History status before the cutoff is 'confirmed'",
        "unit": "registrations",
        "notes": "Status changes update the same registration; they are not new people.",
    },
    "show_up_rate": {
        "formula": "(unique verified attendees − walk-ins) ÷ confirmed registrations × 100",
        "unit": "%",
        "notes": "Only observable once the festival starts (12 Apr 2025). Final: 1,925 ÷ 2,500 = 77.0%.",
    },
    "cost_per_attendee": {
        "formula": "net marketing spend ÷ unique verified external attendees",
        "unit": "INR per attendee",
        "notes": "Campaign CPA uses first-touch attribution (observational). Null before the event.",
    },
    "unregistered_eligible_people": {
        "formula": "identified external people without a registration − those with an opted_out event before the cutoff",
        "unit": "people",
        "notes": "No recorded opt-out is not blanket permission for every channel.",
    },
    "reported_reach": {
        "formula": "Platform-reported daily reach (non-additive)",
        "unit": "platform reach events",
        "notes": "Summing reach across days does NOT give unique people.",
    },
    "marginal_cpa": {
        "formula": "initiative budget ÷ modelled incremental attendees (projection)",
        "unit": "INR per incremental attendee",
        "notes": "Planning estimate, not an observed result; differs from historical CPA and blended CPA.",
    },
    "blended_cpa": {
        "formula": "total committed spend ÷ projected unique attendees",
        "unit": "INR per attendee",
        "notes": "Base case: ₹2,99,575 ÷ 2,321 ≈ ₹129.",
    },
}

UNAVAILABLE_TOPICS = {
    "university / college of attendees": ["university", "college name", "which college", "campus breakdown", "institution"],
    "ticket price / ticket revenue / orders": ["ticket", "revenue", "price", "pricing", "sales", "paid entry"],
    "demographics (age, gender, year of study, city of residence)": ["age", "gender", "demograph", "year of study", "income", "residence", "lives"],
    "causal lift / true incrementality of historical campaigns": ["causal", "incrementality", "would have come anyway", "counterfactual", "true lift"],
    "physical venue limits (fire code, occupancy, layout)": ["fire", "occupancy", "venue size", "seating", "square feet"],
    "weather, competing events, transport disruptions": ["weather", "rain", "competing", "competitor", "metro strike", "traffic"],
    "sponsorship cash and sponsor pipeline (Challenge B data)": ["sponsor"],
    "attendee satisfaction / NPS / feedback": ["satisfaction", "nps", "feedback", "rating", "enjoy"],
}

STATUS_VALUES = ("active", "planned", "paused", "scaled", "stopped")


def _today_plus(snap: str, days: int) -> str:
    return (datetime.strptime(snap, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")


class CopilotToolset:
    def __init__(self, db: Session, conversation_id: str, default_as_of: Optional[str] = None):
        self.db = db
        self.conversation_id = conversation_id
        self.ws = get_workspace(db)
        self.default_as_of = default_as_of or self.ws.snapshot_date
        self.staged_actions: List[Dict[str, Any]] = []

    def tool_functions(self) -> List[Callable]:
        return [
            self.get_overview, self.get_metric_definition, self.check_data_availability, self.compare_campaigns,
            self.get_trends, self.diagnose_performance, self.get_alerts, self.get_constraints, self.calculate,
            self.simulate_scenario, self.compare_scenarios, self.evaluate_initiative, self.recommend_allocation,
            self.get_tasks, self.get_experiments, self.create_task, self.update_task, self.update_campaign,
        ]

    # ------------------------------------------------------------------ helpers
    def _meta(self, source_type: str, as_of: Optional[str] = None) -> Dict[str, Any]:
        ws = get_workspace(self.db)
        return {
            "status": "ok",
            "snapshot_date": as_of or self.default_as_of,
            "workspace_mode": ws.mode,
            "workspace_revision": ws.revision,
            "source_type": source_type,
        }

    def _snap(self, as_of: Optional[str]) -> str:
        if as_of and re.match(r"^\d{4}-\d{2}-\d{2}$", as_of):
            return as_of
        return self.default_as_of

    def _resolve_campaign(self, ref: Optional[str]) -> Optional[CampaignRecord]:
        if not ref:
            return None
        q = ref.strip().lower()
        rows = self.db.query(CampaignRecord).filter(CampaignRecord.is_archived.is_(False)).all()
        for c in rows:
            if q == c.campaign_id.lower() or q == c.campaign_name.lower():
                return c
        hits = [c for c in rows if q in c.campaign_name.lower()]
        return hits[0] if len(hits) == 1 else None

    def _stage(self, action_type: str, summary: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        req = stage_action_request(self.db, self.conversation_id, action_type, summary, payload)
        info = {
            "action_id": req.id,
            "action_type": action_type,
            "summary": summary,
            "payload": payload,
            "status": "pending",
            "workspace_revision": req.workspace_revision,
        }
        self.staged_actions.append(info)
        return {**self._meta("assumption"), "staged_for_confirmation": True,
                "note": "Not saved yet. The user must press Confirm in the chat panel.", **info}

    # ------------------------------------------------------------------ read tools
    def get_overview(self, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Full funnel KPIs (identified, registrations, confirmed, attendees, show-up), targets, spend, remaining budget and task summary at the snapshot."""
        snap = self._snap(as_of)
        ov = compute_overview(self.db, as_of_date=snap)
        return {**self._meta(ov["evidence"]["source_type"], snap), "event": ov["event"], "targets": ov["targets"],
                "kpis": ov["kpis"], "budget_plan": ov["budget_plan"], "execution_summary": ov["execution_summary"],
                "rules": ov["evidence"]["rules"]}

    def get_metric_definition(self, metric: str) -> Dict[str, Any]:
        """Exact formula and caveats for a metric (e.g. show_up_rate, cost_per_attendee, marginal_cpa, verified_admissions)."""
        key = metric.strip().lower().replace(" ", "_").replace("-", "_")
        for k, v in METRIC_DEFINITIONS.items():
            if k in key or key in k:
                return {**self._meta("definition"), "metric": k, "definition": v}
        return {**self._meta("insufficient_data"), "metric": metric, "available_definitions": list(METRIC_DEFINITIONS),
                "note": "No definition for this metric. Call check_data_availability if the user asks for data that may not exist."}

    def check_data_availability(self, topic: str) -> Dict[str, Any]:
        """Check whether the supplied dataset can answer a question about a topic (e.g. 'attendee universities', 'ticket revenue'). Use before answering anything not obviously in the data."""
        t = topic.lower()
        for label, keys in UNAVAILABLE_TOPICS.items():
            if any(k in t for k in keys):
                return {**self._meta("insufficient_data"), "topic": topic, "available": False, "missing": label,
                        "explanation": f"The CampusFest workbook has no field for {label}.",
                        "what_exists": self._dataset_tables()}
        words = [w for w in re.findall(r"[a-z_]{4,}", t)]
        hits = []
        for d in self.db.query(SourceDictionary).filter(SourceDictionary.section == "field_guide").all():
            blob = f"{d.field} {d.meaning}".lower()
            if any(w in blob for w in words):
                hits.append({"table": d.source_table, "field": d.field, "meaning": d.meaning[:140]})
        return {**self._meta("definition"), "topic": topic, "available": bool(hits),
                "matching_fields": hits[:12], "what_exists": self._dataset_tables(),
                "note": "Matches are keyword-based on the workbook field guide; confirm the field truly answers the question."}

    def _dataset_tables(self) -> List[str]:
        return ["Targets", "Campaigns", "Daily Marketing (spend, impressions, clicks, sessions, registration starts)",
                "People (external/internal, first touch campaign)", "Interest and Engagement (incl. opt-outs)",
                "Registrations", "Registration History (status over time)", "Check-ins (verified admissions)"]

    def compare_campaigns(self, campaign_ids: Optional[List[str]] = None, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Campaign-level spend, funnel counts, conversion rates, CPA and efficiency label vs blended benchmark. campaign_ids may be IDs (C02, B01) or names."""
        snap = self._snap(as_of)
        camps = compute_campaigns(self.db, as_of_date=snap)
        if campaign_ids:
            wanted = {x.strip().upper() for x in campaign_ids}
            sel = [c for c in camps if c["campaign_id"].upper() in wanted or c["campaign_name"].upper() in wanted]
            camps = sel or camps
        slim = [{
            "campaign_id": c["campaign_id"], "campaign_name": c["campaign_name"], "kind": c["record_kind"],
            "status": c["status"], "owner": c["owner_name"], "planned_budget_inr": c["planned_budget_inr"],
            "weighted_score": c["weighted_score"], "expected_incremental_attendees": c["expected_incremental_attendees"],
            "actuals": c["actuals"], "efficiency": c.get("efficiency"),
        } for c in camps]
        adjusted = any(c["actuals"]["source_type"] == "user_adjusted_actual" for c in camps)
        return {**self._meta("user_adjusted_actual" if adjusted else "baseline_actual", snap), "campaigns": slim,
                "limitations": ["First-touch attribution shows association, not causal incrementality.",
                                "Growth bets (B01–B05) have no historical actuals; their numbers are plans."]}

    def get_trends(self, granularity: str = "week", campaign_id: Optional[str] = None,
                   start_date: Optional[str] = None, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Daily or weekly series of spend, identified people, registrations and admissions, plus 7/14-day registration velocity."""
        snap = self._snap(as_of)
        tr = compute_trends(self.db, as_of_date=snap, start_date=start_date,
                            granularity=granularity if granularity in ("day", "week") else "week", campaign_id=campaign_id)
        series = tr["series"][-16:] if granularity == "week" else tr["series"][-21:]
        return {**self._meta("baseline_actual", snap), "velocity": tr["velocity"], "series_tail": series,
                "note": "Series truncated to the most recent periods."}

    def diagnose_performance(self, campaign_id: Optional[str] = None, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Bottleneck diagnosis: spend concentration, underperforming channels, unconverted pools, no-shows/pacing, overdue tasks, experiment gates."""
        snap = self._snap(as_of)
        d = compute_diagnostics(self.db, as_of_date=snap, campaign_id=campaign_id)
        return {**self._meta("baseline_actual", snap), "findings": d["findings"],
                "experiment_gates": [{k: g[k] for k in ("id", "name", "decision_code", "observed_value", "sample_requirement")} for g in d["experiment_gates"]],
                "limitations": d["limitations"]}

    def get_alerts(self, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Operational alerts: budget reserve, overdue/upcoming tasks, experiment gates, forecast vs goal, capacity and consent warnings."""
        snap = self._snap(as_of)
        a = compute_alerts(self.db, as_of_date=snap)
        return {**self._meta("mixed", snap), "alerts": a["alerts"]}

    def get_constraints(self, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Budget ceiling, goals, capacity caps (unique and daily), BAU budget and current budget plan."""
        snap = self._snap(as_of)
        ov = compute_overview(self.db, as_of_date=snap)
        return {**self._meta(ov["evidence"]["source_type"], snap), "targets": ov["targets"], "budget_plan": ov["budget_plan"],
                "spent_inr": ov["kpis"]["net_spend_inr"], "budget_remaining_inr": ov["kpis"]["budget_remaining_inr"]}

    def calculate(self, operation: str, operands: List[float]) -> Dict[str, Any]:
        """Deterministic arithmetic: add, subtract, multiply, divide, ratio, pct, pct_change ([old,new]), weighted_avg ([v1,w1,v2,w2..])."""
        op = operation.strip().lower()
        try:
            vals = [float(x) for x in operands or []]
        except (TypeError, ValueError):
            return {"status": "error", "error": "Operands must be numbers"}
        if not vals:
            return {"status": "error", "error": "No operands supplied"}
        if op == "add":
            res = sum(vals)
        elif op == "subtract":
            res = vals[0] - sum(vals[1:])
        elif op == "multiply":
            res = 1.0
            for x in vals:
                res *= x
        elif op in ("divide", "ratio", "pct"):
            if len(vals) < 2 or vals[1] == 0:
                return {"status": "error", "error": "Division requires two operands and a non-zero divisor"}
            res = vals[0] / vals[1] * (100.0 if op == "pct" else 1.0)
        elif op == "pct_change":
            if len(vals) < 2 or vals[0] == 0:
                return {"status": "error", "error": "pct_change requires [old, new] with old != 0"}
            res = (vals[1] - vals[0]) / vals[0] * 100.0
        elif op == "weighted_avg":
            if len(vals) % 2:
                return {"status": "error", "error": "weighted_avg requires [v1, w1, v2, w2, ...]"}
            den = sum(vals[i + 1] for i in range(0, len(vals), 2))
            if den == 0:
                return {"status": "error", "error": "Sum of weights cannot be 0"}
            res = sum(vals[i] * vals[i + 1] for i in range(0, len(vals), 2)) / den
        else:
            return {"status": "error", "error": f"Unsupported operation '{operation}'"}
        return {**self._meta("derived"), "operation": op, "operands": vals, "result": round(res, 6)}

    def simulate_scenario(
        self,
        preset: Optional[str] = None,
        show_up_rate: Optional[float] = None,
        existing_retain_rate: Optional[float] = None,
        recovered_confirmations: Optional[int] = None,
        existing_unreg_converted: Optional[int] = None,
        new_bau_people: Optional[int] = None,
        new_bets_people: Optional[int] = None,
        new_reg_rate: Optional[float] = None,
        walk_ins: Optional[int] = None,
        capacity_cap: Optional[int] = None,
        daily_cap: Optional[int] = None,
        total_budget_override_inr: Optional[int] = None,
        bau_budget_inr: Optional[int] = None,
        bets_budget_inr: Optional[int] = None,
        as_of: Optional[str] = None,
    ) -> Dict[str, Any]:
        """What-if projection (does not save). preset: no_new_bets | base | stretch | custom. Rates are fractions (0.85 = 85%). Returns attendees, budget headroom, capacity flags, per-bet contributions, warnings."""
        snap = self._snap(as_of)
        try:
            req = SimulationRequest(
                preset=preset if preset in ("no_new_bets", "base", "stretch", "custom") else None,
                show_up_rate=show_up_rate, existing_retain_rate=existing_retain_rate,
                recovered_confirmations=recovered_confirmations, existing_unreg_converted=existing_unreg_converted,
                new_bau_people=new_bau_people, new_bets_people=new_bets_people, new_reg_rate=new_reg_rate,
                walk_ins=walk_ins, capacity_cap=capacity_cap, daily_cap=daily_cap,
                total_budget_override_inr=total_budget_override_inr, bau_budget_inr=bau_budget_inr,
                bets_budget_inr=bets_budget_inr, as_of=snap,
            )
        except Exception as exc:
            return {"status": "error", "error": f"Invalid simulation input: {exc}"}
        out = run_simulation(self.db, req)
        return {**self._meta("projection", snap), "scenario": out["scenario_label"], "inputs": out["inputs"],
                "funnel": out["funnel"], "results": out["results"], "bet_breakdown": out["bet_breakdown"],
                "warnings": out["warnings"], "limitations": out["limitations"]}

    def compare_scenarios(self, presets: Optional[List[str]] = None, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Side-by-side projections for presets (default: no_new_bets, base, stretch): attendees, budget headroom, blended CPA, capacity flags."""
        snap = self._snap(as_of)
        out = _compare_scenarios(self.db, presets or ["no_new_bets", "base", "stretch"], as_of=snap)
        return {**self._meta("projection", snap), "scenarios": out["scenarios"]}

    def evaluate_initiative(self, campaign: str, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Evaluate one bet/campaign (ID or name, e.g. 'B02' or 'Conversion Lab'): plan, modelled contribution, marginal CPA, target pool, experiment gate, risks, linked tasks."""
        snap = self._snap(as_of)
        c = self._resolve_campaign(campaign)
        if not c:
            return {"status": "error", "error": f"No unique campaign matches '{campaign}'.",
                    "options": [f"{r.campaign_id} {r.campaign_name}" for r in self.db.query(CampaignRecord).all()]}
        sim = run_simulation(self.db, SimulationRequest(preset="base", as_of=snap))
        row = next((b for b in sim["bet_breakdown"] if b["campaign_id"] == c.campaign_id), None)
        camp = next((x for x in compute_campaigns(self.db, as_of_date=snap) if x["campaign_id"] == c.campaign_id), None)
        ov = compute_overview(self.db, as_of_date=snap)["kpis"]
        exps = [evaluate_experiment_gate(e) for e in self.db.query(ExperimentItem).filter(ExperimentItem.campaign_id == c.campaign_id)]
        tasks = self.db.query(TaskItem).filter(TaskItem.campaign_id == c.campaign_id).all()
        pool = None
        if (c.lever_recovered or 0) or (c.lever_existing_unreg or 0):
            pool = {
                "eligible_unregistered": ov["unregistered_eligible_people"],
                "opted_out_external": ov["opted_out_external_people"],
                "interested": ov["interested_registrations"],
                "waitlisted": ov["waitlisted_registrations"],
                "consent_note": "No recorded opt-out is not permission for every channel; interested/waitlisted contacts also need eligibility checks; cap at 2 touches/week.",
            }
        return {
            **self._meta("projection", snap),
            "campaign": {"id": c.campaign_id, "name": c.campaign_name, "kind": c.record_kind, "status": c.status,
                         "owner": c.owner_name, "budget_inr": c.planned_budget_inr, "mechanism": c.mechanism,
                         "objective": c.objective, "target_audience": c.target_audience, "weighted_score": camp["weighted_score"] if camp else None,
                         "scores": camp["scores"] if camp else None},
            "modelled": row,
            "historical_actuals": camp["actuals"] if camp and c.record_kind == "historical_channel" else None,
            "target_pool": pool,
            "experiments": [{k: g[k] for k in ("id", "name", "hypothesis", "decision_code", "decision_label", "scale_threshold",
                                                "stop_threshold", "metric_unit", "sample_requirement", "biggest_risk", "corrective_action")} for g in exps],
            "tasks": [{"id": t.id, "title": t.title, "owner": t.owner_name, "due": t.due_date, "status": t.status} for t in tasks],
            "portfolio_context": {"base_projection": sim["results"]["projected_unique_attendees"],
                                  "no_new_bets": sim["results"]["no_new_bets_reference"],
                                  "budget_headroom_inr": sim["results"]["budget_headroom_inr"]},
        }

    def recommend_allocation(self, available_budget_inr: int, as_of: Optional[str] = None) -> Dict[str, Any]:
        """Fund active growth bets in weighted-score order within an available budget; returns funded/partial/deferred and modelled attendees."""
        snap = self._snap(as_of)
        camps = compute_campaigns(self.db, as_of_date=snap)
        sim = run_simulation(self.db, SimulationRequest(preset="base", as_of=snap))
        contrib = {b["campaign_id"]: b for b in sim["bet_breakdown"]}
        bets = sorted([c for c in camps if c["record_kind"] in ("growth_bet", "custom_campaign") and c["status"] not in ("stopped", "archived")],
                      key=lambda x: x["weighted_score"], reverse=True)
        remaining = max(0, int(available_budget_inr))
        plan = []
        for b in bets:
            want = b["planned_budget_inr"]
            alloc = min(remaining, want)
            remaining -= alloc
            m = contrib.get(b["campaign_id"], {})
            plan.append({"campaign_id": b["campaign_id"], "campaign_name": b["campaign_name"], "weighted_score": b["weighted_score"],
                         "requested_inr": want, "allocated_inr": alloc,
                         "funding": "full" if alloc == want else ("partial" if alloc else "deferred"),
                         "modelled_attendees_if_fully_funded": m.get("modelled_incremental_attendees"),
                         "marginal_cpa_inr": m.get("marginal_cpa_inr")})
        return {**self._meta("projection", snap), "available_budget_inr": available_budget_inr,
                "unallocated_inr": remaining, "plan": plan,
                "caveat": "Partial funding does not scale modelled attendees linearly; treat partially funded bets as pilots."}

    def get_tasks(self, campaign_id: Optional[str] = None, owner: Optional[str] = None, status: Optional[str] = None) -> Dict[str, Any]:
        """List execution tasks (optionally by campaign, owner name or status) with overdue/upcoming flags relative to the snapshot."""
        q = self.db.query(TaskItem)
        if campaign_id:
            q = q.filter(TaskItem.campaign_id == campaign_id.upper())
        if owner:
            o = resolve_owner(owner)
            if o:
                q = q.filter(TaskItem.owner_id == o[0])
        if status:
            q = q.filter(TaskItem.status == status)
        snap = self.default_as_of
        rows = q.order_by(TaskItem.due_date.asc()).all()
        return {**self._meta("user_adjusted_actual"), "tasks": [{
            "id": t.id, "title": t.title, "campaign_id": t.campaign_id, "owner": t.owner_name, "due_date": t.due_date,
            "priority": t.priority, "status": t.status, "source": t.source,
            "overdue": t.status != "done" and t.due_date < snap,
        } for t in rows]}

    def get_experiments(self, campaign_id: Optional[str] = None) -> Dict[str, Any]:
        """Experiments with thresholds, sample gates and the evaluated decision (scale / change / stop / insufficient evidence / not calculable)."""
        q = self.db.query(ExperimentItem)
        if campaign_id:
            q = q.filter(ExperimentItem.campaign_id == campaign_id.upper())
        return {**self._meta("user_adjusted_actual"), "experiments": [evaluate_experiment_gate(e) for e in q.order_by(ExperimentItem.id)],
                "rules": "Scale includes equality; Change excludes the scale boundary and includes the stop boundary; below the sample gate -> insufficient evidence. Operational rules, not significance tests."}

    # ------------------------------------------------------------------ staged (confirmation-gated) tools
    def create_task(self, title: str, owner: str, due_date: Optional[str] = None, priority: str = "high",
                    campaign: Optional[str] = None, description: str = "") -> Dict[str, Any]:
        """Stage a new task for user confirmation (NOT saved until the user presses Confirm). owner: team member name or first name (e.g. 'Arjun'). campaign: ID or name. due_date YYYY-MM-DD (default snapshot + 3 days)."""
        o = resolve_owner(owner)
        if not o:
            return {"status": "error", "error": f"Unknown or ambiguous owner '{owner}'.", "team": list(TEAM.values())}
        cid = "GENERAL"
        cname = "General"
        if campaign:
            c = self._resolve_campaign(campaign)
            if not c:
                return {"status": "error", "error": f"No unique campaign matches '{campaign}'."}
            cid, cname = c.campaign_id, c.campaign_name
        due = due_date or _today_plus(self.default_as_of, 3)
        try:
            datetime.strptime(due, "%Y-%m-%d")
        except ValueError:
            return {"status": "error", "error": f"due_date '{due}' must be YYYY-MM-DD"}
        prio = priority if priority in ("low", "medium", "high", "critical") else "medium"
        if not title or len(title.strip()) < 3:
            return {"status": "error", "error": "Task title is required"}
        payload = {"title": title.strip()[:200], "description": (description or "")[:2000], "campaign_id": cid,
                   "campaign_name": cname, "owner_id": o[0], "owner_name": o[1], "due_date": due, "priority": prio}
        summary = f"Create task “{payload['title']}” — owner {o[1]}, campaign {cid} ({cname}), due {due}, priority {prio}."
        return self._stage("create_task", summary, payload)

    def update_task(self, task_id: int, status: Optional[str] = None, owner: Optional[str] = None,
                    due_date: Optional[str] = None, priority: Optional[str] = None) -> Dict[str, Any]:
        """Stage a change to an existing task (status todo/in_progress/blocked/done, owner, due date, priority). Requires user confirmation."""
        t = self.db.query(TaskItem).filter(TaskItem.id == int(task_id)).first()
        if not t:
            return {"status": "error", "error": f"Task {task_id} not found"}
        patch: Dict[str, Any] = {}
        if status in ("todo", "in_progress", "blocked", "done"):
            patch["status"] = status
        if owner:
            o = resolve_owner(owner)
            if not o:
                return {"status": "error", "error": f"Unknown owner '{owner}'", "team": list(TEAM.values())}
            patch["owner_id"], patch["owner_name"] = o
        if due_date:
            try:
                datetime.strptime(due_date, "%Y-%m-%d")
            except ValueError:
                return {"status": "error", "error": "due_date must be YYYY-MM-DD"}
            patch["due_date"] = due_date
        if priority in ("low", "medium", "high", "critical"):
            patch["priority"] = priority
        if not patch:
            return {"status": "error", "error": "Nothing to change"}
        summary = f"Update task #{t.id} “{t.title}”: " + ", ".join(f"{k}={v}" for k, v in patch.items() if k != "owner_id")
        return self._stage("update_task", summary, {"task_id": t.id, "patch": patch})

    def update_campaign(self, campaign: str, planned_budget_inr: Optional[int] = None, status: Optional[str] = None,
                        owner: Optional[str] = None, notes: Optional[str] = None, reason: str = "AI Analyst recommendation") -> Dict[str, Any]:
        """Stage a campaign change (budget, status active/planned/paused/scaled/stopped, owner, notes). Requires user confirmation."""
        c = self._resolve_campaign(campaign)
        if not c:
            return {"status": "error", "error": f"No unique campaign matches '{campaign}'."}
        patch: Dict[str, Any] = {}
        if planned_budget_inr is not None:
            if int(planned_budget_inr) < 0:
                return {"status": "error", "error": "Budget cannot be negative"}
            patch["planned_budget_inr"] = int(planned_budget_inr)
        if status is not None:
            if status not in STATUS_VALUES:
                return {"status": "error", "error": f"status must be one of {STATUS_VALUES}"}
            patch["status"] = status
        if owner:
            o = resolve_owner(owner)
            if not o:
                return {"status": "error", "error": f"Unknown owner '{owner}'", "team": list(TEAM.values())}
            patch["owner_id"], patch["owner_name"] = o
        if notes:
            patch["notes"] = notes[:2000]
        if not patch:
            return {"status": "error", "error": "Nothing to change"}
        before = {k: getattr(c, k) for k in patch}
        summary = (f"Update {c.campaign_id} {c.campaign_name}: "
                   + ", ".join(f"{k} {before[k]} → {v}" for k, v in patch.items() if k != "owner_id") + f". Reason: {reason}")
        return self._stage("update_campaign", summary, {"campaign_id": c.campaign_id, "patch": patch, "before": before, "reason": reason})

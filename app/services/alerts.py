"""Operational alerts for the Vistara Command Center."""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import ExperimentItem, TaskItem
from app.schemas import SimulationRequest
from app.services.analytics import compute_overview
from app.services.prioritization import evaluate_experiment_gate
from app.services.simulation import run_simulation


def compute_alerts(db: Session, as_of_date: Optional[str] = None, mode: Optional[str] = None) -> Dict[str, Any]:
    ov = compute_overview(db, as_of_date=as_of_date, mode=mode)
    snap = ov["snapshot_date"]
    k, t, bp = ov["kpis"], ov["targets"], ov["budget_plan"]
    alerts: List[Dict[str, Any]] = []

    def add(level, area, title, detail, source="baseline_actual", link=None):
        alerts.append({"level": level, "area": area, "title": title, "detail": detail, "source_type": source, "link": link})

    reserve = bp["unallocated_reserve_inr"]
    if reserve < 0:
        add("critical", "Budget", f"Plan over budget by ₹{abs(reserve):,}",
            f"Spent ₹{bp['already_spent_inr']:,} + BAU ₹{bp['bau_continuation_budget_inr']:,} + bets ₹{bp['growth_bets_budget_inr']:,} "
            f"exceeds the ₹{t['marketing_budget_inr']:,} budget.", "projection", "campaigns")
    elif reserve < 5000:
        add("warning", "Budget", f"Thin reserve: ₹{reserve:,} unallocated",
            "Any overspend needs reallocation from a lower-ranked bet (e.g. Intent Capture's unreleased ₹6,000).",
            "projection", "campaigns")

    tasks = db.query(TaskItem).all()
    overdue = [x for x in tasks if x.status != "done" and x.due_date < snap]
    if overdue:
        add("warning", "Execution", f"{len(overdue)} overdue task{'s' if len(overdue) > 1 else ''}",
            "; ".join(f"{x.title} ({x.owner_name}, due {x.due_date})" for x in overdue[:3]),
            "user_adjusted_actual", "execution")
    horizon = (datetime.strptime(snap, "%Y-%m-%d") + timedelta(days=3)).strftime("%Y-%m-%d")
    soon = [x for x in tasks if x.status != "done" and snap <= x.due_date <= horizon]
    if soon:
        add("info", "Execution", f"{len(soon)} task{'s' if len(soon) > 1 else ''} due in the next 3 days",
            "; ".join(f"{x.title} (due {x.due_date})" for x in soon[:3]), "user_adjusted_actual", "execution")

    for e in db.query(ExperimentItem).all():
        g = evaluate_experiment_gate(e)
        if g["decision_code"] == "stop":
            add("critical", "Experiments", f"{e.name}: stop expansion",
                f"Observed {g['observed_value']} {e.metric_unit} breaches the stop threshold. {e.corrective_action}",
                "user_adjusted_actual", "execution")
        elif g["decision_code"] == "scale":
            add("success", "Experiments", f"{e.name}: scale gate met",
                f"Observed {g['observed_value']} {e.metric_unit} meets the scale threshold ({e.scale_threshold}).",
                "user_adjusted_actual", "execution")
        elif g["decision_code"] == "not_calculable":
            add("warning", "Experiments", f"{e.name}: incremental CPA not calculable",
                "No positive incremental conversions yet — do not scale.", "user_adjusted_actual", "execution")

    if not ov["event"]["has_started"]:
        sim = run_simulation(db, SimulationRequest(as_of=snap))
        r = sim["results"]
        gap = r["projected_unique_attendees"] - t["unique_external_visitors_goal"]
        add("info" if gap >= 0 else "warning", "Forecast",
            f"Active scenario projects {r['projected_unique_attendees']:,} attendees ({'+' if gap >= 0 else ''}{gap:,} vs {t['unique_external_visitors_goal']:,} goal)",
            f"Scenario: {sim['scenario_label']}. Projection, not an actual.", "projection", "simulator")
        for w in sim["warnings"]:
            if w["code"] in ("capacity_cap", "daily_cap", "unreg_pool", "recovery_pool"):
                add("warning", "Capacity" if "cap" in w["code"] else "Consent", w["message"].split(";")[0], w["message"],
                    "projection", "simulator")
        reg_gap = t["registration_goal"] - k["external_registrations"]
        if reg_gap > 0:
            add("info", "Funnel", f"{reg_gap:,} registrations short of the {t['registration_goal']:,} goal",
                f"{k['external_registrations']:,} external registrations as of {snap}.", ov["evidence"]["source_type"], "overview")
    else:
        gap = k["unique_verified_external_attendees"] - t["unique_external_visitors_goal"]
        add("warning" if gap < 0 else "success", "Outcome",
            f"{k['unique_verified_external_attendees']:,} verified unique attendees ({gap:+,} vs {t['unique_external_visitors_goal']:,} goal)",
            f"Show-up of confirmed registrants: {k['confirmed_to_attended_pct']}%.", ov["evidence"]["source_type"], "overview")

    order = {"critical": 0, "warning": 1, "info": 2, "success": 3}
    alerts.sort(key=lambda a: order.get(a["level"], 9))
    return {"snapshot_date": snap, "workspace_revision": ov["workspace_revision"], "alerts": alerts}

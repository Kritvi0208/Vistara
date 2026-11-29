from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import ExperimentItem, TaskItem
from app.services.analytics import compute_campaigns, compute_overview, compute_trends
from app.services.prioritization import evaluate_experiment_gate


def compute_diagnostics(
    db: Session,
    as_of_date: Optional[str] = None,
    mode: Optional[str] = None,
    campaign_id: Optional[str] = None,
) -> Dict[str, Any]:
    overview = compute_overview(db, as_of_date=as_of_date, mode=mode)
    campaigns = compute_campaigns(db, as_of_date=as_of_date, mode=mode)
    trends = compute_trends(db, as_of_date=as_of_date, mode=mode, granularity="day", campaign_id=campaign_id)

    kpis = overview["kpis"]
    targets = overview["targets"]
    snap_date = overview["snapshot_date"]
    event_started = overview["event"]["has_started"]

    hist_channels = [c for c in campaigns if c["record_kind"] == "historical_channel"]
    if campaign_id:
        hist_channels = [c for c in hist_channels if c["campaign_id"] == campaign_id]

    findings: List[Dict[str, Any]] = []

    # 1. Spend vs Efficiency Concentration (Paid Social + Creator Partners)
    total_spend = kpis["net_spend_inr"] or 1
    paid_channels = [c for c in hist_channels if c["campaign_id"] in ("C02", "C03")]
    if paid_channels:
        paid_spend = sum(c["actuals"]["spend_inr"] for c in paid_channels)
        paid_regs = sum(c["actuals"]["registrations"] for c in paid_channels)
        paid_share = round(paid_spend / total_spend * 100, 1)
        paid_att = sum(c["actuals"]["verified_attendees"] for c in paid_channels)
        attributed = kpis["unique_verified_external_attendees"] - kpis["walkin_attendees"]
        reg_share = round(paid_regs / max(kpis["external_registrations"], 1) * 100, 1)
        findings.append({
            "id": "DIAG-PAID-CONCENTRATION",
            "severity": "high",
            "title": f"Paid Social & Creator Partners consume {paid_share}% of net spend",
            "evidence": (
                f"As of {snap_date}, C02 + C03 account for ₹{paid_spend:,} ({paid_share}% of ₹{total_spend:,} spend) "
                f"and {paid_regs:,} registrations ({reg_share}% of external registrations)."
                + (
                    f" Post-event they account for {paid_att:,} verified attendees — {round(paid_att / max(kpis['unique_verified_external_attendees'], 1) * 100, 1)}% of all "
                    f"{kpis['unique_verified_external_attendees']:,} and {round(paid_att / max(attributed, 1) * 100, 1)}% of the {attributed:,} campaign-attributed — "
                    f"at ₹{round(paid_spend / max(paid_att, 1)):,}/attendee vs ₹69–81 on Student Referrals, Organic Search and College Partnerships."
                    if event_started else ""
                )
            ),
            "candidate_explanation": "Broad social/creator clicks convert weakly through registration and show lower commitment; observational only (not causal incrementality proof).",
            "recommended_action": "Cap broad Paid Social/Creator spend and shift remaining budget to high-intent recovery and campus partnerships.",
            "source_type": "baseline_actual" if not kpis["spend_adjustment_inr"] else "user_adjusted_actual",
        })

    # 1b. Relative efficiency (observational) across channels with spend
    under = [c for c in hist_channels if c.get("efficiency", {}).get("label") == "underperforming"]
    eff = [c for c in hist_channels if c.get("efficiency", {}).get("label") == "efficient"]
    if under:
        m = under[0]["efficiency"]["metric"].replace("_inr", "").replace("_", " ")
        findings.append({
            "id": "DIAG-UNDERPERFORMERS",
            "severity": "high",
            "title": f"{len(under)} channel(s) at ≥1.5× the blended {m}",
            "evidence": "; ".join(
                f"{c['campaign_name']} ₹{c['efficiency']['value']:,.0f} ({c['efficiency']['ratio_to_blended']}× blended ₹{c['efficiency']['blended_benchmark']:,.0f})"
                for c in under
            ) + (". Most efficient: " + ", ".join(f"{c['campaign_name']} ({c['efficiency']['ratio_to_blended']}×)" for c in eff) if eff else ""),
            "candidate_explanation": "Lower-intent audiences and weaker commitment after registration (hypothesis; first-touch attribution is observational).",
            "recommended_action": "Pause or cap the underperformers and route marginal budget to bets with tested, lower marginal CPA.",
            "source_type": "baseline_actual" if not kpis["spend_adjustment_inr"] else "user_adjusted_actual",
        })

    # 2. Recoverable Unregistered + Unconfirmed Pool
    unreg_elig = kpis["unregistered_eligible_people"]
    recover_pool = kpis["interested_registrations"] + kpis["waitlisted_registrations"]
    if unreg_elig > 0 or recover_pool > 0:
        findings.append({
            "id": "DIAG-CONVERSION-LEAK",
            "severity": "high",
            "title": f"{unreg_elig:,} eligible unregistered leads + {recover_pool:,} unconfirmed registrations",
            "evidence": (
                f"Out of {kpis['identified_external_people']:,} identified external people, {kpis['unregistered_external_people']:,} have not registered "
                f"({unreg_elig:,} without opt-out, excluding {kpis['opted_out_external_people']:,} opted-out). "
                f"Among registrations, {kpis['interested_registrations']:,} are 'interested' and {kpis['waitlisted_registrations']:,} are 'waitlisted'."
            ),
            "candidate_explanation": "Registration form friction, unanswered programme questions, or missing urgency may stall mid-funnel leads (cause not directly logged).",
            "recommended_action": "Activate Last-Mile Conversion Lab (B02) targeting only non-opted-out leads with a 2-touch cap.",
            "source_type": "baseline_actual",
        })

    # 3. Attendance / No-Show Bottleneck (if event started) or Pacing Alert (if pre-event)
    if event_started:
        conf_att_pct = kpis["confirmed_to_attended_pct"]
        noshows = kpis["confirmed_registrations"] - (kpis["unique_verified_external_attendees"] - kpis["walkin_attendees"])
        findings.append({
            "id": "DIAG-CONFIRMED-NOSHOWS",
            "severity": "critical" if noshows > 300 else "medium",
            "title": f"{noshows:,} confirmed registrants did not check in ({conf_att_pct}% show-up)",
            "evidence": (
                f"Of {kpis['confirmed_registrations']:,} final confirmed external registrants, "
                f"{kpis['unique_verified_external_attendees'] - kpis['walkin_attendees']:,} attended ({conf_att_pct}%), "
                f"while {kpis['walkin_attendees']:,} attendees were unattributed walk-ins. Total verified unique attendees: "
                f"{kpis['unique_verified_external_attendees']:,} vs target {targets['unique_external_visitors_goal']:,}."
            ),
            "candidate_explanation": "Low-commitment digital channels (C02 58.6%, C03 60.3% show-up) drove disproportionate no-shows compared to C04 College Partnerships (91.7%).",
            "recommended_action": "Prioritise ShowUp Engine (B01) T-48h reconfirmation & arrival planning for future cycles.",
            "source_type": "baseline_actual",
        })
    else:
        reg_gap = targets["registration_goal"] - kpis["external_registrations"]
        vel = trends["velocity"]["last_7d_avg_regs_per_day"]
        findings.append({
            "id": "DIAG-PRE-EVENT-PACING",
            "severity": "medium" if reg_gap > 0 else "low",
            "title": f"Registration gap of {max(reg_gap, 0):,} vs revised goal ({targets['registration_goal']:,})",
            "evidence": (
                f"As of {snap_date}, external registrations are {kpis['external_registrations']:,} against {targets['registration_goal']:,} "
                f"(7-day pace: {vel}/day). Approved remaining budget is ₹{kpis['budget_remaining_inr']:,} "
                f"under {targets['target_version']}."
            ),
            "candidate_explanation": "Attendance cannot be observed before 12 April 2025; current pacing relies on mid-funnel conversion and high-intent campus channels.",
            "recommended_action": "Lock ₹50,000 BAU continuation on efficient channels (C04/C05/C01) and deploy ₹60,000 across the 5 growth bets.",
            "source_type": overview["evidence"]["source_type"],
        })

    # 4. Execution & Experiment Gates
    exps = db.query(ExperimentItem).all()
    exp_decisions = [evaluate_experiment_gate(e) for e in exps]
    overdue_tasks = [t for t in db.query(TaskItem).all() if t.status != "done" and t.due_date < snap_date]
    if overdue_tasks:
        findings.append({
            "id": "DIAG-OVERDUE-TASKS",
            "severity": "medium",
            "title": f"{len(overdue_tasks)} execution task(s) overdue as of {snap_date}",
            "evidence": "; ".join(f"{t.title} (due {t.due_date}, owner {t.owner_name})" for t in overdue_tasks[:3]),
            "candidate_explanation": "Unresolved operational tasks delay mid-funnel recovery before key pre-event milestones.",
            "recommended_action": "Reassign or expedite overdue tasks in the Execution Centre.",
            "source_type": "user_adjusted_actual",
        })

    return {
        "snapshot_date": snap_date,
        "workspace_revision": overview["workspace_revision"],
        "findings": findings,
        "experiment_gates": exp_decisions,
        "limitations": [
            "Historical channel comparisons are observational associations, not randomized causal incrementality measurements.",
            "University identity, ticket revenue, and physical venue fire-code occupancy limits are not present in the source workbook.",
        ],
    }

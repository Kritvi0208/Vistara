from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import SourceInteraction, TaskItem
from app.services.prioritization import compute_weighted_score
from app.services.snapshots import SnapshotBundle, build_snapshot_bundle


def _safe_div(num: float, den: float) -> Optional[float]:
    if den is None or den == 0:
        return None
    return round(num / den, 4)


def _safe_pct(num: float, den: float) -> Optional[float]:
    if den is None or den == 0:
        return None
    return round((num / den) * 100.0, 2)


def compute_overview(
    db: Session,
    as_of_date: Optional[str] = None,
    mode: Optional[str] = None,
) -> Dict[str, Any]:
    b = build_snapshot_bundle(db, as_of_date=as_of_date, mode=mode)

    dm_spend = sum(r.marketing_spend_inr for r in b.daily_marketing)
    adj_spend = sum(a.delta_spend_inr for a in b.spend_adjustments)
    total_spend = dm_spend + adj_spend

    impressions = sum(r.impressions for r in b.daily_marketing) + sum(a.delta_impressions for a in b.spend_adjustments)
    clicks = sum(r.clicks for r in b.daily_marketing) + sum(a.delta_clicks for a in b.spend_adjustments)
    sessions = sum(r.landing_page_sessions for r in b.daily_marketing)
    reg_starts = sum(r.registration_starts for r in b.daily_marketing)

    adj_identified = sum(a.delta_identified or 0 for a in b.spend_adjustments)
    adj_regs = sum(a.delta_registrations or 0 for a in b.spend_adjustments)
    adj_conf = sum(a.delta_confirmed or 0 for a in b.spend_adjustments)
    adj_att = sum(a.delta_attendees or 0 for a in b.spend_adjustments)
    has_funnel_adj = any((adj_identified, adj_regs, adj_conf, adj_att))

    ext_people_cnt = len(b.external_people) + adj_identified
    reg_cnt = len(b.registrations) + adj_regs
    reg_person_ids = {r.person_id for r in b.registrations.values()}
    unreg_people_ids = set(b.external_people.keys()) - reg_person_ids
    unreg_eligible_ids = unreg_people_ids - b.opted_out_people

    status_counts = Counter(b.latest_reg_status.values())
    confirmed_cnt = status_counts.get("confirmed", 0) + adj_conf
    interested_cnt = status_counts.get("interested", 0)
    waitlisted_cnt = status_counts.get("waitlisted", 0)
    cancelled_cnt = status_counts.get("cancelled", 0)

    unique_attendees = len(b.verified_unique_attendees) + adj_att
    total_admissions = len(b.verified_admitted_checkins)
    walkin_cnt = len(b.walkin_attendees)

    # Festival status wrt snapshot date
    event_has_started = b.as_of_date >= "2025-04-12"
    event_has_ended = b.as_of_date >= "2025-04-13"

    # Day 1 / Day 2 split when available
    day1_ppl = {
        c.person_id for c in b.verified_admitted_checkins if c.occurred_at.startswith("2025-04-12")
    }
    day2_ppl = {
        c.person_id for c in b.verified_admitted_checkins if c.occurred_at.startswith("2025-04-13")
    }

    # Active planned budgets on growth bets
    growth_bets_budget = sum(
        c.planned_budget_inr for c in b.campaign_records if c.record_kind in ("growth_bet", "custom_campaign") and c.status != "stopped"
    )
    # The forward plan (BAU continuation + bets) only applies before the festival; afterwards it is
    # already contained in actual spend, so adding it again would double-count.
    planned_additional_budget = 0 if event_has_ended else b.bau_continuation_budget_inr + growth_bets_budget

    # Tasks summary
    tasks = db.query(TaskItem).all()
    open_tasks = [t for t in tasks if t.status != "done"]
    overdue_tasks = [t for t in open_tasks if t.due_date < b.as_of_date]

    spend_source = "user_adjusted_actual" if any(a.delta_spend_inr for a in b.spend_adjustments) else "baseline_actual"
    funnel_source = "user_adjusted_actual" if has_funnel_adj else "baseline_actual"
    constraint_source = "user_adjusted_actual" if b.has_user_constraint_override else "baseline_actual"

    return {
        "snapshot_date": b.as_of_date,
        "workspace_revision": b.workspace_revision,
        "mode": b.mode,
        "active_scenario": b.active_scenario,
        "event": {
            "name": b.metadata.get("event_name", "CampusFest 2025"),
            "city": "New Delhi",
            "dates": "12–13 April 2025",
            "has_started": event_has_started,
            "has_ended": event_has_ended,
            "workbook_checksum": b.metadata.get("workbook_checksum", ""),
        },
        "targets": {
            "target_version": b.target_version,
            "identified_external_people_goal": b.identified_people_goal,
            "registration_goal": b.registration_goal,
            "unique_external_visitors_goal": b.unique_visitors_goal,
            "marketing_budget_inr": b.total_budget_inr,
            "baseline_budget_inr": b.baseline_budget_inr,
            "unique_capacity_cap": b.unique_capacity_cap,
            "daily_capacity_cap": b.daily_capacity_cap,
            "source_type": constraint_source,
        },
        "kpis": {
            "net_spend_inr": total_spend,
            "baseline_spend_inr": dm_spend,
            "spend_adjustment_inr": adj_spend,
            "budget_remaining_inr": b.total_budget_inr - total_spend,
            "budget_utilization_pct": _safe_pct(total_spend, b.total_budget_inr),
            "spend_source_type": spend_source,
            "funnel_source_type": funnel_source,
            "funnel_adjustments": {
                "identified": adj_identified,
                "registrations": adj_regs,
                "confirmed": adj_conf,
                "attendees": adj_att,
            },
            "impressions": impressions,
            "clicks": clicks,
            "ctr_pct": _safe_pct(clicks, impressions),
            "landing_page_sessions": sessions,
            "registration_starts": reg_starts,
            "identified_external_people": ext_people_cnt,
            "external_registrations": reg_cnt,
            "confirmed_registrations": confirmed_cnt,
            "interested_registrations": interested_cnt,
            "waitlisted_registrations": waitlisted_cnt,
            "cancelled_registrations": cancelled_cnt,
            "opted_out_external_people": len(b.opted_out_people),
            "unregistered_external_people": len(unreg_people_ids),
            "unregistered_eligible_people": len(unreg_eligible_ids),
            "verified_admissions_total": total_admissions,
            "unique_verified_external_attendees": unique_attendees,
            "walkin_attendees": walkin_cnt,
            "day1_unique_attendees": len(day1_ppl),
            "day2_unique_attendees": len(day2_ppl),
            "repeat_both_days_attendees": len(day1_ppl & day2_ppl),
            "cost_per_identified_person_inr": round(total_spend / ext_people_cnt, 2) if ext_people_cnt else None,
            "cost_per_registration_inr": round(total_spend / reg_cnt, 2) if reg_cnt else None,
            "cost_per_confirmed_inr": round(total_spend / confirmed_cnt, 2) if confirmed_cnt else None,
            "cost_per_attendee_inr": round(total_spend / unique_attendees, 2) if unique_attendees else None,
            "identified_to_reg_pct": _safe_pct(reg_cnt, ext_people_cnt),
            "reg_to_confirmed_pct": _safe_pct(confirmed_cnt, reg_cnt),
            "confirmed_to_attended_pct": _safe_pct(unique_attendees - walkin_cnt, confirmed_cnt) if event_has_started else None,
            "target_gap_attendees": (unique_attendees - b.unique_visitors_goal) if event_has_started else None,
            "target_progress_pct": _safe_pct(unique_attendees, b.unique_visitors_goal) if event_has_started else None,
            "target_gap_registrations": reg_cnt - b.registration_goal,
            "target_gap_identified": ext_people_cnt - b.identified_people_goal,
        },
        "budget_plan": {
            "already_spent_inr": total_spend,
            "bau_continuation_budget_inr": 0 if event_has_ended else b.bau_continuation_budget_inr,
            "growth_bets_budget_inr": 0 if event_has_ended else growth_bets_budget,
            "plan_applies": not event_has_ended,
            "total_planned_commitment_inr": total_spend + planned_additional_budget,
            "unallocated_reserve_inr": b.total_budget_inr - (total_spend + planned_additional_budget),
        },
        "execution_summary": {
            "total_tasks": len(tasks),
            "open_tasks": len(open_tasks),
            "overdue_tasks": len(overdue_tasks),
            "completed_tasks": len(tasks) - len(open_tasks),
        },
        "evidence": {
            "source_type": "user_adjusted_actual" if (b.has_user_spend_adjustment or b.has_user_constraint_override) else "baseline_actual",
            "tables": ["Targets", "Campaigns", "Daily Marketing", "People", "Interest and Engagement", "Registrations", "Registration History", "Check-ins"],
            "rules": [
                "Deduplicated by stable ID",
                "Filtered to person_type = 'external'",
                "Latest registration status resolved strictly before next day 00:00 IST",
                "Verified admissions only (result='admitted' AND verification='verified')",
                "Confirmed-to-attended rate excludes unattributed walk-ins from numerator",
            ],
        },
    }


def compute_campaigns(
    db: Session,
    as_of_date: Optional[str] = None,
    mode: Optional[str] = None,
) -> List[Dict[str, Any]]:
    b = build_snapshot_bundle(db, as_of_date=as_of_date, mode=mode)
    event_has_started = b.as_of_date >= "2025-04-12"

    # Pre-group daily marketing & adjustments by campaign_id
    dm_by_c = defaultdict(list)
    for r in b.daily_marketing:
        dm_by_c[r.campaign_id].append(r)

    adj_by_c = defaultdict(list)
    for a in b.spend_adjustments:
        adj_by_c[a.campaign_id].append(a)

    # Pre-group external people by first_campaign_id
    ppl_by_c = defaultdict(list)
    for p in b.external_people.values():
        if p.first_campaign_id:
            ppl_by_c[p.first_campaign_id].append(p)

    # Pre-group registrations by campaign_id
    regs_by_c = defaultdict(list)
    for r in b.registrations.values():
        regs_by_c[r.campaign_id].append(r)

    # Pre-group tasks by campaign_id
    tasks_by_c = defaultdict(list)
    for t in db.query(TaskItem).all():
        tasks_by_c[t.campaign_id].append(t)

    total_actual_spend = sum(r.marketing_spend_inr for r in b.daily_marketing) + sum(
        a.delta_spend_inr for a in b.spend_adjustments
    )
    total_attendees = len(b.verified_unique_attendees) + sum(a.delta_attendees or 0 for a in b.spend_adjustments)

    out: List[Dict[str, Any]] = []
    for c in b.campaign_records:
        cid = c.campaign_id
        dm_list = dm_by_c.get(cid, [])
        adj_list = adj_by_c.get(cid, [])

        base_spend = sum(r.marketing_spend_inr for r in dm_list)
        adj_spend = sum(a.delta_spend_inr for a in adj_list)
        spend = base_spend + adj_spend
        impr = sum(r.impressions for r in dm_list) + sum(a.delta_impressions for a in adj_list)
        clicks = sum(r.clicks for r in dm_list) + sum(a.delta_clicks for a in adj_list)
        sessions = sum(r.landing_page_sessions for r in dm_list)
        reg_starts = sum(r.registration_starts for r in dm_list)

        c_ppl = ppl_by_c.get(cid, [])
        c_regs = regs_by_c.get(cid, [])
        c_conf = [r for r in c_regs if b.latest_reg_status.get(r.registration_id) == "confirmed"]
        c_att_conf = [r for r in c_conf if r.person_id in b.verified_unique_attendees]
        c_att_all = [p for p in c_ppl if p.person_id in b.verified_unique_attendees]

        att_cnt = len(c_att_all) + sum(a.delta_attendees or 0 for a in adj_list)
        conf_cnt = len(c_conf) + sum(a.delta_confirmed or 0 for a in adj_list)
        reg_cnt = len(c_regs) + sum(a.delta_registrations or 0 for a in adj_list)
        ppl_cnt = len(c_ppl) + sum(a.delta_identified or 0 for a in adj_list)
        att_conf_cnt = len(c_att_conf) + sum(a.delta_attendees or 0 for a in adj_list)

        weighted_score = compute_weighted_score(
            c.score_impact, c.score_efficiency, c.score_confidence, c.score_speed, c.score_feasibility
        )
        c_tasks = tasks_by_c.get(cid, [])

        out.append({
            "campaign_id": cid,
            "campaign_name": c.campaign_name,
            "record_kind": c.record_kind,
            "channel": c.channel,
            "mechanism": c.mechanism,
            "target_audience": c.target_audience,
            "objective": c.objective,
            "owner_id": c.owner_id,
            "owner_name": c.owner_name,
            "status": c.status,
            "planned_budget_inr": c.planned_budget_inr,
            "planned_start_at": c.planned_start_at,
            "planned_end_at": c.planned_end_at,
            "weighted_score": weighted_score,
            "scores": {
                "impact": c.score_impact,
                "efficiency": c.score_efficiency,
                "confidence": c.score_confidence,
                "speed": c.score_speed,
                "feasibility": c.score_feasibility,
            },
            "expected_incremental_attendees": c.expected_incremental_attendees,
            "levers": {
                "show_up_pp": c.lever_show_up_pp or 0.0,
                "recovered": c.lever_recovered or 0,
                "existing_unreg": c.lever_existing_unreg or 0,
                "new_leads": c.lever_new_leads or 0,
            },
            "notes": c.notes,
            "actuals": {
                "source_type": "user_adjusted_actual" if adj_list else "baseline_actual",
                "spend_inr": spend,
                "baseline_spend_inr": base_spend,
                "spend_adjustment_inr": adj_spend,
                "spend_share_pct": _safe_pct(spend, total_actual_spend),
                "impressions": impr,
                "clicks": clicks,
                "ctr_pct": _safe_pct(clicks, impr),
                "landing_page_sessions": sessions,
                "registration_starts": reg_starts,
                "identified_people": ppl_cnt,
                "registrations": reg_cnt,
                "confirmed_registrations": conf_cnt,
                "verified_attendees": att_cnt if event_has_started else 0,
                "attendee_share_pct": _safe_pct(att_cnt, total_attendees) if event_has_started else None,
                "identified_to_reg_pct": _safe_pct(reg_cnt, ppl_cnt),
                "reg_to_confirmed_pct": _safe_pct(conf_cnt, reg_cnt),
                "confirmed_to_attended_pct": _safe_pct(att_conf_cnt, conf_cnt) if event_has_started else None,
                "cost_per_identified_inr": round(spend / ppl_cnt, 2) if ppl_cnt else None,
                "cost_per_registration_inr": round(spend / reg_cnt, 2) if reg_cnt else None,
                "cost_per_confirmed_inr": round(spend / conf_cnt, 2) if conf_cnt else None,
                "cost_per_attendee_inr": round(spend / att_cnt, 2) if (event_has_started and att_cnt) else None,
            },
            "task_counts": {
                "total": len(c_tasks),
                "open": len([t for t in c_tasks if t.status != "done"]),
                "overdue": len([t for t in c_tasks if t.status != "done" and t.due_date < b.as_of_date]),
            },
        })
    _flag_efficiency(out, event_has_started)
    return out


def _flag_efficiency(rows: List[Dict[str, Any]], event_has_started: bool) -> None:
    """Label observed efficiency relative to the spend-weighted blend of channels with actual spend.

    Post-event the yardstick is cost per verified attendee; pre-event it is cost per confirmed
    registration (attendance is not yet observable). Labels are observational, not causal.
    """
    metric = "cost_per_attendee_inr" if event_has_started else "cost_per_confirmed_inr"
    denom_key = "verified_attendees" if event_has_started else "confirmed_registrations"
    spenders = [r for r in rows if r["actuals"]["spend_inr"] > 0 and r["actuals"][denom_key] > 0]
    tot_spend = sum(r["actuals"]["spend_inr"] for r in spenders)
    tot_den = sum(r["actuals"][denom_key] for r in spenders)
    blended = (tot_spend / tot_den) if tot_den else None
    for r in rows:
        val = r["actuals"].get(metric)
        if blended is None or val is None:
            label = "no_observed_data" if r["actuals"]["spend_inr"] == 0 else "insufficient_data"
            ratio = None
        else:
            ratio = round(val / blended, 2)
            label = "efficient" if ratio <= 0.8 else ("underperforming" if ratio >= 1.5 else "in_line")
        r["efficiency"] = {
            "metric": metric,
            "value": val,
            "blended_benchmark": round(blended, 2) if blended else None,
            "ratio_to_blended": ratio,
            "label": label,
        }


def compute_campaign_detail(
    db: Session,
    campaign_id: str,
    as_of_date: Optional[str] = None,
    mode: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    all_camps = compute_campaigns(db, as_of_date=as_of_date, mode=mode)
    target = next((c for c in all_camps if c["campaign_id"] == campaign_id), None)
    if not target:
        return None
    b = build_snapshot_bundle(db, as_of_date=as_of_date, mode=mode)
    daily = [
        {
            "date": r.activity_date,
            "spend_inr": r.marketing_spend_inr,
            "impressions": r.impressions,
            "clicks": r.clicks,
            "sessions": r.landing_page_sessions,
            "registration_starts": r.registration_starts,
        }
        for r in sorted(
            [x for x in b.daily_marketing if x.campaign_id == campaign_id],
            key=lambda x: x.activity_date,
        )
    ]
    adjs = [
        {
            "id": a.id,
            "effective_date": a.effective_date,
            "delta_spend_inr": a.delta_spend_inr,
            "reason": a.reason,
            "origin": a.origin,
            "created_at": a.created_at,
        }
        for a in b.spend_adjustments
        if a.campaign_id == campaign_id
    ]
    tasks = [
        {
            "id": t.id,
            "title": t.title,
            "owner_name": t.owner_name,
            "due_date": t.due_date,
            "priority": t.priority,
            "status": t.status,
        }
        for t in db.query(TaskItem).filter(TaskItem.campaign_id == campaign_id).all()
    ]
    target["daily_series"] = daily
    target["spend_adjustments"] = adjs
    target["tasks"] = tasks
    return target


def compute_trends(
    db: Session,
    as_of_date: Optional[str] = None,
    mode: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    granularity: str = "day",
    campaign_id: Optional[str] = None,
) -> Dict[str, Any]:
    b = build_snapshot_bundle(db, as_of_date=as_of_date, mode=mode)
    s_date = start_date or "2025-01-15"
    e_date = min(end_date or b.as_of_date, b.as_of_date)

    # Build day map from s_date to e_date
    cur = datetime.strptime(s_date, "%Y-%m-%d")
    end_dt = datetime.strptime(e_date, "%Y-%m-%d")
    day_stats: Dict[str, Dict[str, int]] = {}
    while cur <= end_dt:
        ds = cur.strftime("%Y-%m-%d")
        day_stats[ds] = {
            "spend_inr": 0,
            "impressions": 0,
            "clicks": 0,
            "identified_people": 0,
            "registrations": 0,
            "verified_admissions": 0,
        }
        cur += timedelta(days=1)

    for r in b.daily_marketing:
        if campaign_id and r.campaign_id != campaign_id:
            continue
        if r.activity_date in day_stats:
            day_stats[r.activity_date]["spend_inr"] += r.marketing_spend_inr
            day_stats[r.activity_date]["impressions"] += r.impressions
            day_stats[r.activity_date]["clicks"] += r.clicks

    for a in b.spend_adjustments:
        if campaign_id and a.campaign_id != campaign_id:
            continue
        if a.effective_date in day_stats:
            day_stats[a.effective_date]["spend_inr"] += a.delta_spend_inr
            day_stats[a.effective_date]["impressions"] += a.delta_impressions
            day_stats[a.effective_date]["clicks"] += a.delta_clicks

    for p in b.external_people.values():
        if campaign_id and p.first_campaign_id != campaign_id:
            continue
        ds = p.first_seen_at[:10]
        if ds in day_stats:
            day_stats[ds]["identified_people"] += 1

    for r in b.registrations.values():
        if campaign_id and r.campaign_id != campaign_id:
            continue
        ds = r.registered_at[:10]
        if ds in day_stats:
            day_stats[ds]["registrations"] += 1

    for c in b.verified_admitted_checkins:
        if campaign_id:
            p = b.external_people.get(c.person_id)
            if not p or p.first_campaign_id != campaign_id:
                continue
        ds = c.occurred_at[:10]
        if ds in day_stats:
            day_stats[ds]["verified_admissions"] += 1

    # Compute cumulative & 7-day / 14-day velocities ending at e_date
    dates_sorted = sorted(day_stats.keys())
    series = []
    cum = defaultdict(int)
    for ds in dates_sorted:
        row = day_stats[ds]
        for k, v in row.items():
            cum[k] += v
        if granularity == "day":
            series.append({
                "period": ds,
                **row,
                "cum_spend_inr": cum["spend_inr"],
                "cum_identified_people": cum["identified_people"],
                "cum_registrations": cum["registrations"],
            })

    if granularity == "week":
        week_buckets: Dict[str, Dict[str, int]] = {}
        cum_w = defaultdict(int)
        for ds in dates_sorted:
            dt = datetime.strptime(ds, "%Y-%m-%d")
            wk_start = (dt - timedelta(days=dt.weekday())).strftime("%Y-%m-%d")
            if wk_start not in week_buckets:
                week_buckets[wk_start] = {
                    "period": wk_start,
                    "spend_inr": 0,
                    "impressions": 0,
                    "clicks": 0,
                    "identified_people": 0,
                    "registrations": 0,
                    "verified_admissions": 0,
                }
            for k, v in day_stats[ds].items():
                week_buckets[wk_start][k] += v
                cum_w[k] += v
            week_buckets[wk_start]["cum_spend_inr"] = cum_w["spend_inr"]
            week_buckets[wk_start]["cum_identified_people"] = cum_w["identified_people"]
            week_buckets[wk_start]["cum_registrations"] = cum_w["registrations"]
        series = [week_buckets[k] for k in sorted(week_buckets.keys())]

    last_7 = dates_sorted[-7:]
    last_14 = dates_sorted[-14:]
    reg_7d = sum(day_stats[d]["registrations"] for d in last_7)
    reg_14d = sum(day_stats[d]["registrations"] for d in last_14)
    ppl_7d = sum(day_stats[d]["identified_people"] for d in last_7)

    return {
        "snapshot_date": b.as_of_date,
        "workspace_revision": b.workspace_revision,
        "granularity": granularity,
        "campaign_id": campaign_id,
        "velocity": {
            "last_7d_registrations": reg_7d,
            "last_7d_avg_regs_per_day": round(reg_7d / max(len(last_7), 1), 2),
            "last_14d_registrations": reg_14d,
            "last_14d_avg_regs_per_day": round(reg_14d / max(len(last_14), 1), 2),
            "last_7d_identified_people": ppl_7d,
        },
        "series": series,
    }

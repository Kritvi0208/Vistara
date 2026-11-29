"""Vistara Growth Simulator — deterministic disjoint-cohort attendance model.

C = C0*r_retain + C_recovered + R_existing*r_conf_existing
    + N_bau*r_reg*r_conf_bau + N_bets*r_reg*r_conf_bets
A = min(K_cap, C*r_show + W)

All figures produced here are projections (planning assumptions), never actuals.
"""
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import CampaignRecord, ScenarioConfig
from app.schemas import SimulationRequest
from app.services.analytics import compute_overview
from app.services.snapshots import build_snapshot_bundle

ACTIVE_STATUSES = ("planned", "active", "scaled")
PARAM_FIELDS = (
    "existing_retain_rate",
    "recovered_confirmations",
    "existing_unreg_converted",
    "existing_confirm_rate",
    "new_bau_people",
    "new_bets_people",
    "new_reg_rate",
    "bau_confirm_rate",
    "bets_confirm_rate",
    "show_up_rate",
    "walk_ins",
)
HIST_DAY1_SHARE = 1430 / 2050  # audited: Day-1 unique visitors / festival unique visitors
SCENARIO_LABELS = {
    "no_new_bets": "No new bets (BAU reference)",
    "base": "Base case (live bet portfolio)",
    "stretch": "Stretch (capacity-capped)",
    "custom": "Custom applied scenario",
}

_FALLBACK = {
    "existing_retain_rate": 0.95, "recovered_confirmations": 50, "existing_unreg_converted": 300,
    "existing_confirm_rate": 0.85, "new_bau_people": 1200, "new_bets_people": 0, "new_reg_rate": 0.70,
    "bau_confirm_rate": 0.85, "bets_confirm_rate": 0.90, "show_up_rate": 0.80, "walk_ins": 75,
    "bau_budget_inr": 50000, "bets_budget_inr": 0,
}


def _cfg_params(cfg: Optional[ScenarioConfig]) -> Dict[str, Any]:
    if not cfg:
        return dict(_FALLBACK)
    out = {f: getattr(cfg, f) for f in PARAM_FIELDS}
    out["bau_budget_inr"] = cfg.bau_budget_inr
    out["bets_budget_inr"] = cfg.bets_budget_inr
    return out


def active_portfolio(records: List[CampaignRecord]) -> List[CampaignRecord]:
    return [
        c for c in records
        if c.record_kind in ("growth_bet", "custom_campaign") and c.status in ACTIVE_STATUSES and not c.is_archived
    ]


def portfolio_params(db: Session, records: List[CampaignRecord]) -> Dict[str, Any]:
    """Base case = no-new-bets reference + modelled levers of every active bet/custom campaign."""
    nb = db.query(ScenarioConfig).filter(ScenarioConfig.scenario_key == "no_new_bets").first()
    p = _cfg_params(nb)
    port = active_portfolio(records)
    p["show_up_rate"] = round(p["show_up_rate"] + sum(c.lever_show_up_pp or 0 for c in port), 6)
    p["recovered_confirmations"] += sum(c.lever_recovered or 0 for c in port)
    p["existing_unreg_converted"] += sum(c.lever_existing_unreg or 0 for c in port)
    p["new_bets_people"] += sum(c.lever_new_leads or 0 for c in port)
    p["bets_budget_inr"] = sum(c.planned_budget_inr for c in port)
    return p


def _confirmations(c0: float, p: Dict[str, Any]) -> Dict[str, float]:
    parts = {
        "retained_confirmed": c0 * p["existing_retain_rate"],
        "recovered_confirmed": float(p["recovered_confirmations"]),
        "existing_unreg_confirmed": p["existing_unreg_converted"] * p["existing_confirm_rate"],
        "new_bau_confirmed": p["new_bau_people"] * p["new_reg_rate"] * p["bau_confirm_rate"],
        "new_bets_confirmed": p["new_bets_people"] * p["new_reg_rate"] * p["bets_confirm_rate"],
    }
    parts["total"] = sum(parts.values())
    return parts


def run_simulation(db: Session, req: SimulationRequest) -> Dict[str, Any]:
    bundle = build_snapshot_bundle(db, as_of_date=req.as_of)
    overview = compute_overview(db, as_of_date=bundle.as_of_date)
    kpis, targets = overview["kpis"], overview["targets"]

    preset_key = req.preset or bundle.active_scenario or "base"
    if preset_key == "base":
        params = portfolio_params(db, bundle.campaign_records)
    elif preset_key == "custom":
        cfg = db.query(ScenarioConfig).filter(ScenarioConfig.scenario_key == "custom").first()
        params = _cfg_params(cfg) if cfg else portfolio_params(db, bundle.campaign_records)
    else:
        cfg = db.query(ScenarioConfig).filter(ScenarioConfig.scenario_key == preset_key).first()
        params = _cfg_params(cfg)

    for f in PARAM_FIELDS + ("bau_budget_inr", "bets_budget_inr"):
        v = getattr(req, f, None)
        if v is not None:
            params[f] = v

    c0 = kpis["confirmed_registrations"]
    already_spent = kpis["net_spend_inr"]
    cap_unique = req.capacity_cap if req.capacity_cap is not None else targets["unique_capacity_cap"]
    cap_daily = req.daily_cap if req.daily_cap is not None else targets["daily_capacity_cap"]
    total_budget = req.total_budget_override_inr if req.total_budget_override_inr is not None else targets["marketing_budget_inr"]

    conf = _confirmations(c0, params)
    C = conf["total"]
    uncapped = C * params["show_up_rate"] + params["walk_ins"]
    projected = min(float(cap_unique), uncapped)
    capacity_constrained = uncapped > cap_unique

    # No-new-bets reference on the same snapshot and capacity
    nb_params = _cfg_params(db.query(ScenarioConfig).filter(ScenarioConfig.scenario_key == "no_new_bets").first())
    nb_conf = _confirmations(c0, nb_params)
    nb_att = min(float(cap_unique), nb_conf["total"] * nb_params["show_up_rate"] + nb_params["walk_ins"])

    committed = already_spent + params["bau_budget_inr"] + params["bets_budget_inr"]
    headroom = total_budget - committed
    feasible = headroom >= 0

    warnings: List[Dict[str, str]] = []

    def warn(level: str, code: str, msg: str):
        warnings.append({"level": level, "code": code, "message": msg})

    if not feasible:
        warn("critical", "budget_shortfall",
             f"Budget shortfall of ₹{abs(headroom):,}: committed ₹{committed:,} (spent + BAU + bets) exceeds the ₹{total_budget:,} budget.")
    elif headroom < 5000:
        warn("warning", "thin_reserve", f"Only ₹{headroom:,} unallocated reserve remains; any overrun needs reallocation.")
    if capacity_constrained:
        warn("warning", "capacity_cap",
             f"Uncapped demand ({round(uncapped):,}) exceeds the {cap_unique:,} unique-attendee cap; projection is capped.")
    peak_day = round(projected * HIST_DAY1_SHARE)
    daily_exceeded = peak_day > cap_daily
    if daily_exceeded:
        warn("warning", "daily_cap",
             f"At the historical Day-1 share ({HIST_DAY1_SHARE:.1%}), peak-day visitors (~{peak_day:,}) exceed the {cap_daily:,}/day cap; "
             f"needs Day-1/Day-2 arrival nudges (e.g. 1,750 + 1,750 − 900 repeat = 2,600).")
    elig = kpis["unregistered_eligible_people"]
    if params["existing_unreg_converted"] > elig:
        warn("critical", "unreg_pool",
             f"Existing unregistered conversions ({params['existing_unreg_converted']:,}) exceed the {elig:,} eligible (non-opted-out) people.")
    rec_pool = kpis["interested_registrations"] + kpis["waitlisted_registrations"]
    if params["recovered_confirmations"] > rec_pool:
        warn("critical", "recovery_pool",
             f"Recovered confirmations ({params['recovered_confirmations']:,}) exceed the {rec_pool:,} interested + waitlisted registrations.")
    if params["show_up_rate"] > 0.95:
        warn("warning", "show_up_high",
             f"Show-up rate {params['show_up_rate']:.0%} is above the best historical channel (91.7%, College Partnerships).")
    if bundle.as_of_date >= "2025-04-12":
        warn("info", "post_event_snapshot",
             "Snapshot is on/after the festival start; forward projection is retrospective what-if only.")

    # Per-initiative modelled contribution (sequential attribution, pre-cap)
    show_levers = 0.0
    bet_rows = []
    port = active_portfolio(bundle.campaign_records) if preset_key in ("base", "custom") else []
    show_levers = sum(c.lever_show_up_pp or 0 for c in port)
    base_show = params["show_up_rate"] - show_levers
    for c in [r for r in bundle.campaign_records if r.record_kind in ("growth_bet", "custom_campaign")]:
        active = c in port
        contrib = 0.0
        if active:
            contrib += (c.lever_show_up_pp or 0) * C
            contrib += ((c.lever_recovered or 0) + (c.lever_existing_unreg or 0) * params["existing_confirm_rate"]) * base_show
            contrib += (c.lever_new_leads or 0) * params["new_reg_rate"] * params["bets_confirm_rate"] * base_show
        bet_rows.append({
            "campaign_id": c.campaign_id,
            "campaign_name": c.campaign_name,
            "status": c.status,
            "included": active,
            "planned_budget_inr": c.planned_budget_inr,
            "modelled_incremental_attendees": round(contrib, 1),
            # CPA on the rounded attendee contribution, matching how the plan is communicated (e.g. ₹13,000 / 76 = ₹171)
            "marginal_cpa_inr": round(c.planned_budget_inr / round(contrib)) if round(contrib) > 0 else None,
            "levers": {
                "show_up_pp": c.lever_show_up_pp or 0,
                "recovered": c.lever_recovered or 0,
                "existing_unreg": c.lever_existing_unreg or 0,
                "new_leads": c.lever_new_leads or 0,
            },
        })

    proj = round(projected)
    reg_new = params["existing_unreg_converted"] + (params["new_bau_people"] + params["new_bets_people"]) * params["new_reg_rate"]
    return {
        "source_type": "projection",
        "snapshot_date": bundle.as_of_date,
        "workspace_revision": bundle.workspace_revision,
        "preset_used": preset_key,
        "scenario_label": SCENARIO_LABELS.get(preset_key, preset_key),
        "inputs": {
            "starting_confirmed": c0,
            **{f: params[f] for f in PARAM_FIELDS},
            "capacity_cap": cap_unique,
            "daily_cap": cap_daily,
            "total_budget_inr": total_budget,
            "already_spent_inr": already_spent,
            "bau_budget_inr": params["bau_budget_inr"],
            "bets_budget_inr": params["bets_budget_inr"],
        },
        "funnel": {
            "starting_identified": kpis["identified_external_people"],
            "starting_registrations": kpis["external_registrations"],
            "new_identified": params["new_bau_people"] + params["new_bets_people"],
            "cumulative_identified": kpis["identified_external_people"] + params["new_bau_people"] + params["new_bets_people"],
            "cumulative_registrations": round(kpis["external_registrations"] + reg_new),
            "projected_confirmations": round(C),
        },
        "results": {
            "projected_confirmations": round(C),
            "projected_confirmations_exact": round(C, 2),
            "uncapped_attendees": round(uncapped),
            "uncapped_attendees_exact": round(uncapped, 2),
            "projected_unique_attendees": proj,
            "delta_vs_revised_target": proj - targets["unique_external_visitors_goal"],
            "delta_vs_historical_final": proj - 2050,
            "delta_vs_no_new_bets": round(projected - nb_att),
            "no_new_bets_reference": round(nb_att),
            "capacity_utilization_pct": round(projected / cap_unique * 100, 1),
            "estimated_peak_day_visitors": peak_day,
            "capacity_constrained": capacity_constrained,
            "daily_capacity_exceeded": daily_exceeded,
            "total_committed_spend_inr": committed,
            "budget_headroom_inr": headroom,
            "budget_feasible": feasible,
            "projected_blended_cpa_inr": round(committed / proj, 2) if proj else None,
            "incremental_cpa_of_bets_inr": round(params["bets_budget_inr"] / (projected - nb_att), 2) if projected - nb_att > 0 else None,
        },
        "cohort_breakdown": {k: round(v, 2) for k, v in conf.items() if k != "total"},
        "bet_breakdown": bet_rows,
        "warnings": warnings,
        "limitations": [
            "Conversion, show-up and walk-in rates after the snapshot are planning assumptions, not observed outcomes.",
            "No spend-to-volume elasticity is assumed: changing a bet's budget changes cost and feasibility, not modelled volume. "
            "Pausing/stopping a bet removes its modelled levers.",
            "Per-initiative contributions use sequential attribution (show-up lift credited only to show-up levers) and are pre-cap.",
        ],
    }


def compare_scenarios(db: Session, presets: List[str], as_of: Optional[str] = None) -> Dict[str, Any]:
    rows = []
    for p in presets:
        if p not in SCENARIO_LABELS:
            continue
        r = run_simulation(db, SimulationRequest(preset=p, as_of=as_of))
        rows.append({
            "preset": p,
            "label": r["scenario_label"],
            "projected_unique_attendees": r["results"]["projected_unique_attendees"],
            "uncapped_attendees": r["results"]["uncapped_attendees"],
            "projected_confirmations": r["results"]["projected_confirmations"],
            "show_up_rate": r["inputs"]["show_up_rate"],
            "bets_budget_inr": r["inputs"]["bets_budget_inr"],
            "budget_headroom_inr": r["results"]["budget_headroom_inr"],
            "projected_blended_cpa_inr": r["results"]["projected_blended_cpa_inr"],
            "delta_vs_no_new_bets": r["results"]["delta_vs_no_new_bets"],
            "capacity_constrained": r["results"]["capacity_constrained"],
            "warnings": [w["message"] for w in r["warnings"] if w["level"] != "info"],
        })
    return {"source_type": "projection", "snapshot_date": as_of, "scenarios": rows}

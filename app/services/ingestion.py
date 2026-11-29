import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import openpyxl
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    ActionRequest,
    AuditLog,
    CampaignRecord,
    ChatMessage,
    ConstraintOverride,
    ExperimentItem,
    ScenarioConfig,
    SourceCampaign,
    SourceCheckin,
    SourceDailyMarketing,
    SourceDictionary,
    SourceInteraction,
    SourceMetadata,
    SourcePerson,
    SourceRegistration,
    SourceRegistrationHistory,
    SourceTarget,
    SpendAdjustment,
    TaskItem,
    WorkspaceState,
)


def now_ist_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_iso_ist(val: Any, date_only: bool = False) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d") if date_only else val.strftime("%Y-%m-%dT%H:%M:%S+05:30")
    if isinstance(val, (int, float)):
        dt = datetime(1899, 12, 30) + timedelta(days=float(val))
        return dt.strftime("%Y-%m-%d") if date_only else dt.strftime("%Y-%m-%dT%H:%M:%S+05:30")
    s = str(val).strip()
    if date_only and len(s) >= 10:
        return s[:10]
    return s


def _to_int(val: Any, default: int = 0) -> int:
    if val is None or str(val).strip() == "":
        return default
    return int(round(float(val)))


def _sheet_rows(ws) -> List[Dict[str, Any]]:
    rows_iter = ws.iter_rows(values_only=True)
    headers = None
    out: List[Dict[str, Any]] = []
    for row in rows_iter:
        if row is None or all(c is None or str(c).strip() == "" for c in row):
            continue
        if headers is None:
            headers = [str(h).strip() if h is not None else "" for h in row]
            continue
        d = {headers[i]: row[i] for i in range(min(len(headers), len(row))) if headers[i]}
        out.append(d)
    return out


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_source_data_ingested(db: Session) -> None:
    """Ingest original Attendee Dataset.xlsx into immutable source_* tables once."""
    existing = db.query(SourceMetadata).filter(SourceMetadata.key == "workbook_checksum").first()
    if existing:
        return

    settings = get_settings()
    wb_path = Path(settings.original_workbook_path)
    if not wb_path.exists():
        raise FileNotFoundError(f"Original dataset workbook not found at {wb_path}")

    checksum = _compute_sha256(wb_path)
    wb = openpyxl.load_workbook(wb_path, read_only=True, data_only=True)

    # Read me & Field guide
    for r in _sheet_rows(wb["Read me"]):
        db.add(SourceDictionary(
            section="read_me",
            source_table=str(r.get("topic", "")),
            field="",
            data_type="text",
            meaning=str(r.get("description", "")),
        ))
    for r in _sheet_rows(wb["Field guide"]):
        db.add(SourceDictionary(
            section="field_guide",
            source_table=str(r.get("source_table", "")),
            field=str(r.get("field", "")),
            data_type=str(r.get("data_type", "")),
            meaning=str(r.get("meaning", "")),
        ))

    # Event metadata
    ev_rows = _sheet_rows(wb["Event"])
    if ev_rows:
        ev = ev_rows[0]
        db.add_all([
            SourceMetadata(key="workbook_checksum", value=checksum),
            SourceMetadata(key="event_name", value=str(ev.get("event_name", "CampusFest 2025"))),
            SourceMetadata(key="history_start", value=_to_iso_ist(ev.get("history_start"), date_only=True)),
            SourceMetadata(key="history_end", value=_to_iso_ist(ev.get("history_end"), date_only=True)),
            SourceMetadata(key="event_starts_at", value=_to_iso_ist(ev.get("event_starts_at"))),
            SourceMetadata(key="event_ends_at", value=_to_iso_ist(ev.get("event_ends_at"))),
            SourceMetadata(key="timezone", value=str(ev.get("timezone", "Asia/Kolkata"))),
            SourceMetadata(key="currency", value=str(ev.get("currency", "INR"))),
        ])

    # Targets
    for r in _sheet_rows(wb["Targets"]):
        db.add(SourceTarget(
            effective_at=_to_iso_ist(r["effective_at"]),
            identified_external_people_goal=_to_int(r["identified_external_people_goal"]),
            registration_goal=_to_int(r["registration_goal"]),
            unique_external_visitors_goal=_to_int(r["unique_external_visitors_goal"]),
            marketing_budget_inr=_to_int(r["marketing_budget_inr"]),
            target_version=str(r["target_version"]),
        ))

    # Helper for dedup
    def dedup(rows: List[Dict[str, Any]], pk: str):
        seen = {}
        for row in rows:
            key = str(row.get(pk, "")).strip()
            if key and key not in seen:
                seen[key] = row
        return list(seen.values()), len(rows), len(seen)

    camp_rows, raw_c, ded_c = dedup(_sheet_rows(wb["Campaigns"]), "campaign_id")
    for r in camp_rows:
        db.add(SourceCampaign(
            campaign_id=str(r["campaign_id"]).strip(),
            campaign_name=str(r["campaign_name"]).strip(),
            channel=str(r["channel"]).strip(),
            target_audience=str(r.get("target_audience") or "").strip(),
            objective=str(r.get("objective") or "").strip(),
            owner_name=str(r.get("owner_name") or "").strip(),
            owner_id=str(r.get("owner_id") or "").strip(),
            created_at=_to_iso_ist(r.get("created_at")),
            planned_start_at=_to_iso_ist(r.get("planned_start_at")),
            planned_end_at=_to_iso_ist(r.get("planned_end_at")),
        ))

    dm_rows, raw_dm, ded_dm = dedup(_sheet_rows(wb["Daily Marketing"]), "activity_id")
    for r in dm_rows:
        db.add(SourceDailyMarketing(
            activity_id=str(r["activity_id"]).strip(),
            campaign_id=str(r.get("campaign_id") or "").strip(),
            campaign_name=str(r.get("campaign_name") or "").strip(),
            owner_id=str(r.get("owner_id") or "").strip(),
            owner_name=str(r.get("owner_name") or "").strip(),
            activity_date=_to_iso_ist(r.get("activity_date"), date_only=True),
            impressions=_to_int(r.get("impressions")),
            clicks=_to_int(r.get("clicks")),
            reported_reach=_to_int(r.get("reported_reach")),
            landing_page_sessions=_to_int(r.get("landing_page_sessions")),
            registration_starts=_to_int(r.get("registration_starts")),
            marketing_spend_inr=_to_int(r.get("marketing_spend_inr")),
            platform=str(r.get("platform") or "").strip(),
        ))

    ppl_rows, raw_p, ded_p = dedup(_sheet_rows(wb["People"]), "person_id")
    for r in ppl_rows:
        db.add(SourcePerson(
            person_id=str(r["person_id"]).strip(),
            person_name=str(r.get("person_name") or "").strip(),
            person_type=str(r.get("person_type") or "").strip(),
            first_seen_at=_to_iso_ist(r.get("first_seen_at")),
            first_touch_source=str(r.get("first_touch_source") or "").strip(),
            first_campaign_id=str(r.get("first_campaign_id") or "").strip(),
            first_campaign_name=str(r.get("first_campaign_name") or "").strip(),
            owner_id=str(r.get("owner_id") or "").strip(),
            owner_name=str(r.get("owner_name") or "").strip(),
        ))

    int_rows, raw_i, ded_i = dedup(_sheet_rows(wb["Interest and Engagement"]), "interaction_id")
    for r in int_rows:
        db.add(SourceInteraction(
            interaction_id=str(r["interaction_id"]).strip(),
            person_id=str(r.get("person_id") or "").strip(),
            person_name=str(r.get("person_name") or "").strip(),
            campaign_id=str(r.get("campaign_id") or "").strip(),
            campaign_name=str(r.get("campaign_name") or "").strip(),
            owner_id=str(r.get("owner_id") or "").strip(),
            owner_name=str(r.get("owner_name") or "").strip(),
            occurred_at=_to_iso_ist(r.get("occurred_at")),
            event_type=str(r.get("event_type") or "").strip(),
            detail=str(r.get("detail") or "").strip(),
        ))

    reg_rows, raw_r, ded_r = dedup(_sheet_rows(wb["Registrations"]), "registration_id")
    for r in reg_rows:
        db.add(SourceRegistration(
            registration_id=str(r["registration_id"]).strip(),
            person_id=str(r.get("person_id") or "").strip(),
            person_name=str(r.get("person_name") or "").strip(),
            campaign_id=str(r.get("campaign_id") or "").strip(),
            campaign_name=str(r.get("campaign_name") or "").strip(),
            owner_id=str(r.get("owner_id") or "").strip(),
            owner_name=str(r.get("owner_name") or "").strip(),
            registered_at=_to_iso_ist(r.get("registered_at")),
        ))

    rh_rows, raw_rh, ded_rh = dedup(_sheet_rows(wb["Registration History"]), "history_id")
    for r in rh_rows:
        db.add(SourceRegistrationHistory(
            history_id=str(r["history_id"]).strip(),
            registration_id=str(r.get("registration_id") or "").strip(),
            person_id=str(r.get("person_id") or "").strip(),
            campaign_id=str(r.get("campaign_id") or "").strip(),
            campaign_name=str(r.get("campaign_name") or "").strip(),
            owner_id=str(r.get("owner_id") or "").strip(),
            owner_name=str(r.get("owner_name") or "").strip(),
            effective_at=_to_iso_ist(r.get("effective_at")),
            status=str(r.get("status") or "").strip(),
        ))

    chk_rows, raw_chk, ded_chk = dedup(_sheet_rows(wb["Check-ins"]), "event_id")
    for r in chk_rows:
        db.add(SourceCheckin(
            event_id=str(r["event_id"]).strip(),
            person_id=str(r.get("person_id") or "").strip(),
            person_name=str(r.get("person_name") or "").strip(),
            registration_id=str(r.get("registration_id") or "").strip(),
            campaign_id=str(r.get("campaign_id") or "").strip(),
            campaign_name=str(r.get("campaign_name") or "").strip(),
            owner_id=str(r.get("owner_id") or "").strip(),
            owner_name=str(r.get("owner_name") or "").strip(),
            occurred_at=_to_iso_ist(r.get("occurred_at")),
            result=str(r.get("result") or "").strip(),
            verification=str(r.get("verification") or "").strip(),
            source=str(r.get("source") or "").strip(),
        ))

    audit_stats = {
        "campaigns": {"raw": raw_c, "deduplicated": ded_c},
        "daily_marketing": {"raw": raw_dm, "deduplicated": ded_dm},
        "people": {"raw": raw_p, "deduplicated": ded_p},
        "interactions": {"raw": raw_i, "deduplicated": ded_i},
        "registrations": {"raw": raw_r, "deduplicated": ded_r},
        "registration_history": {"raw": raw_rh, "deduplicated": ded_rh},
        "checkins": {"raw": raw_chk, "deduplicated": ded_chk},
    }
    db.add(SourceMetadata(key="ingestion_audit", value=json.dumps(audit_stats)))
    wb.close()
    db.commit()


def seed_mutable_workspace(db: Session, reset: bool = False) -> WorkspaceState:
    """Seed or reset mutable workspace tables while leaving immutable source_* tables untouched."""
    if not reset:
        ws = db.query(WorkspaceState).filter(WorkspaceState.id == 1).first()
        if ws:
            return ws

    # Clear mutable tables only
    for model in (
        AuditLog,
        ChatMessage,
        ActionRequest,
        TaskItem,
        ExperimentItem,
        ScenarioConfig,
        ConstraintOverride,
        SpendAdjustment,
        CampaignRecord,
        WorkspaceState,
    ):
        db.query(model).delete()

    ts = now_ist_iso()
    ws = WorkspaceState(
        id=1,
        name="Vistara",
        snapshot_date="2025-03-15",
        mode="live",
        revision=1,
        active_scenario="base",
        updated_at=ts,
    )
    db.add(ws)

    # Seed historical channels from SourceCampaign
    # Allocated planned_budget_inr for historical channels reflects March 15 spend + ₹50,000 BAU continuation = ₹2,39,575
    bau_budgets = {
        "C01": 40100,   # 30,100 spent + 10,000 BAU
        "C02": 72200,   # 67,200 spent + 5,000 BAU (capped post-audit)
        "C03": 45700,   # 42,700 spent + 3,000 BAU (wound down)
        "C04": 31325,   # 17,325 spent + 14,000 BAU (scaled)
        "C05": 21650,   # 13,650 spent + 8,000 BAU
        "C06": 14800,   # 9,800 spent + 5,000 BAU
        "C07": 13800,   # 8,800 spent + 5,000 BAU
    }
    hist_scores = {
        "C01": (4.0, 3.5, 4.0, 3.5, 4.0),
        "C02": (3.0, 1.5, 3.5, 4.0, 4.5),
        "C03": (2.5, 1.5, 3.0, 3.0, 3.5),
        "C04": (4.5, 4.5, 4.5, 3.5, 4.0),
        "C05": (4.0, 5.0, 4.5, 4.0, 4.0),
        "C06": (3.5, 4.5, 4.0, 3.5, 4.5),
        "C07": (3.0, 4.0, 4.0, 4.0, 4.5),
    }

    for sc in db.query(SourceCampaign).order_by(SourceCampaign.campaign_id).all():
        i, e, c, s, f = hist_scores.get(sc.campaign_id, (3.0, 3.0, 3.0, 3.0, 3.0))
        db.add(CampaignRecord(
            campaign_id=sc.campaign_id,
            campaign_name=sc.campaign_name,
            record_kind="historical_channel",
            channel=sc.channel,
            mechanism="baseline_channel",
            target_audience=sc.target_audience,
            objective=sc.objective,
            owner_id=sc.owner_id,
            owner_name=sc.owner_name,
            planned_budget_inr=bau_budgets.get(sc.campaign_id, 0),
            status="active",
            planned_start_at=sc.planned_start_at[:10],
            planned_end_at=sc.planned_end_at[:10],
            score_impact=i,
            score_efficiency=e,
            score_confidence=c,
            score_speed=s,
            score_feasibility=f,
            expected_incremental_attendees=0,
            notes="Historical baseline acquisition channel from CampusFest dataset.",
            updated_at=ts,
        ))

    # Seed the 5 strategic Growth Bets (Slide 2) totaling ₹60,000 (+459 expected attendees)
    growth_bets = [
        {
            "campaign_id": "B01",
            "campaign_name": "ShowUp Engine",
            "channel": "retention_lifecycle",
            "mechanism": "Increase confirmed-to-attended conversion (+5 pp)",
            "target_audience": "All confirmed external registrants (~2,643 projected confirmations)",
            "objective": "Reduce confirmed no-shows via personalised itineraries, calendar reminders, metro routing, and T-48h reconfirmation.",
            "owner_id": "T05",
            "owner_name": "Nisha Rao",
            "planned_budget_inr": 9000,
            "status": "planned",
            "planned_start_at": "2025-03-29",
            "planned_end_at": "2025-04-13",
            "score_impact": 5.0,
            "score_efficiency": 5.0,
            "score_confidence": 3.0,
            "score_speed": 5.0,
            "score_feasibility": 4.0,
            "expected_incremental_attendees": 132,
            "lever_show_up_pp": 0.05,
            "notes": "Rank #1 (4.50/5). Double down: highest leverage on existing confirmation pool.",
        },
        {
            "campaign_id": "B02",
            "campaign_name": "Last-Mile Conversion Lab",
            "channel": "crm_recovery",
            "mechanism": "Convert eligible unregistered & recover interested/waitlisted cohorts",
            "target_audience": "734 unregistered non-opted-out leads + 176 interested/waitlisted",
            "objective": "Fix registration form friction and send permissioned segmented follow-ups.",
            "owner_id": "T04",
            "owner_name": "Arjun Verma",
            "planned_budget_inr": 8000,
            "status": "planned",
            "planned_start_at": "2025-03-15",
            "planned_end_at": "2025-04-10",
            "score_impact": 4.0,
            "score_efficiency": 5.0,
            "score_confidence": 4.0,
            "score_speed": 5.0,
            "score_feasibility": 5.0,
            "expected_incremental_attendees": 100,
            "lever_recovered": 40,
            "lever_existing_unreg": 100,
            "notes": "Rank #2 (4.45/5). Double down: converts already-acquired demand without new traffic spend.",
        },
        {
            "campaign_id": "B03",
            "campaign_name": "Campus Takeover Network",
            "channel": "college_partners",
            "mechanism": "One-to-many Delhi-NCR college society & club distribution",
            "target_audience": "Delhi University, DTU, NSUT, IIIT-D, and Jamia student societies",
            "objective": "Recruit society captains with group passes and verified-attendance team incentives.",
            "owner_id": "T03",
            "owner_name": "Meera Iyer",
            "planned_budget_inr": 22000,
            "status": "planned",
            "planned_start_at": "2025-03-15",
            "planned_end_at": "2025-04-10",
            "score_impact": 5.0,
            "score_efficiency": 3.0,
            "score_confidence": 4.0,
            "score_speed": 3.0,
            "score_feasibility": 4.0,
            "expected_incremental_attendees": 126,
            "lever_new_leads": 250,
            "notes": "Rank #3 (4.00/5). Double down: mirrors top historical show-up channel (C04 at 91.7%).",
        },
        {
            "campaign_id": "B04",
            "campaign_name": "SquadPass",
            "channel": "referrals",
            "mechanism": "Peer referrals rewarding verified group attendance",
            "target_audience": "Friends of confirmed Delhi-NCR registrants",
            "objective": "Trigger squad invites immediately post-confirmation; reward verified gate check-ins only.",
            "owner_id": "T06",
            "owner_name": "Dev Malhotra",
            "planned_budget_inr": 13000,
            "status": "planned",
            "planned_start_at": "2025-03-22",
            "planned_end_at": "2025-04-13",
            "score_impact": 3.0,
            "score_efficiency": 4.0,
            "score_confidence": 4.0,
            "score_speed": 4.0,
            "score_feasibility": 4.0,
            "expected_incremental_attendees": 76,
            "lever_new_leads": 150,
            "notes": "Rank #4 (3.65/5). Scale conditionally once duplicate/self-referral checks pass.",
        },
        {
            "campaign_id": "B05",
            "campaign_name": "Intent Capture",
            "channel": "paid_search_pilot",
            "mechanism": "Capped high-intent search pilot replacing broad paid social",
            "target_audience": "High-intent Delhi-NCR festival searchers",
            "objective": "Run ₹2,000 pilot tranche first; expand to ₹8,000 max only if marginal CPA ≤ ₹200.",
            "owner_id": "T04",
            "owner_name": "Arjun Verma",
            "planned_budget_inr": 8000,
            "status": "planned",
            "planned_start_at": "2025-03-22",
            "planned_end_at": "2025-04-10",
            "score_impact": 2.0,
            "score_efficiency": 2.0,
            "score_confidence": 3.0,
            "score_speed": 4.0,
            "score_feasibility": 4.0,
            "expected_incremental_attendees": 25,
            "lever_new_leads": 50,
            "notes": "Rank #5 (2.60/5). Restrict to ₹2,000 initial gate; reallocate remaining ₹6,000 if CPA > ₹350.",
        },
    ]
    for b in growth_bets:
        db.add(CampaignRecord(record_kind="growth_bet", updated_at=ts, **b))

    # Constraint baseline (no overrides initially)
    db.add(ConstraintOverride(
        is_active=True,
        total_budget_inr=None,
        identified_people_goal=None,
        registration_goal=None,
        unique_visitors_goal=None,
        unique_capacity_cap=2600,
        daily_capacity_cap=1800,
        bau_continuation_budget_inr=50000,
        notes="Default operational constraints: 2,600 unique-attendee planning cap, 1,800/day gate cap.",
        updated_at=ts,
    ))

    # Scenarios (15 March 2025 cohort projection parameters)
    scenarios = [
        ScenarioConfig(
            scenario_key="no_new_bets",
            label="No New Bets (BAU Reference)",
            existing_retain_rate=0.95,
            recovered_confirmations=50,
            existing_unreg_converted=300,
            existing_confirm_rate=0.85,
            new_bau_people=1200,
            new_bets_people=0,
            new_reg_rate=0.70,
            bau_confirm_rate=0.85,
            bets_confirm_rate=0.90,
            show_up_rate=0.80,
            walk_ins=75,
            bets_budget_inr=0,
            bau_budget_inr=50000,
            updated_at=ts,
        ),
        ScenarioConfig(
            scenario_key="base",
            label="Base Strategy (5 Bets)",
            existing_retain_rate=0.95,
            recovered_confirmations=90,
            existing_unreg_converted=400,
            existing_confirm_rate=0.85,
            new_bau_people=1200,
            new_bets_people=450,
            new_reg_rate=0.70,
            bau_confirm_rate=0.85,
            bets_confirm_rate=0.90,
            show_up_rate=0.85,
            walk_ins=75,
            bets_budget_inr=60000,
            bau_budget_inr=50000,
            updated_at=ts,
        ),
        ScenarioConfig(
            scenario_key="stretch",
            label="Stretch Target (Capped at 2,600)",
            existing_retain_rate=0.95,
            recovered_confirmations=120,
            existing_unreg_converted=480,
            existing_confirm_rate=0.85,
            new_bau_people=1200,
            new_bets_people=700,
            new_reg_rate=0.70,
            bau_confirm_rate=0.85,
            bets_confirm_rate=0.90,
            show_up_rate=0.90,
            walk_ins=75,
            bets_budget_inr=60000,
            bau_budget_inr=50000,
            updated_at=ts,
        ),
    ]
    db.add_all(scenarios)

    # Seed Experiments for the 5 Bets
    experiments = [
        ExperimentItem(
            id="EXP-B01",
            name="ShowUp Engine Holdout",
            campaign_id="B01",
            hypothesis="Personalised T-48h itinerary + metro route + reconfirmation raises show-up rate by >= 8 pp over control.",
            early_indicator="Reconfirmation rate lift vs holdout control (pp)",
            metric_type="lift_pp",
            metric_unit="pp",
            scale_threshold=8.0,
            stop_threshold=3.0,
            higher_is_better=True,
            min_sample_size=100,
            min_sample_unit="people_per_arm",
            control_size=0,
            treatment_size=0,
            observed_value=None,
            status="planned",
            biggest_risk="Reconfirmation intent does not translate into physical gate arrival.",
            corrective_action="Adjust reminder timing/copy; validate gate check-in lift separately.",
            updated_at=ts,
        ),
        ExperimentItem(
            id="EXP-B02",
            name="Conversion Lab Recovery A/B",
            campaign_id="B02",
            hypothesis="Friction-fixed segmented nurture converts >= 20% of eligible 734 unregistered leads within 7 days.",
            early_indicator="7-day eligible prospect conversion rate (%)",
            metric_type="conversion_pct",
            metric_unit="%",
            scale_threshold=20.0,
            stop_threshold=10.0,
            higher_is_better=True,
            min_sample_size=100,
            min_sample_unit="people_per_arm",
            control_size=0,
            treatment_size=0,
            observed_value=None,
            status="running",
            biggest_risk="Over-contacting spikes opt-outs (already 133 opted out by Mar 15).",
            corrective_action="Cap touch frequency at 2/week and exclude opted-out IDs automatically.",
            updated_at=ts,
        ),
        ExperimentItem(
            id="EXP-B03",
            name="Campus Takeover 5-College Pilot",
            campaign_id="B03",
            hypothesis="Society captain group passes across 5 DU/DTU/NSUT campuses achieve incremental CPA <= ₹180.",
            early_indicator="Projected incremental cost per verified attendee (INR)",
            metric_type="cost_per_attendee",
            metric_unit="INR",
            scale_threshold=180.0,
            stop_threshold=250.0,
            higher_is_better=False,
            min_sample_size=5,
            min_sample_unit="pilot_campuses",
            control_size=0,
            treatment_size=0,
            observed_value=None,
            status="running",
            biggest_risk="Duplicate overlap with Campus Ambassadors or uneven captain execution.",
            corrective_action="Enforce unique UTM/society codes and reallocate stipends to top 3 clusters.",
            updated_at=ts,
        ),
        ExperimentItem(
            id="EXP-B04",
            name="SquadPass Invite-vs-Control",
            campaign_id="B04",
            hypothesis="Confirmed-visit squad rewards achieve incremental CPA <= ₹180 without cannibalising organic referrals.",
            early_indicator="Projected incremental cost per verified attendee (INR)",
            metric_type="cost_per_attendee",
            metric_unit="INR",
            scale_threshold=180.0,
            stop_threshold=250.0,
            higher_is_better=False,
            min_sample_size=100,
            min_sample_unit="people_per_arm",
            control_size=0,
            treatment_size=0,
            observed_value=None,
            status="planned",
            biggest_risk="Self-referrals and attributing friends who would have registered anyway.",
            corrective_action="Require distinct verified gate check-in before unlocking group reward.",
            updated_at=ts,
        ),
        ExperimentItem(
            id="EXP-B05",
            name="Intent Capture ₹2,000 Tranche",
            campaign_id="B05",
            hypothesis="High-intent search ads keep incremental CPA <= ₹200 across >= 30 attributable registrations.",
            early_indicator="Projected incremental cost per verified attendee (INR)",
            metric_type="cost_per_attendee",
            metric_unit="INR",
            scale_threshold=200.0,
            stop_threshold=350.0,
            higher_is_better=False,
            min_sample_size=30,
            min_sample_unit="attributable_registrations",
            control_size=0,
            treatment_size=0,
            observed_value=None,
            status="planned",
            biggest_risk="Paid CAC rises past ₹270-337 like historical Paid Social & Creator Partners.",
            corrective_action="Hard stop after ₹2,000 if CPA > ₹350; move remaining ₹6,000 to B01/B03.",
            updated_at=ts,
        ),
    ]
    db.add_all(experiments)

    # Seed Execution Tasks
    tasks = [
        TaskItem(
            title="Audit Paid Social & Creator Partners spend cap",
            description="C02 and C03 consumed ₹1,09,900 (58% of Mar 15 spend) with steep post-registration drop-offs. Cap further broad spend.",
            campaign_id="C02",
            owner_id="T04",
            owner_name="Arjun Verma",
            due_date="2025-03-16",
            priority="critical",
            status="in_progress",
            source="manual",
            created_at=ts,
            updated_at=ts,
        ),
        TaskItem(
            title="Launch segmented recovery for 734 eligible unregistered leads",
            description="Exclude 133 opted-out people; send friction-free registration deep-links + FAQ answers.",
            campaign_id="B02",
            owner_id="T04",
            owner_name="Arjun Verma",
            due_date="2025-03-18",
            priority="high",
            status="todo",
            source="manual",
            created_at=ts,
            updated_at=ts,
        ),
        TaskItem(
            title="Onboard 5 Delhi-NCR college society captains (Pilot)",
            description="Sign society MoUs at DU North Campus, DTU, NSUT, IIIT-D, and Jamia with group registration tracking.",
            campaign_id="B03",
            owner_id="T03",
            owner_name="Meera Iyer",
            due_date="2025-03-19",
            priority="high",
            status="in_progress",
            source="manual",
            created_at=ts,
            updated_at=ts,
        ),
        TaskItem(
            title="Resolve 48 waitlisted & 128 interested registrations",
            description="Send clear seat-confirmation prompts to convert undecided registrants before T-14.",
            campaign_id="B02",
            owner_id="T03",
            owner_name="Meera Iyer",
            due_date="2025-03-14",
            priority="high",
            status="todo",
            source="manual",
            created_at=ts,
            updated_at=ts,
        ),
        TaskItem(
            title="Build SquadPass referral verification rule",
            description="Tie referral incentive payout to verified gate check-in rather than registration click.",
            campaign_id="B04",
            owner_id="T06",
            owner_name="Dev Malhotra",
            due_date="2025-03-22",
            priority="medium",
            status="todo",
            source="manual",
            created_at=ts,
            updated_at=ts,
        ),
        TaskItem(
            title="Design ShowUp Engine T-48h itinerary & metro guide",
            description="Include Yellow/Magenta line metro exit map, personalised stage schedule, and 1-click reconfirm.",
            campaign_id="B01",
            owner_id="T05",
            owner_name="Nisha Rao",
            due_date="2025-03-28",
            priority="medium",
            status="todo",
            source="manual",
            created_at=ts,
            updated_at=ts,
        ),
    ]
    db.add_all(tasks)
    db.commit()
    return ws

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.models import (
    CampaignRecord,
    ConstraintOverride,
    SourceCampaign,
    SourceCheckin,
    SourceDailyMarketing,
    SourceInteraction,
    SourceMetadata,
    SourcePerson,
    SourceRegistration,
    SourceRegistrationHistory,
    SourceTarget,
    SpendAdjustment,
    WorkspaceState,
)


def next_day_cutoff_iso(as_of_date: str) -> str:
    dt = datetime.strptime(as_of_date, "%Y-%m-%d") + timedelta(days=1)
    return dt.strftime("%Y-%m-%dT00:00:00+05:30")


def validate_as_of_date(as_of_date: str) -> str:
    dt = datetime.strptime(as_of_date, "%Y-%m-%d")
    min_dt = datetime(2025, 1, 15)
    max_dt = datetime(2025, 4, 20)
    if dt < min_dt:
        return "2025-01-15"
    if dt > max_dt:
        return "2025-04-20"
    return as_of_date


@dataclass
class SnapshotBundle:
    as_of_date: str
    cutoff_iso: str
    mode: str
    workspace_revision: int
    active_scenario: str
    target_version: str
    identified_people_goal: int
    registration_goal: int
    unique_visitors_goal: int
    total_budget_inr: int
    baseline_budget_inr: int
    unique_capacity_cap: int
    daily_capacity_cap: int
    bau_continuation_budget_inr: int
    has_user_constraint_override: bool
    has_user_spend_adjustment: bool
    external_people: Dict[str, SourcePerson]
    registrations: Dict[str, SourceRegistration]
    latest_reg_status: Dict[str, str]
    opted_out_people: Set[str]
    verified_admitted_checkins: List[SourceCheckin]
    verified_unique_attendees: Set[str]
    walkin_attendees: Set[str]
    daily_marketing: List[SourceDailyMarketing]
    spend_adjustments: List[SpendAdjustment]
    campaign_records: List[CampaignRecord]
    source_campaigns: Dict[str, SourceCampaign]
    metadata: Dict[str, str]


def get_workspace(db: Session) -> WorkspaceState:
    ws = db.query(WorkspaceState).filter(WorkspaceState.id == 1).first()
    if not ws:
        from app.services.ingestion import seed_mutable_workspace
        ws = seed_mutable_workspace(db)
    return ws


def build_snapshot_bundle(
    db: Session,
    as_of_date: Optional[str] = None,
    mode: Optional[str] = None,
) -> SnapshotBundle:
    ws = get_workspace(db)
    selected_date = validate_as_of_date(as_of_date or ws.snapshot_date)
    selected_mode = mode or ws.mode
    cutoff = next_day_cutoff_iso(selected_date)

    # 1. Applicable Target Plan (latest effective_at < next day midnight)
    targets = (
        db.query(SourceTarget)
        .filter(SourceTarget.effective_at < cutoff)
        .order_by(SourceTarget.effective_at.desc())
        .all()
    )
    tgt = targets[0] if targets else db.query(SourceTarget).order_by(SourceTarget.effective_at.asc()).first()

    baseline_budget = tgt.marketing_budget_inr if tgt else 300000
    people_goal = tgt.identified_external_people_goal if tgt else 3600
    reg_goal = tgt.registration_goal if tgt else 3200
    vis_goal = tgt.unique_external_visitors_goal if tgt else 2200
    target_version = tgt.target_version if tgt else "Attendee revised plan"

    override = db.query(ConstraintOverride).filter(ConstraintOverride.is_active.is_(True)).first()
    has_constraint_override = False
    unique_cap = override.unique_capacity_cap if override else 2600
    daily_cap = override.daily_capacity_cap if override else 1800
    bau_cont = override.bau_continuation_budget_inr if override else 50000

    total_budget = baseline_budget
    if selected_mode == "live" and override:
        if override.total_budget_inr is not None and override.total_budget_inr != baseline_budget:
            total_budget = override.total_budget_inr
            has_constraint_override = True
        if override.identified_people_goal is not None:
            people_goal = override.identified_people_goal
            has_constraint_override = True
        if override.registration_goal is not None:
            reg_goal = override.registration_goal
            has_constraint_override = True
        if override.unique_visitors_goal is not None:
            vis_goal = override.unique_visitors_goal
            has_constraint_override = True

    # 2. External People up to cutoff
    ppl_rows = (
        db.query(SourcePerson)
        .filter(SourcePerson.person_type == "external", SourcePerson.first_seen_at < cutoff)
        .all()
    )
    ext_people = {p.person_id: p for p in ppl_rows}

    # 3. Registrations for external people up to cutoff
    reg_rows = (
        db.query(SourceRegistration)
        .filter(SourceRegistration.registered_at < cutoff)
        .all()
    )
    registrations = {r.registration_id: r for r in reg_rows if r.person_id in ext_people}

    # 4. Latest eligible full-state Registration History per registration_id
    rh_rows = (
        db.query(SourceRegistrationHistory)
        .filter(SourceRegistrationHistory.effective_at < cutoff)
        .order_by(SourceRegistrationHistory.effective_at.asc(), SourceRegistrationHistory.history_id.asc())
        .all()
    )
    latest_reg_status: Dict[str, str] = {}
    for rh in rh_rows:
        if rh.registration_id in registrations:
            latest_reg_status[rh.registration_id] = rh.status

    # 5. Interactions (opt-outs) up to cutoff
    opt_rows = (
        db.query(SourceInteraction)
        .filter(
            SourceInteraction.occurred_at < cutoff,
            SourceInteraction.event_type == "opted_out",
        )
        .all()
    )
    opted_out_people = {r.person_id for r in opt_rows if r.person_id in ext_people}

    # 6. Verified admitted check-ins for external people up to cutoff
    chk_rows = (
        db.query(SourceCheckin)
        .filter(
            SourceCheckin.occurred_at < cutoff,
            SourceCheckin.result == "admitted",
            SourceCheckin.verification == "verified",
        )
        .all()
    )
    verified_admitted = [c for c in chk_rows if c.person_id in ext_people]
    verified_unique_attendees = {c.person_id for c in verified_admitted}
    reg_person_ids = {r.person_id for r in registrations.values()}
    walkin_attendees = verified_unique_attendees - reg_person_ids

    # 7. Daily Marketing + User Spend Adjustments
    dm_rows = (
        db.query(SourceDailyMarketing)
        .filter(SourceDailyMarketing.activity_date <= selected_date)
        .all()
    )
    adjustments: List[SpendAdjustment] = []
    if selected_mode == "live":
        adjustments = (
            db.query(SpendAdjustment)
            .filter(SpendAdjustment.effective_date <= selected_date)
            .order_by(SpendAdjustment.id.asc())
            .all()
        )

    campaign_records = (
        db.query(CampaignRecord)
        .filter(CampaignRecord.is_archived.is_(False))
        .order_by(CampaignRecord.campaign_id.asc())
        .all()
    )
    source_campaigns = {c.campaign_id: c for c in db.query(SourceCampaign).all()}
    meta = {m.key: m.value for m in db.query(SourceMetadata).all()}

    return SnapshotBundle(
        as_of_date=selected_date,
        cutoff_iso=cutoff,
        mode=selected_mode,
        workspace_revision=ws.revision,
        active_scenario=ws.active_scenario,
        target_version=target_version,
        identified_people_goal=people_goal,
        registration_goal=reg_goal,
        unique_visitors_goal=vis_goal,
        total_budget_inr=total_budget,
        baseline_budget_inr=baseline_budget,
        unique_capacity_cap=unique_cap,
        daily_capacity_cap=daily_cap,
        bau_continuation_budget_inr=bau_cont,
        has_user_constraint_override=has_constraint_override,
        has_user_spend_adjustment=len(adjustments) > 0,
        external_people=ext_people,
        registrations=registrations,
        latest_reg_status=latest_reg_status,
        opted_out_people=opted_out_people,
        verified_admitted_checkins=verified_admitted,
        verified_unique_attendees=verified_unique_attendees,
        walkin_attendees=walkin_attendees,
        daily_marketing=dm_rows,
        spend_adjustments=adjustments,
        campaign_records=campaign_records,
        source_campaigns=source_campaigns,
        metadata=meta,
    )

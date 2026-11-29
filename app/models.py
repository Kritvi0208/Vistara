from sqlalchemy import Boolean, Column, Float, Integer, String, Text
from app.database import Base


# ---------------------------------------------------------------------------
# IMMUTABLE SOURCE TABLES (ingested from Attendee Dataset.xlsx)
# ---------------------------------------------------------------------------

class SourceMetadata(Base):
    __tablename__ = "source_metadata"
    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False)


class SourceDictionary(Base):
    __tablename__ = "source_dictionary"
    id = Column(Integer, primary_key=True, autoincrement=True)
    section = Column(String(50), nullable=False)  # read_me | field_guide
    source_table = Column(String(100), nullable=False)
    field = Column(String(100), nullable=False)
    data_type = Column(String(50), nullable=False)
    meaning = Column(Text, nullable=False)


class SourceTarget(Base):
    __tablename__ = "source_targets"
    id = Column(Integer, primary_key=True, autoincrement=True)
    effective_at = Column(String(40), nullable=False, index=True)
    identified_external_people_goal = Column(Integer, nullable=False)
    registration_goal = Column(Integer, nullable=False)
    unique_external_visitors_goal = Column(Integer, nullable=False)
    marketing_budget_inr = Column(Integer, nullable=False)
    target_version = Column(String(120), nullable=False)


class SourceCampaign(Base):
    __tablename__ = "source_campaigns"
    campaign_id = Column(String(30), primary_key=True)
    campaign_name = Column(String(120), nullable=False)
    channel = Column(String(60), nullable=False)
    target_audience = Column(Text, nullable=False)
    objective = Column(Text, nullable=False)
    owner_name = Column(String(100), nullable=False)
    owner_id = Column(String(30), nullable=False)
    created_at = Column(String(40), nullable=False)
    planned_start_at = Column(String(40), nullable=False)
    planned_end_at = Column(String(40), nullable=False)


class SourceDailyMarketing(Base):
    __tablename__ = "source_daily_marketing"
    activity_id = Column(String(60), primary_key=True)
    campaign_id = Column(String(30), nullable=False, index=True)
    campaign_name = Column(String(120), nullable=False)
    owner_id = Column(String(30), nullable=False)
    owner_name = Column(String(100), nullable=False)
    activity_date = Column(String(20), nullable=False, index=True)
    impressions = Column(Integer, nullable=False, default=0)
    clicks = Column(Integer, nullable=False, default=0)
    reported_reach = Column(Integer, nullable=False, default=0)
    landing_page_sessions = Column(Integer, nullable=False, default=0)
    registration_starts = Column(Integer, nullable=False, default=0)
    marketing_spend_inr = Column(Integer, nullable=False, default=0)
    platform = Column(String(100), nullable=False)


class SourcePerson(Base):
    __tablename__ = "source_people"
    person_id = Column(String(40), primary_key=True)
    person_name = Column(String(120), nullable=False)
    person_type = Column(String(30), nullable=False, index=True)
    first_seen_at = Column(String(40), nullable=False, index=True)
    first_touch_source = Column(String(50), nullable=False)
    first_campaign_id = Column(String(30), nullable=False, index=True)
    first_campaign_name = Column(String(120), nullable=False)
    owner_id = Column(String(30), nullable=False)
    owner_name = Column(String(100), nullable=False)


class SourceInteraction(Base):
    __tablename__ = "source_interactions"
    interaction_id = Column(String(40), primary_key=True)
    person_id = Column(String(40), nullable=False, index=True)
    person_name = Column(String(120), nullable=False)
    campaign_id = Column(String(30), nullable=False, index=True)
    campaign_name = Column(String(120), nullable=False)
    owner_id = Column(String(30), nullable=False)
    owner_name = Column(String(100), nullable=False)
    occurred_at = Column(String(40), nullable=False, index=True)
    event_type = Column(String(60), nullable=False, index=True)
    detail = Column(Text, nullable=False)


class SourceRegistration(Base):
    __tablename__ = "source_registrations"
    registration_id = Column(String(40), primary_key=True)
    person_id = Column(String(40), nullable=False, index=True)
    person_name = Column(String(120), nullable=False)
    campaign_id = Column(String(30), nullable=False, index=True)
    campaign_name = Column(String(120), nullable=False)
    owner_id = Column(String(30), nullable=False)
    owner_name = Column(String(100), nullable=False)
    registered_at = Column(String(40), nullable=False, index=True)


class SourceRegistrationHistory(Base):
    __tablename__ = "source_registration_history"
    history_id = Column(String(40), primary_key=True)
    registration_id = Column(String(40), nullable=False, index=True)
    person_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(30), nullable=False, index=True)
    campaign_name = Column(String(120), nullable=False)
    owner_id = Column(String(30), nullable=False)
    owner_name = Column(String(100), nullable=False)
    effective_at = Column(String(40), nullable=False, index=True)
    status = Column(String(30), nullable=False, index=True)


class SourceCheckin(Base):
    __tablename__ = "source_checkins"
    event_id = Column(String(40), primary_key=True)
    person_id = Column(String(40), nullable=False, index=True)
    person_name = Column(String(120), nullable=False)
    registration_id = Column(String(40), nullable=False)
    campaign_id = Column(String(30), nullable=False, index=True)
    campaign_name = Column(String(120), nullable=False)
    owner_id = Column(String(30), nullable=False)
    owner_name = Column(String(100), nullable=False)
    occurred_at = Column(String(40), nullable=False, index=True)
    result = Column(String(30), nullable=False, index=True)
    verification = Column(String(30), nullable=False, index=True)
    source = Column(String(30), nullable=False)


# ---------------------------------------------------------------------------
# MUTABLE WORKSPACE TABLES (persisted edits, resettable to baseline)
# ---------------------------------------------------------------------------

class WorkspaceState(Base):
    __tablename__ = "workspaces"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, default="Vistara")
    snapshot_date = Column(String(20), nullable=False, default="2025-03-15")
    mode = Column(String(20), nullable=False, default="live")  # baseline | live
    revision = Column(Integer, nullable=False, default=1)
    active_scenario = Column(String(30), nullable=False, default="base")
    updated_at = Column(String(40), nullable=False)


class CampaignRecord(Base):
    __tablename__ = "campaign_records"
    campaign_id = Column(String(30), primary_key=True)
    campaign_name = Column(String(120), nullable=False)
    record_kind = Column(String(30), nullable=False, default="historical_channel")
    # historical_channel | growth_bet | custom_campaign
    channel = Column(String(60), nullable=False)
    mechanism = Column(String(120), nullable=False, default="acquisition")
    target_audience = Column(Text, nullable=False, default="")
    objective = Column(Text, nullable=False, default="")
    owner_id = Column(String(30), nullable=False, default="T01")
    owner_name = Column(String(100), nullable=False, default="Growth Lead")
    planned_budget_inr = Column(Integer, nullable=False, default=0)
    status = Column(String(30), nullable=False, default="active")
    # active | planned | paused | scaled | stopped | archived
    planned_start_at = Column(String(40), nullable=False, default="2025-03-15")
    planned_end_at = Column(String(40), nullable=False, default="2025-04-13")
    # Weighted prioritization scores (1-5)
    score_impact = Column(Float, nullable=False, default=3.0)
    score_efficiency = Column(Float, nullable=False, default=3.0)
    score_confidence = Column(Float, nullable=False, default=3.0)
    score_speed = Column(Float, nullable=False, default=3.0)
    score_feasibility = Column(Float, nullable=False, default=3.0)
    expected_incremental_attendees = Column(Integer, nullable=False, default=0)
    # Modelled levers (planning assumptions) that link a growth bet to the cohort simulator.
    lever_show_up_pp = Column(Float, nullable=False, default=0.0)      # e.g. 0.05 = +5 pp show-up
    lever_recovered = Column(Integer, nullable=False, default=0)       # extra interested/waitlisted confirmations
    lever_existing_unreg = Column(Integer, nullable=False, default=0)  # extra existing unregistered -> registrations
    lever_new_leads = Column(Integer, nullable=False, default=0)       # new identified prospects
    is_archived = Column(Boolean, nullable=False, default=False)
    notes = Column(Text, nullable=False, default="")
    updated_at = Column(String(40), nullable=False)


class SpendAdjustment(Base):
    __tablename__ = "spend_adjustments"
    id = Column(Integer, primary_key=True, autoincrement=True)
    campaign_id = Column(String(30), nullable=False, index=True)
    effective_date = Column(String(20), nullable=False, index=True)
    delta_spend_inr = Column(Integer, nullable=False)
    delta_impressions = Column(Integer, nullable=False, default=0)
    delta_clicks = Column(Integer, nullable=False, default=0)
    # Optional user-logged funnel corrections (aggregate counts, not person-level records)
    delta_identified = Column(Integer, nullable=False, default=0)
    delta_registrations = Column(Integer, nullable=False, default=0)
    delta_confirmed = Column(Integer, nullable=False, default=0)
    delta_attendees = Column(Integer, nullable=False, default=0)
    reason = Column(Text, nullable=False, default="")
    origin = Column(String(30), nullable=False, default="user")
    created_at = Column(String(40), nullable=False)


class ConstraintOverride(Base):
    __tablename__ = "constraint_overrides"
    id = Column(Integer, primary_key=True, autoincrement=True)
    is_active = Column(Boolean, nullable=False, default=True)
    total_budget_inr = Column(Integer, nullable=True)
    identified_people_goal = Column(Integer, nullable=True)
    registration_goal = Column(Integer, nullable=True)
    unique_visitors_goal = Column(Integer, nullable=True)
    unique_capacity_cap = Column(Integer, nullable=False, default=2600)
    daily_capacity_cap = Column(Integer, nullable=False, default=1800)
    bau_continuation_budget_inr = Column(Integer, nullable=False, default=50000)
    notes = Column(Text, nullable=False, default="")
    updated_at = Column(String(40), nullable=False)


class ScenarioConfig(Base):
    __tablename__ = "scenario_configs"
    scenario_key = Column(String(30), primary_key=True)  # no_new_bets | base | stretch | custom
    label = Column(String(80), nullable=False)
    existing_retain_rate = Column(Float, nullable=False, default=0.95)
    recovered_confirmations = Column(Integer, nullable=False, default=90)
    existing_unreg_converted = Column(Integer, nullable=False, default=400)
    existing_confirm_rate = Column(Float, nullable=False, default=0.85)
    new_bau_people = Column(Integer, nullable=False, default=1200)
    new_bets_people = Column(Integer, nullable=False, default=450)
    new_reg_rate = Column(Float, nullable=False, default=0.70)
    bau_confirm_rate = Column(Float, nullable=False, default=0.85)
    bets_confirm_rate = Column(Float, nullable=False, default=0.90)
    show_up_rate = Column(Float, nullable=False, default=0.85)
    walk_ins = Column(Integer, nullable=False, default=75)
    bets_budget_inr = Column(Integer, nullable=False, default=60000)
    bau_budget_inr = Column(Integer, nullable=False, default=50000)
    updated_at = Column(String(40), nullable=False)


class TaskItem(Base):
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=False, default="")
    campaign_id = Column(String(30), nullable=False, default="GENERAL", index=True)
    owner_id = Column(String(30), nullable=False, default="T01")
    owner_name = Column(String(100), nullable=False, default="Growth Lead")
    due_date = Column(String(20), nullable=False)
    priority = Column(String(20), nullable=False, default="medium")
    status = Column(String(20), nullable=False, default="todo")
    source = Column(String(30), nullable=False, default="manual")
    created_at = Column(String(40), nullable=False)
    updated_at = Column(String(40), nullable=False)


class ExperimentItem(Base):
    __tablename__ = "experiments"
    id = Column(String(30), primary_key=True)
    name = Column(String(120), nullable=False)
    campaign_id = Column(String(30), nullable=False, index=True)
    hypothesis = Column(Text, nullable=False)
    early_indicator = Column(String(160), nullable=False)
    metric_type = Column(String(30), nullable=False)  # lift_pp | conversion_pct | cost_per_attendee
    metric_unit = Column(String(20), nullable=False)
    scale_threshold = Column(Float, nullable=False)
    stop_threshold = Column(Float, nullable=False)
    higher_is_better = Column(Boolean, nullable=False, default=True)
    min_sample_size = Column(Integer, nullable=False, default=100)
    min_sample_unit = Column(String(40), nullable=False, default="people_per_arm")
    control_size = Column(Integer, nullable=False, default=0)
    treatment_size = Column(Integer, nullable=False, default=0)
    observed_value = Column(Float, nullable=True)
    status = Column(String(20), nullable=False, default="running")
    biggest_risk = Column(Text, nullable=False, default="")
    corrective_action = Column(Text, nullable=False, default="")
    notes = Column(Text, nullable=False, default="")
    updated_at = Column(String(40), nullable=False)


class ActionRequest(Base):
    __tablename__ = "action_requests"
    id = Column(String(64), primary_key=True)
    conversation_id = Column(String(64), nullable=False, index=True)
    workspace_revision = Column(Integer, nullable=False)
    action_type = Column(String(50), nullable=False)
    summary = Column(Text, nullable=False)
    payload_json = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, default="pending")
    result_json = Column(Text, nullable=True)
    created_at = Column(String(40), nullable=False)
    resolved_at = Column(String(40), nullable=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(String(64), nullable=False, index=True)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    tool_trace_json = Column(Text, nullable=True)
    pending_action_id = Column(String(64), nullable=True)
    created_at = Column(String(40), nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(String(60), nullable=False)
    operation = Column(String(30), nullable=False)
    old_value_json = Column(Text, nullable=True)
    new_value_json = Column(Text, nullable=True)
    actor = Column(String(40), nullable=False, default="user")
    created_at = Column(String(40), nullable=False)

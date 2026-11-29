from datetime import datetime
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
EVENT_START = "2025-04-12"


def _valid_date(v: Optional[str]) -> Optional[str]:
    if v is None:
        return v
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"'{v}' is not a valid calendar date (YYYY-MM-DD)") from exc
    return v


class SnapshotUpdateRequest(BaseModel):
    snapshot_date: str = Field(..., pattern=DATE_PATTERN)
    mode: Optional[Literal["baseline", "live"]] = None

    _d = field_validator("snapshot_date")(_valid_date)


class _CampaignLevers(BaseModel):
    lever_show_up_pp: Optional[float] = Field(default=None, ge=0.0, le=0.20)
    lever_recovered: Optional[int] = Field(default=None, ge=0, le=5000)
    lever_existing_unreg: Optional[int] = Field(default=None, ge=0, le=5000)
    lever_new_leads: Optional[int] = Field(default=None, ge=0, le=50000)


class CampaignCreateRequest(_CampaignLevers):
    campaign_name: str = Field(..., min_length=2, max_length=120)
    record_kind: Literal["growth_bet", "custom_campaign"] = "custom_campaign"
    channel: str = Field(..., min_length=2, max_length=60)
    mechanism: str = Field(default="acquisition", max_length=120)
    target_audience: str = Field(default="", max_length=500)
    objective: str = Field(default="", max_length=1000)
    owner_name: str = Field(default="Riya Kapoor", min_length=2, max_length=100)
    owner_id: Optional[str] = Field(default=None, max_length=30)
    planned_budget_inr: int = Field(default=0, ge=0, le=10_000_000)
    status: Literal["active", "planned", "paused", "scaled", "stopped"] = "planned"
    planned_start_at: str = Field(default="2025-03-15", pattern=DATE_PATTERN)
    planned_end_at: str = Field(default="2025-04-13", pattern=DATE_PATTERN)
    score_impact: float = Field(default=3.0, ge=1.0, le=5.0)
    score_efficiency: float = Field(default=3.0, ge=1.0, le=5.0)
    score_confidence: float = Field(default=3.0, ge=1.0, le=5.0)
    score_speed: float = Field(default=3.0, ge=1.0, le=5.0)
    score_feasibility: float = Field(default=3.0, ge=1.0, le=5.0)
    expected_incremental_attendees: int = Field(default=0, ge=0, le=100000)
    notes: str = Field(default="", max_length=2000)

    _d1 = field_validator("planned_start_at", "planned_end_at")(_valid_date)

    @model_validator(mode="after")
    def _order(self):
        if self.planned_end_at < self.planned_start_at:
            raise ValueError("planned_end_at must be on or after planned_start_at")
        return self


class CampaignPatchRequest(_CampaignLevers):
    campaign_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    channel: Optional[str] = Field(default=None, min_length=2, max_length=60)
    target_audience: Optional[str] = Field(default=None, max_length=500)
    objective: Optional[str] = Field(default=None, max_length=1000)
    owner_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    owner_id: Optional[str] = Field(default=None, max_length=30)
    planned_budget_inr: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    status: Optional[Literal["active", "planned", "paused", "scaled", "stopped", "archived"]] = None
    planned_start_at: Optional[str] = Field(default=None, pattern=DATE_PATTERN)
    planned_end_at: Optional[str] = Field(default=None, pattern=DATE_PATTERN)
    score_impact: Optional[float] = Field(default=None, ge=1.0, le=5.0)
    score_efficiency: Optional[float] = Field(default=None, ge=1.0, le=5.0)
    score_confidence: Optional[float] = Field(default=None, ge=1.0, le=5.0)
    score_speed: Optional[float] = Field(default=None, ge=1.0, le=5.0)
    score_feasibility: Optional[float] = Field(default=None, ge=1.0, le=5.0)
    expected_incremental_attendees: Optional[int] = Field(default=None, ge=0, le=100000)
    notes: Optional[str] = Field(default=None, max_length=2000)

    _d1 = field_validator("planned_start_at", "planned_end_at")(_valid_date)


class SpendAdjustmentCreateRequest(BaseModel):
    """A user-logged correction to actuals for one campaign on one date (live mode only)."""
    campaign_id: str = Field(..., min_length=2, max_length=30)
    effective_date: str = Field(..., pattern=DATE_PATTERN)
    delta_spend_inr: int = Field(default=0, ge=-1_000_000, le=1_000_000)
    delta_impressions: int = Field(default=0, ge=-10_000_000, le=10_000_000)
    delta_clicks: int = Field(default=0, ge=-1_000_000, le=1_000_000)
    delta_identified: int = Field(default=0, ge=-10_000, le=10_000)
    delta_registrations: int = Field(default=0, ge=-10_000, le=10_000)
    delta_confirmed: int = Field(default=0, ge=-10_000, le=10_000)
    delta_attendees: int = Field(default=0, ge=-10_000, le=10_000)
    reason: str = Field(..., min_length=3, max_length=500)

    _d = field_validator("effective_date")(_valid_date)

    @model_validator(mode="after")
    def _check(self):
        deltas = (self.delta_spend_inr, self.delta_impressions, self.delta_clicks, self.delta_identified,
                  self.delta_registrations, self.delta_confirmed, self.delta_attendees)
        if not any(deltas):
            raise ValueError("At least one delta must be non-zero")
        if self.delta_attendees and self.effective_date < EVENT_START:
            raise ValueError("Attendee adjustments can only be dated on or after the festival start (2025-04-12)")
        return self


class ConstraintPatchRequest(BaseModel):
    total_budget_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    identified_people_goal: Optional[int] = Field(default=None, ge=0)
    registration_goal: Optional[int] = Field(default=None, ge=0)
    unique_visitors_goal: Optional[int] = Field(default=None, ge=0)
    unique_capacity_cap: Optional[int] = Field(default=None, ge=100, le=100000)
    daily_capacity_cap: Optional[int] = Field(default=None, ge=100, le=100000)
    bau_continuation_budget_inr: Optional[int] = Field(default=None, ge=0)
    notes: Optional[str] = Field(default=None, max_length=1000)


class SimulationRequest(BaseModel):
    preset: Optional[Literal["no_new_bets", "base", "stretch", "custom"]] = None
    existing_retain_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    recovered_confirmations: Optional[int] = Field(default=None, ge=0, le=100000)
    existing_unreg_converted: Optional[int] = Field(default=None, ge=0, le=100000)
    existing_confirm_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    new_bau_people: Optional[int] = Field(default=None, ge=0, le=1000000)
    new_bets_people: Optional[int] = Field(default=None, ge=0, le=1000000)
    new_reg_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    bau_confirm_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    bets_confirm_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    show_up_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    walk_ins: Optional[int] = Field(default=None, ge=0, le=100000)
    capacity_cap: Optional[int] = Field(default=None, ge=100, le=100000)
    daily_cap: Optional[int] = Field(default=None, ge=100, le=100000)
    total_budget_override_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    bau_budget_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    bets_budget_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    as_of: Optional[str] = Field(default=None, pattern=DATE_PATTERN)

    _d = field_validator("as_of")(_valid_date)


class TaskCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    campaign_id: str = Field(default="GENERAL", max_length=30)
    owner_name: str = Field(default="Riya Kapoor", min_length=2, max_length=100)
    owner_id: Optional[str] = Field(default=None, max_length=30)
    due_date: str = Field(..., pattern=DATE_PATTERN)
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    status: Literal["todo", "in_progress", "blocked", "done"] = "todo"

    _d = field_validator("due_date")(_valid_date)


class TaskPatchRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    campaign_id: Optional[str] = Field(default=None, max_length=30)
    owner_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    owner_id: Optional[str] = Field(default=None, max_length=30)
    due_date: Optional[str] = Field(default=None, pattern=DATE_PATTERN)
    priority: Optional[Literal["low", "medium", "high", "critical"]] = None
    status: Optional[Literal["todo", "in_progress", "blocked", "done"]] = None

    _d = field_validator("due_date")(_valid_date)


class ExperimentPatchRequest(BaseModel):
    control_size: Optional[int] = Field(default=None, ge=0, le=1_000_000)
    treatment_size: Optional[int] = Field(default=None, ge=0, le=1_000_000)
    observed_value: Optional[float] = Field(default=None, ge=-1_000_000, le=1_000_000)
    clear_observation: bool = False
    status: Optional[Literal["planned", "running", "paused", "scaled", "stopped"]] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    conversation_id: str = Field(default="default", min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    as_of: Optional[str] = Field(default=None, pattern=DATE_PATTERN)

    _d = field_validator("as_of")(_valid_date)


class ActionResolveResponse(BaseModel):
    action_id: str
    status: str
    workspace_revision: int
    message: str
    result: Optional[Dict[str, Any]] = None

import json
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    AuditLog,
    CampaignRecord,
    ConstraintOverride,
    ExperimentItem,
    ScenarioConfig,
    SpendAdjustment,
    TaskItem,
)
from app.schemas import (
    CampaignCreateRequest,
    CampaignPatchRequest,
    ConstraintPatchRequest,
    ExperimentPatchRequest,
    SimulationRequest,
    SpendAdjustmentCreateRequest,
    TaskCreateRequest,
    TaskPatchRequest,
)
from app.services.ingestion import now_ist_iso, seed_mutable_workspace
from app.services.prioritization import evaluate_experiment_gate
from app.services.simulation import PARAM_FIELDS, compare_scenarios, run_simulation
from app.services.snapshots import get_workspace
from app.services.team import resolve_owner, team_directory

router = APIRouter(prefix="/api", tags=["workspace"])


def require_live(db: Session = Depends(get_db)) -> None:
    """Writes are only allowed in live mode; baseline mode is a read-only view of the source data."""
    if get_workspace(db).mode != "live":
        raise HTTPException(status_code=409, detail="Workspace is in Baseline (read-only) mode. Switch to Live mode to make changes.")


def _bump_revision(db: Session, entity_type: str, entity_id: str, operation: str, old_val, new_val, actor: str = "user") -> int:
    ws = get_workspace(db)
    ws.revision += 1
    ws.updated_at = now_ist_iso()
    db.add(AuditLog(
        entity_type=entity_type,
        entity_id=str(entity_id),
        operation=operation,
        old_value_json=json.dumps(old_val, default=str) if old_val is not None else None,
        new_value_json=json.dumps(new_val, default=str) if new_val is not None else None,
        actor=actor,
        created_at=ws.updated_at,
    ))
    db.commit()
    return ws.revision


def _owner(name: Optional[str], owner_id: Optional[str]):
    if owner_id:
        res = resolve_owner(owner_id)
        if res:
            return res
    res = resolve_owner(name) if name else None
    if not res:
        raise HTTPException(status_code=422, detail=f"Unknown owner '{name or owner_id}'. Use a team member from /api/team.")
    return res


def _campaign_exists(db: Session, cid: str) -> bool:
    return cid == "GENERAL" or db.query(CampaignRecord).filter(CampaignRecord.campaign_id == cid).first() is not None


# ---------------------------------------------------------------- team
@router.get("/team")
def get_team(db: Session = Depends(get_db)):
    return {"team": team_directory(db)}


# ---------------------------------------------------------------- campaigns
@router.post("/campaigns", dependencies=[Depends(require_live)])
def create_campaign(req: CampaignCreateRequest, db: Session = Depends(get_db)):
    n = db.query(CampaignRecord).filter(CampaignRecord.record_kind == "custom_campaign").count() + 1
    new_id = f"N{n:02d}"
    while db.query(CampaignRecord).filter(CampaignRecord.campaign_id == new_id).first():
        n += 1
        new_id = f"N{n:02d}"
    oid, oname = _owner(req.owner_name, req.owner_id)
    data = req.model_dump(exclude={"owner_id", "owner_name"})
    for lever in ("lever_show_up_pp", "lever_recovered", "lever_existing_unreg", "lever_new_leads"):
        if data.get(lever) is None:
            data[lever] = 0
    rec = CampaignRecord(campaign_id=new_id, owner_id=oid, owner_name=oname, updated_at=now_ist_iso(), **data)
    db.add(rec)
    db.flush()
    rev = _bump_revision(db, "campaign", new_id, "create", None, {**data, "owner_name": oname})
    return {"campaign_id": new_id, "workspace_revision": rev}


@router.patch("/campaigns/{campaign_id}", dependencies=[Depends(require_live)])
def patch_campaign(campaign_id: str, req: CampaignPatchRequest, db: Session = Depends(get_db)):
    rec = db.query(CampaignRecord).filter(CampaignRecord.campaign_id == campaign_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found")
    updates = req.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=422, detail="No fields to update")
    if "owner_name" in updates or "owner_id" in updates:
        oid, oname = _owner(updates.get("owner_name"), updates.get("owner_id"))
        updates["owner_id"], updates["owner_name"] = oid, oname
    if updates.get("status") == "archived" and rec.record_kind == "historical_channel":
        raise HTTPException(status_code=400, detail="Historical channels cannot be archived; pause them instead.")
    start = updates.get("planned_start_at", rec.planned_start_at)
    end = updates.get("planned_end_at", rec.planned_end_at)
    if end < start:
        raise HTTPException(status_code=422, detail="planned_end_at must be on or after planned_start_at")
    old_val = {k: getattr(rec, k) for k in updates}
    for k, v in updates.items():
        setattr(rec, k, v)
    if updates.get("status") == "archived":
        rec.is_archived = True
    rec.updated_at = now_ist_iso()
    rev = _bump_revision(db, "campaign", campaign_id, "update", old_val, updates)
    return {"campaign_id": campaign_id, "workspace_revision": rev, "updated": updates}


@router.delete("/campaigns/{campaign_id}", dependencies=[Depends(require_live)])
def archive_campaign(campaign_id: str, db: Session = Depends(get_db)):
    rec = db.query(CampaignRecord).filter(CampaignRecord.campaign_id == campaign_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found")
    if rec.record_kind == "historical_channel":
        raise HTTPException(status_code=400, detail="Historical channels cannot be deleted; pause them or edit planned budgets instead.")
    rec.is_archived = True
    rec.status = "archived"
    rec.updated_at = now_ist_iso()
    rev = _bump_revision(db, "campaign", campaign_id, "archive", {"is_archived": False}, {"is_archived": True})
    return {"campaign_id": campaign_id, "archived": True, "workspace_revision": rev}


# ---------------------------------------------------------------- data adjustments
def _adj_dict(a: SpendAdjustment):
    return {
        "id": a.id, "campaign_id": a.campaign_id, "effective_date": a.effective_date,
        "delta_spend_inr": a.delta_spend_inr, "delta_impressions": a.delta_impressions, "delta_clicks": a.delta_clicks,
        "delta_identified": a.delta_identified, "delta_registrations": a.delta_registrations,
        "delta_confirmed": a.delta_confirmed, "delta_attendees": a.delta_attendees,
        "reason": a.reason, "origin": a.origin, "created_at": a.created_at,
    }


@router.get("/adjustments")
def list_adjustments(db: Session = Depends(get_db)):
    rows = db.query(SpendAdjustment).order_by(SpendAdjustment.id.desc()).all()
    return {"adjustments": [_adj_dict(a) for a in rows]}


@router.post("/adjustments", dependencies=[Depends(require_live)])
def create_adjustment(req: SpendAdjustmentCreateRequest, db: Session = Depends(get_db)):
    if not db.query(CampaignRecord).filter(CampaignRecord.campaign_id == req.campaign_id).first():
        raise HTTPException(status_code=404, detail=f"Campaign '{req.campaign_id}' not found")
    adj = SpendAdjustment(**req.model_dump(), origin="user", created_at=now_ist_iso())
    db.add(adj)
    db.flush()
    rev = _bump_revision(db, "data_adjustment", adj.id, "create", None, req.model_dump())
    return {"id": adj.id, "workspace_revision": rev}


@router.delete("/adjustments/{adj_id}", dependencies=[Depends(require_live)])
def delete_adjustment(adj_id: int, db: Session = Depends(get_db)):
    adj = db.query(SpendAdjustment).filter(SpendAdjustment.id == adj_id).first()
    if not adj:
        raise HTTPException(status_code=404, detail=f"Adjustment {adj_id} not found")
    old = _adj_dict(adj)
    db.delete(adj)
    rev = _bump_revision(db, "data_adjustment", adj_id, "delete", old, None)
    return {"deleted": True, "id": adj_id, "workspace_revision": rev}


# ---------------------------------------------------------------- constraints
@router.get("/constraints")
def get_constraints(db: Session = Depends(get_db)):
    ov = db.query(ConstraintOverride).filter(ConstraintOverride.is_active.is_(True)).first()
    if not ov:
        return {}
    return {
        "total_budget_inr": ov.total_budget_inr,
        "identified_people_goal": ov.identified_people_goal,
        "registration_goal": ov.registration_goal,
        "unique_visitors_goal": ov.unique_visitors_goal,
        "unique_capacity_cap": ov.unique_capacity_cap,
        "daily_capacity_cap": ov.daily_capacity_cap,
        "bau_continuation_budget_inr": ov.bau_continuation_budget_inr,
        "notes": ov.notes,
        "updated_at": ov.updated_at,
    }


@router.patch("/constraints", dependencies=[Depends(require_live)])
def update_constraints(req: ConstraintPatchRequest, db: Session = Depends(get_db)):
    ov = db.query(ConstraintOverride).filter(ConstraintOverride.is_active.is_(True)).first()
    if not ov:
        raise HTTPException(status_code=404, detail="Active constraint row missing")
    updates = req.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=422, detail="No fields to update")
    old_val = {k: getattr(ov, k) for k in updates}
    for k, v in updates.items():
        setattr(ov, k, v)
    ov.updated_at = now_ist_iso()
    rev = _bump_revision(db, "constraints", ov.id, "update", old_val, updates)
    return {"workspace_revision": rev, "constraints": get_constraints(db)}


# ---------------------------------------------------------------- simulator
@router.post("/simulate")
def simulate_endpoint(req: SimulationRequest, db: Session = Depends(get_db)):
    return run_simulation(db, req)


@router.get("/scenarios/compare")
def compare_endpoint(
    as_of: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
):
    return compare_scenarios(db, ["no_new_bets", "base", "stretch"], as_of=as_of)


@router.post("/scenarios/apply", dependencies=[Depends(require_live)])
def apply_scenario(req: SimulationRequest, db: Session = Depends(get_db)):
    ws = get_workspace(db)
    overridden = any(getattr(req, f) is not None for f in PARAM_FIELDS + ("bau_budget_inr", "bets_budget_inr"))
    preset = req.preset or ("custom" if overridden else ws.active_scenario)
    sim_out = run_simulation(db, req)
    if preset == "custom" or overridden:
        inp = sim_out["inputs"]
        ts = now_ist_iso()
        cfg = db.query(ScenarioConfig).filter(ScenarioConfig.scenario_key == "custom").first()
        if not cfg:
            cfg = ScenarioConfig(scenario_key="custom", label="Custom applied scenario", updated_at=ts)
            db.add(cfg)
        for f in PARAM_FIELDS + ("bau_budget_inr", "bets_budget_inr"):
            setattr(cfg, f, inp[f])
        cfg.updated_at = ts
        ws.active_scenario = "custom"
    else:
        ws.active_scenario = preset

    ov = db.query(ConstraintOverride).filter(ConstraintOverride.is_active.is_(True)).first()
    if ov:
        if req.capacity_cap is not None:
            ov.unique_capacity_cap = req.capacity_cap
        if req.daily_cap is not None:
            ov.daily_capacity_cap = req.daily_cap
        if req.total_budget_override_inr is not None:
            ov.total_budget_inr = req.total_budget_override_inr
        if req.bau_budget_inr is not None:
            ov.bau_continuation_budget_inr = req.bau_budget_inr
        ov.updated_at = now_ist_iso()

    rev = _bump_revision(db, "scenario", ws.active_scenario, "apply", None, req.model_dump(exclude_none=True))
    return {"active_scenario": ws.active_scenario, "workspace_revision": rev,
            "simulation": run_simulation(db, SimulationRequest(preset=ws.active_scenario, as_of=req.as_of))}


# ---------------------------------------------------------------- tasks
def _task_dict(t: TaskItem, snap: str):
    horizon = (datetime.strptime(snap, "%Y-%m-%d") + timedelta(days=7)).strftime("%Y-%m-%d")
    open_ = t.status != "done"
    return {
        "id": t.id, "title": t.title, "description": t.description, "campaign_id": t.campaign_id,
        "owner_id": t.owner_id, "owner_name": t.owner_name, "due_date": t.due_date, "priority": t.priority,
        "status": t.status, "source": t.source, "created_at": t.created_at, "updated_at": t.updated_at,
        "is_overdue": open_ and t.due_date < snap,
        "is_upcoming": open_ and snap <= t.due_date <= horizon,
    }


@router.get("/tasks")
def list_tasks(
    campaign_id: Optional[str] = Query(default=None),
    owner_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    snap = get_workspace(db).snapshot_date
    q = db.query(TaskItem)
    if campaign_id:
        q = q.filter(TaskItem.campaign_id == campaign_id)
    if owner_id:
        q = q.filter(TaskItem.owner_id == owner_id)
    if status:
        q = q.filter(TaskItem.status == status)
    rows = [_task_dict(t, snap) for t in q.order_by(TaskItem.due_date.asc(), TaskItem.id.desc()).all()]
    return {
        "snapshot_date": snap,
        "summary": {
            "total": len(rows),
            "done": sum(1 for r in rows if r["status"] == "done"),
            "overdue": sum(1 for r in rows if r["is_overdue"]),
            "upcoming_7d": sum(1 for r in rows if r["is_upcoming"]),
            "completion_pct": round(sum(1 for r in rows if r["status"] == "done") / len(rows) * 100, 1) if rows else None,
        },
        "tasks": rows,
    }


@router.post("/tasks", dependencies=[Depends(require_live)])
def create_task(req: TaskCreateRequest, db: Session = Depends(get_db)):
    if not _campaign_exists(db, req.campaign_id):
        raise HTTPException(status_code=422, detail=f"Campaign '{req.campaign_id}' does not exist")
    oid, oname = _owner(req.owner_name, req.owner_id)
    ts = now_ist_iso()
    t = TaskItem(
        title=req.title.strip(), description=req.description, campaign_id=req.campaign_id,
        owner_id=oid, owner_name=oname, due_date=req.due_date, priority=req.priority,
        status=req.status, source="manual", created_at=ts, updated_at=ts,
    )
    db.add(t)
    db.flush()
    rev = _bump_revision(db, "task", t.id, "create", None, {**req.model_dump(), "owner_name": oname})
    return {"id": t.id, "workspace_revision": rev}


@router.patch("/tasks/{task_id}", dependencies=[Depends(require_live)])
def patch_task(task_id: int, req: TaskPatchRequest, db: Session = Depends(get_db)):
    t = db.query(TaskItem).filter(TaskItem.id == task_id).first()
    if not t:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    updates = req.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=422, detail="No fields to update")
    if "campaign_id" in updates and not _campaign_exists(db, updates["campaign_id"]):
        raise HTTPException(status_code=422, detail=f"Campaign '{updates['campaign_id']}' does not exist")
    if "owner_name" in updates or "owner_id" in updates:
        updates["owner_id"], updates["owner_name"] = _owner(updates.get("owner_name"), updates.get("owner_id"))
    old_val = {k: getattr(t, k) for k in updates}
    for k, v in updates.items():
        setattr(t, k, v)
    t.updated_at = now_ist_iso()
    rev = _bump_revision(db, "task", task_id, "update", old_val, updates)
    return {"id": task_id, "workspace_revision": rev, "updated": updates}


@router.delete("/tasks/{task_id}", dependencies=[Depends(require_live)])
def delete_task(task_id: int, db: Session = Depends(get_db)):
    t = db.query(TaskItem).filter(TaskItem.id == task_id).first()
    if not t:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    title = t.title
    db.delete(t)
    rev = _bump_revision(db, "task", task_id, "delete", {"title": title}, None)
    return {"deleted": True, "id": task_id, "workspace_revision": rev}


# ---------------------------------------------------------------- experiments
@router.get("/experiments")
def list_experiments(campaign_id: Optional[str] = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(ExperimentItem)
    if campaign_id:
        q = q.filter(ExperimentItem.campaign_id == campaign_id)
    return {"experiments": [evaluate_experiment_gate(e) for e in q.order_by(ExperimentItem.id.asc()).all()]}


@router.patch("/experiments/{exp_id}", dependencies=[Depends(require_live)])
def patch_experiment(exp_id: str, req: ExperimentPatchRequest, db: Session = Depends(get_db)):
    exp = db.query(ExperimentItem).filter(ExperimentItem.id == exp_id).first()
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment '{exp_id}' not found")
    updates = req.model_dump(exclude_none=True, exclude={"clear_observation"})
    if req.clear_observation:
        updates["observed_value"] = None
    if not updates and not req.clear_observation:
        raise HTTPException(status_code=422, detail="No fields to update")
    old_val = {k: getattr(exp, k) for k in updates}
    for k, v in updates.items():
        setattr(exp, k, v)
    exp.updated_at = now_ist_iso()
    rev = _bump_revision(db, "experiment", exp_id, "update", old_val, updates)
    return {"workspace_revision": rev, "experiment": evaluate_experiment_gate(exp)}


# ---------------------------------------------------------------- audit & reset
@router.get("/audit")
def get_audit_log(limit: int = Query(default=50, ge=1, le=500), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
    return {
        "entries": [
            {
                "id": a.id, "entity_type": a.entity_type, "entity_id": a.entity_id, "operation": a.operation,
                "old_value": json.loads(a.old_value_json) if a.old_value_json else None,
                "new_value": json.loads(a.new_value_json) if a.new_value_json else None,
                "actor": a.actor, "created_at": a.created_at,
            }
            for a in rows
        ]
    }


@router.post("/reset")
def reset_workspace(db: Session = Depends(get_db)):
    ws = seed_mutable_workspace(db, reset=True)
    return {"reset": True, "snapshot_date": ws.snapshot_date, "mode": ws.mode, "workspace_revision": ws.revision}

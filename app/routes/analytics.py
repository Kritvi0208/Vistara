import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SourceDictionary, SourceMetadata
from app.schemas import SnapshotUpdateRequest
from app.services.analytics import (
    compute_campaign_detail,
    compute_campaigns,
    compute_overview,
    compute_trends,
)
from app.services.alerts import compute_alerts
from app.services.diagnostics import compute_diagnostics
from app.services.quality import compute_data_quality, workspace_info
from app.services.ingestion import now_ist_iso
from app.services.snapshots import build_snapshot_bundle, get_workspace, validate_as_of_date

router = APIRouter(prefix="/api", tags=["analytics"])
DATE_RE = r"^\d{4}-\d{2}-\d{2}$"


@router.get("/snapshot")
def get_snapshot(
    as_of: Optional[str] = Query(default=None, pattern=DATE_RE),
    mode: Optional[str] = Query(default=None, pattern="^(baseline|live)$"),
    db: Session = Depends(get_db),
):
    bundle = build_snapshot_bundle(db, as_of_date=as_of, mode=mode)
    return {
        "snapshot_date": bundle.as_of_date,
        "mode": bundle.mode,
        "workspace_revision": bundle.workspace_revision,
        "active_scenario": bundle.active_scenario,
        "target_version": bundle.target_version,
        "targets": {
            "identified_external_people_goal": bundle.identified_people_goal,
            "registration_goal": bundle.registration_goal,
            "unique_external_visitors_goal": bundle.unique_visitors_goal,
            "marketing_budget_inr": bundle.total_budget_inr,
            "unique_capacity_cap": bundle.unique_capacity_cap,
            "daily_capacity_cap": bundle.daily_capacity_cap,
        },
        "history_range": {
            "start": bundle.metadata.get("history_start", "2025-01-15"),
            "end": bundle.metadata.get("history_end", "2025-04-20"),
        },
    }


@router.post("/snapshot")
def update_snapshot(req: SnapshotUpdateRequest, db: Session = Depends(get_db)):
    ws = get_workspace(db)
    ws.snapshot_date = validate_as_of_date(req.snapshot_date)
    if req.mode is not None:
        ws.mode = req.mode
    ws.revision += 1
    ws.updated_at = now_ist_iso()
    db.commit()
    return get_snapshot(as_of=None, mode=None, db=db)


@router.get("/overview")
def get_overview(
    as_of: Optional[str] = Query(default=None, pattern=DATE_RE),
    mode: Optional[str] = Query(default=None, pattern="^(baseline|live)$"),
    db: Session = Depends(get_db),
):
    return compute_overview(db, as_of_date=as_of, mode=mode)


@router.get("/campaigns")
def get_campaigns(
    as_of: Optional[str] = Query(default=None, pattern=DATE_RE),
    mode: Optional[str] = Query(default=None, pattern="^(baseline|live)$"),
    db: Session = Depends(get_db),
):
    return {"campaigns": compute_campaigns(db, as_of_date=as_of, mode=mode)}


@router.get("/campaigns/{campaign_id}")
def get_campaign_detail(
    campaign_id: str,
    as_of: Optional[str] = Query(default=None, pattern=DATE_RE),
    mode: Optional[str] = Query(default=None, pattern="^(baseline|live)$"),
    db: Session = Depends(get_db),
):
    res = compute_campaign_detail(db, campaign_id=campaign_id, as_of_date=as_of, mode=mode)
    if not res:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found")
    return res


@router.get("/trends")
def get_trends(
    as_of: Optional[str] = Query(default=None, pattern=DATE_RE),
    mode: Optional[str] = Query(default=None, pattern="^(baseline|live)$"),
    start_date: Optional[str] = Query(default=None, pattern=DATE_RE),
    end_date: Optional[str] = Query(default=None, pattern=DATE_RE),
    granularity: str = Query(default="day", pattern="^(day|week)$"),
    campaign_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    return compute_trends(
        db,
        as_of_date=as_of,
        mode=mode,
        start_date=start_date,
        end_date=end_date,
        granularity=granularity,
        campaign_id=campaign_id,
    )


@router.get("/diagnosis")
def get_diagnosis(
    as_of: Optional[str] = Query(default=None, pattern=DATE_RE),
    mode: Optional[str] = Query(default=None, pattern="^(baseline|live)$"),
    campaign_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    return compute_diagnostics(db, as_of_date=as_of, mode=mode, campaign_id=campaign_id)


@router.get("/dictionary")
def get_dictionary(db: Session = Depends(get_db)):
    meta = {m.key: m.value for m in db.query(SourceMetadata).all()}
    audit = json.loads(meta.get("ingestion_audit", "{}"))
    entries = db.query(SourceDictionary).all()
    return {
        "workbook_checksum": meta.get("workbook_checksum", ""),
        "event": {
            "event_name": meta.get("event_name", "CampusFest 2025"),
            "history_start": meta.get("history_start", "2025-01-15"),
            "history_end": meta.get("history_end", "2025-04-20"),
            "timezone": meta.get("timezone", "Asia/Kolkata"),
            "currency": meta.get("currency", "INR"),
        },
        "ingestion_audit": audit,
        "read_me": [{"topic": e.source_table, "description": e.meaning} for e in entries if e.section == "read_me"],
        "field_guide": [
            {"table": e.source_table, "field": e.field, "type": e.data_type, "meaning": e.meaning}
            for e in entries if e.section == "field_guide"
        ],
    }


@router.get("/alerts")
def get_alerts(
    as_of: Optional[str] = Query(default=None, pattern=DATE_RE),
    mode: Optional[str] = Query(default=None, pattern="^(baseline|live)$"),
    db: Session = Depends(get_db),
):
    return compute_alerts(db, as_of_date=as_of, mode=mode)


@router.get("/data-quality")
def get_data_quality(db: Session = Depends(get_db)):
    return compute_data_quality(db)


@router.get("/workspace")
def get_workspace_info(db: Session = Depends(get_db)):
    return workspace_info(db)

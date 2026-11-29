import json
import uuid
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.models import ActionRequest, AuditLog, CampaignRecord, TaskItem
from app.services.ingestion import now_ist_iso
from app.services.snapshots import get_workspace


def stage_action_request(
    db: Session,
    conversation_id: str,
    action_type: str,
    summary: str,
    payload: Dict[str, Any],
) -> ActionRequest:
    ws = get_workspace(db)
    req = ActionRequest(
        id=str(uuid.uuid4())[:12],
        conversation_id=conversation_id,
        workspace_revision=ws.revision,
        action_type=action_type,
        summary=summary,
        payload_json=json.dumps(payload),
        status="pending",
        created_at=now_ist_iso(),
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return req


def confirm_action_request(db: Session, action_id: str) -> Dict[str, Any]:
    req = db.query(ActionRequest).filter(ActionRequest.id == action_id).first()
    if not req:
        raise ValueError(f"Action request '{action_id}' not found")

    ws = get_workspace(db)
    if ws.mode != "live":
        raise RuntimeError("Workspace is in Baseline (read-only) mode. Switch to Live mode, then ask the AI Analyst again.")

    # Idempotency: repeated confirmation does not duplicate mutations
    if req.status == "confirmed":
        return {
            "action_id": req.id,
            "status": "confirmed",
            "workspace_revision": ws.revision,
            "message": "Action was already confirmed earlier; no duplicate record created.",
            "result": json.loads(req.result_json) if req.result_json else None,
        }

    if req.status != "pending":
        raise ValueError(f"Action request '{action_id}' cannot be confirmed (current status: {req.status})")

    if req.workspace_revision != ws.revision:
        req.status = "expired"
        req.resolved_at = now_ist_iso()
        db.commit()
        raise RuntimeError(
            f"Workspace changed (revision {req.workspace_revision} -> {ws.revision}) before confirmation. "
            "Please ask the AI Analyst again on the latest state."
        )

    payload = json.loads(req.payload_json)
    ts = now_ist_iso()
    result: Dict[str, Any] = {}

    if req.action_type == "create_task":
        t = TaskItem(
            title=payload["title"],
            description=payload.get("description", ""),
            campaign_id=payload.get("campaign_id", "GENERAL"),
            owner_id=payload.get("owner_id", "T01"),
            owner_name=payload.get("owner_name", "Growth Lead"),
            due_date=payload["due_date"],
            priority=payload.get("priority", "medium"),
            status="todo",
            source="ai_confirmed",
            created_at=ts,
            updated_at=ts,
        )
        db.add(t)
        db.flush()
        result = {"task_id": t.id, "title": t.title, "campaign_id": t.campaign_id}
        db.add(AuditLog(
            entity_type="task",
            entity_id=str(t.id),
            operation="create_ai_confirmed",
            old_value_json=None,
            new_value_json=json.dumps(payload),
            actor="ai_confirmed",
            created_at=ts,
        ))

    elif req.action_type == "update_campaign":
        cid = payload["campaign_id"]
        camp = db.query(CampaignRecord).filter(CampaignRecord.campaign_id == cid).first()
        if not camp:
            raise ValueError(f"Campaign '{cid}' not found")
        patch = {k: v for k, v in payload.get("patch", {}).items()
                 if k in ("planned_budget_inr", "status", "owner_id", "owner_name", "notes")}
        old_val = {k: getattr(camp, k) for k in patch}
        for k, v in patch.items():
            if hasattr(camp, k) and v is not None:
                setattr(camp, k, v)
        camp.updated_at = ts
        result = {"campaign_id": cid, "updated": patch}
        db.add(AuditLog(
            entity_type="campaign",
            entity_id=cid,
            operation="update_ai_confirmed",
            old_value_json=json.dumps(old_val),
            new_value_json=json.dumps(patch),
            actor="ai_confirmed",
            created_at=ts,
        ))

    elif req.action_type == "update_task":
        t = db.query(TaskItem).filter(TaskItem.id == payload["task_id"]).first()
        if not t:
            raise ValueError(f"Task {payload['task_id']} no longer exists")
        patch = {k: v for k, v in payload.get("patch", {}).items()
                 if k in ("status", "owner_id", "owner_name", "due_date", "priority")}
        old_val = {k: getattr(t, k) for k in patch}
        for k, v in patch.items():
            setattr(t, k, v)
        t.updated_at = ts
        result = {"task_id": t.id, "updated": patch}
        db.add(AuditLog(
            entity_type="task",
            entity_id=str(t.id),
            operation="update_ai_confirmed",
            old_value_json=json.dumps(old_val),
            new_value_json=json.dumps(patch),
            actor="ai_confirmed",
            created_at=ts,
        ))

    else:
        raise ValueError(f"Unsupported action_type '{req.action_type}'")

    ws.revision += 1
    ws.updated_at = ts
    req.status = "confirmed"
    req.result_json = json.dumps(result)
    req.resolved_at = ts
    db.commit()

    return {
        "action_id": req.id,
        "status": "confirmed",
        "workspace_revision": ws.revision,
        "message": f"Confirmed and executed {req.action_type}.",
        "result": result,
    }


def reject_action_request(db: Session, action_id: str) -> Dict[str, Any]:
    req = db.query(ActionRequest).filter(ActionRequest.id == action_id).first()
    if not req:
        raise ValueError(f"Action request '{action_id}' not found")
    ws = get_workspace(db)
    if req.status == "pending":
        req.status = "rejected"
        req.resolved_at = now_ist_iso()
        db.commit()
    return {
        "action_id": req.id,
        "status": req.status,
        "workspace_revision": ws.revision,
        "message": "Action cancelled; no changes were made.",
        "result": None,
    }

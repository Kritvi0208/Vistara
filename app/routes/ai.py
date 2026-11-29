import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.ai.actions import confirm_action_request, reject_action_request
from app.ai.copilot import chat_with_copilot
from app.config import get_settings
from app.database import get_db
from app.models import ActionRequest, ChatMessage
from app.schemas import ActionResolveResponse, ChatRequest

router = APIRouter(prefix="/api", tags=["ai"])


def _action_dict(a: ActionRequest):
    return {
        "action_id": a.id,
        "action_type": a.action_type,
        "summary": a.summary,
        "payload": json.loads(a.payload_json),
        "status": a.status,
        "workspace_revision": a.workspace_revision,
        "result": json.loads(a.result_json) if a.result_json else None,
    }


@router.get("/ai/status")
def ai_status():
    s = get_settings()
    return {"configured": s.ai_configured, "model": s.gemini_model if s.ai_configured else None,
            "assistant": "Vistara AI Analyst"}


@router.get("/chat/history")
def chat_history(
    conversation_id: str = Query(default="default", pattern=r"^[A-Za-z0-9_\-]{1,64}$"),
    db: Session = Depends(get_db),
):
    rows = db.query(ChatMessage).filter(ChatMessage.conversation_id == conversation_id).order_by(ChatMessage.id.asc()).all()
    ids = [r.pending_action_id for r in rows if r.pending_action_id]
    actions = {a.id: _action_dict(a) for a in db.query(ActionRequest).filter(ActionRequest.id.in_(ids)).all()} if ids else {}
    return {
        "conversation_id": conversation_id,
        "messages": [
            {
                "id": r.id,
                "role": r.role,
                "content": r.content,
                "tool_trace": json.loads(r.tool_trace_json) if r.tool_trace_json else [],
                "pending_action": actions.get(r.pending_action_id) if r.pending_action_id else None,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.delete("/chat/history")
def clear_chat(
    conversation_id: str = Query(default="default", pattern=r"^[A-Za-z0-9_\-]{1,64}$"),
    db: Session = Depends(get_db),
):
    db.query(ChatMessage).filter(ChatMessage.conversation_id == conversation_id).delete()
    db.query(ActionRequest).filter(ActionRequest.conversation_id == conversation_id, ActionRequest.status == "pending").update(
        {"status": "rejected"})
    db.commit()
    return {"cleared": True}


@router.post("/chat")
def post_chat(req: ChatRequest, db: Session = Depends(get_db)):
    return chat_with_copilot(db, req)


@router.get("/actions")
def list_actions(status: str = Query(default="pending", pattern="^(pending|confirmed|rejected|expired|all)$"),
                 db: Session = Depends(get_db)):
    q = db.query(ActionRequest)
    if status != "all":
        q = q.filter(ActionRequest.status == status)
    return {"actions": [_action_dict(a) for a in q.order_by(ActionRequest.created_at.desc()).limit(50).all()]}


def _resolve(fn, db, action_id):
    try:
        return fn(db, action_id)
    except ValueError as exc:
        code = 404 if "not found" in str(exc) else 409
        raise HTTPException(status_code=code, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/actions/{action_id}/confirm", response_model=ActionResolveResponse)
def confirm_action(action_id: str, db: Session = Depends(get_db)):
    return _resolve(confirm_action_request, db, action_id)


@router.post("/actions/{action_id}/reject", response_model=ActionResolveResponse)
def reject_action(action_id: str, db: Session = Depends(get_db)):
    return _resolve(reject_action_request, db, action_id)


@router.get("/definitions")
def metric_definitions():
    from app.ai.tools import METRIC_DEFINITIONS, UNAVAILABLE_TOPICS
    return {"definitions": METRIC_DEFINITIONS, "not_in_dataset": list(UNAVAILABLE_TOPICS)}

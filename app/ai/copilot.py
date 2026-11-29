"""Vistara AI Analyst — tool-calling loop.

Rules enforced in code (not just in the prompt):
* every number comes from a Python tool executed against the live workspace;
* tools run with the active snapshot date / mode / revision;
* create/update tools only *stage* ActionRequests — nothing is written until the user confirms;
* when no model is configured the API says so plainly instead of fabricating an answer.
"""
import json
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.ai.llm import LLMError, ModelAdapter, default_adapter
from app.ai.prompts import SYSTEM_INSTRUCTION
from app.ai.tools import CopilotToolset
from app.models import ActionRequest, ChatMessage
from app.schemas import ChatRequest
from app.services.ingestion import now_ist_iso
from app.services.snapshots import get_workspace, validate_as_of_date

MAX_STEPS = 8
HISTORY_MESSAGES = 12
_ADAPTER_OVERRIDE: Optional[ModelAdapter] = None


def set_adapter_override(adapter: Optional[ModelAdapter]) -> None:
    """Used by tests (and offline demos) to inject a scripted model."""
    global _ADAPTER_OVERRIDE
    _ADAPTER_OVERRIDE = adapter


def _envelope(status: str, req: ChatRequest, ws, snap: str, reply: str, trace=None, actions=None, model=None) -> Dict[str, Any]:
    return {
        "status": status,
        "conversation_id": req.conversation_id,
        "snapshot_date": snap,
        "mode": ws.mode,
        "workspace_revision": ws.revision,
        "model": model,
        "reply": reply,
        "tool_trace": trace or [],
        "pending_actions": actions or [],
    }


def _history(db: Session, conversation_id: str) -> List[tuple]:
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.id.desc())
        .limit(HISTORY_MESSAGES)
        .all()
    )
    rows.reverse()
    out = []
    for r in rows:
        text = r.content
        if r.role != "user" and r.tool_trace_json:
            # Carry a compact record of which tools grounded the earlier answer, to support follow-ups.
            tools = [t.get("tool") for t in json.loads(r.tool_trace_json)]
            if tools:
                text += f"\n[tools used: {', '.join(dict.fromkeys(tools))}]"
        out.append(("user" if r.role == "user" else "model", text))
    return out


def chat_with_copilot(db: Session, req: ChatRequest, adapter: Optional[ModelAdapter] = None) -> Dict[str, Any]:
    ws = get_workspace(db)
    snap = validate_as_of_date(req.as_of or ws.snapshot_date)

    adapter = adapter or _ADAPTER_OVERRIDE or default_adapter()
    if adapter is None:
        return _envelope(
            "not_configured", req, ws, snap,
            "The Vistara AI Analyst is offline because no Gemini API key is configured. "
            "Set GEMINI_API_KEY in .env (or your host's environment) and restart the server. "
            "Every dashboard, campaign, simulator and execution feature keeps working without it.",
        )

    toolset = CopilotToolset(db=db, conversation_id=req.conversation_id, default_as_of=snap)
    tools = toolset.tool_functions()
    tool_map = {fn.__name__: fn for fn in tools}

    pending = (
        db.query(ActionRequest)
        .filter(ActionRequest.conversation_id == req.conversation_id, ActionRequest.status == "pending")
        .order_by(ActionRequest.created_at.desc())
        .first()
    )
    context = (
        f"[Active context: snapshot_date={snap} (end of day IST), workspace_mode={ws.mode}, "
        f"workspace_revision={ws.revision}, active_scenario={ws.active_scenario}"
        + (f", pending_action={pending.action_type}:{pending.summary!r} awaiting the user's Confirm/Cancel buttons" if pending else "")
        + "]\n"
        f"User: {req.message}"
    )

    trace: List[Dict[str, Any]] = []
    reply = ""
    try:
        conv = adapter.start(SYSTEM_INSTRUCTION, tools, _history(db, req.conversation_id), context)
        for _ in range(MAX_STEPS):
            turn = adapter.generate(conv)
            if not turn.tool_calls:
                reply = turn.text
                break
            results = []
            for call in turn.tool_calls:
                fn = tool_map.get(call.name)
                if fn is None:
                    res = {"status": "error", "error": f"Unknown tool '{call.name}'. Available: {sorted(tool_map)}"}
                else:
                    try:
                        res = fn(**call.args)
                    except TypeError as exc:
                        res = {"status": "error", "error": f"Bad arguments for {call.name}: {exc}"}
                    except Exception as exc:  # tool failures are reported to the model, never hidden
                        db.rollback()
                        res = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
                trace.append({
                    "tool": call.name,
                    "args": call.args,
                    "status": res.get("status", "ok") if isinstance(res, dict) else "ok",
                    "source_type": res.get("source_type") if isinstance(res, dict) else None,
                    "snapshot_date": res.get("snapshot_date", snap) if isinstance(res, dict) else snap,
                })
                results.append((call.name, res))
            adapter.add_tool_results(conv, results)
        else:
            reply = turn.text or ""
    except LLMError as err:
        status = "rate_limited" if err.kind == "rate_limited" else "ai_unavailable"
        return _envelope(status, req, ws, snap, str(err), trace, toolset.staged_actions, adapter.name)

    if not reply:
        reply = ("I ran the data lookups listed under 'Data used' but could not compose a final answer. "
                 "Please rephrase or narrow the question.")

    ts = now_ist_iso()
    db.add(ChatMessage(conversation_id=req.conversation_id, role="user", content=req.message, created_at=ts))
    db.add(ChatMessage(
        conversation_id=req.conversation_id,
        role="assistant",
        content=reply,
        tool_trace_json=json.dumps(trace, default=str),
        pending_action_id=toolset.staged_actions[0]["action_id"] if toolset.staged_actions else None,
        created_at=ts,
    ))
    db.commit()
    ws = get_workspace(db)
    return _envelope("ok", req, ws, snap, reply, trace, toolset.staged_actions, adapter.name)

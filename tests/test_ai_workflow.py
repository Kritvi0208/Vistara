"""End-to-end AI Analyst workflow (the 10 demonstration steps) with a scripted model.

The scripted model replaces only the language model. Tool execution, workspace data,
history handling, staging, confirmation, idempotency and analytics refresh are all real.
"""
import pytest

from app.ai import copilot
from app.ai.llm import GeminiAdapter, LLMError, ModelTurn, ScriptedAdapter, ToolCall
from tests.scripted_model import demo_script


@pytest.fixture()
def scripted(fresh):
    adapter = ScriptedAdapter(demo_script)
    copilot.set_adapter_override(adapter)
    yield fresh, adapter
    copilot.set_adapter_override(None)


def chat(client, msg, conv="demo"):
    r = client.post("/api/chat", json={"message": msg, "conversation_id": conv})
    assert r.status_code == 200, r.text
    return r.json()


def test_offline_mode_is_honest(fresh):
    r = chat(fresh, "How is the funnel?")
    assert r["status"] == "not_configured"
    assert "GEMINI_API_KEY" in r["reply"]
    assert r["tool_trace"] == []
    assert fresh.get("/api/chat/history?conversation_id=demo").json()["messages"] == []
    assert fresh.get("/api/ai/status").json()["configured"] is False


def test_full_demo_workflow(scripted):
    client, adapter = scripted
    tasks_before = client.get("/api/tasks").json()["summary"]["total"]
    rev0 = client.get("/api/snapshot").json()["workspace_revision"]

    # 1. current funnel — answered from live tools at the 15 Mar snapshot
    r1 = chat(client, "How is the attendee funnel looking right now?")
    assert r1["status"] == "ok" and r1["snapshot_date"] == "2025-03-15"
    assert [t["tool"] for t in r1["tool_trace"]] == ["get_overview"]
    assert "2,393 identified" in r1["reply"] and "1,562 registrations" in r1["reply"] and "1,279 confirmed" in r1["reply"]

    # 2. bottleneck
    r2 = chat(client, "Where is the biggest bottleneck?")
    assert r2["tool_trace"][0]["tool"] == "diagnose_performance"
    assert "734 eligible unregistered leads" in r2["reply"]

    # 3. follow-up that only makes sense with history
    r3 = chat(client, "Why does that matter for attendance?")
    assert [t["tool"] for t in r3["tool_trace"]] == ["simulate_scenario", "simulate_scenario"]
    assert "2,321 projected" in r3["reply"] and "1,862 projected" in r3["reply"]

    # 4. scenario comparison
    r4 = chat(client, "Compare the no-new-bets, base and stretch scenarios.")
    assert "no_new_bets 1,862" in r4["reply"] and "base 2,321" in r4["reply"] and "stretch 2,600" in r4["reply"]

    # 5. recommendation grounded in data
    r5 = chat(client, "We have 734 eligible unregistered people. What should we prioritize?")
    assert {t["tool"] for t in r5["tool_trace"]} == {"get_overview", "evaluate_initiative"}
    assert "Last-Mile Conversion Lab: +100 attendees for ₹8,000 (marginal CPA ₹80)" in r5["reply"]
    assert "not permission" in r5["reply"]

    # 6. stage a task — nothing written yet
    r6 = chat(client, "Create a task for Arjun to investigate this, due 18 March, high priority.")
    assert len(r6["pending_actions"]) == 1
    action = r6["pending_actions"][0]
    p = action["payload"]
    assert (p["owner_name"], p["campaign_id"], p["due_date"], p["priority"]) == ("Arjun Verma", "B02", "2025-03-18", "high")
    assert client.get("/api/tasks").json()["summary"]["total"] == tasks_before
    assert client.get("/api/snapshot").json()["workspace_revision"] == rev0

    # 7. confirm (and confirm again: idempotent)
    c1 = client.post(f"/api/actions/{action['action_id']}/confirm")
    assert c1.status_code == 200 and c1.json()["status"] == "confirmed"
    c2 = client.post(f"/api/actions/{action['action_id']}/confirm")
    assert c2.status_code == 200 and "already confirmed" in c2.json()["message"]

    # 8. visible in execution management
    tasks = client.get("/api/tasks?owner_id=T04").json()["tasks"]
    created = [t for t in tasks if t["source"] == "ai_confirmed"]
    assert len(created) == 1 and created[0]["campaign_id"] == "B02" and created[0]["due_date"] == "2025-03-18"
    assert client.get("/api/tasks").json()["summary"]["total"] == tasks_before + 1

    # 9. analytics reflect the change (task counts, campaign task links, audit trail)
    ov = client.get("/api/overview").json()
    assert ov["execution_summary"]["total_tasks"] == tasks_before + 1
    b02 = next(c for c in client.get("/api/campaigns").json()["campaigns"] if c["campaign_id"] == "B02")
    assert b02["task_counts"]["total"] == 3
    audit = client.get("/api/audit").json()["entries"]
    assert audit[0]["actor"] == "ai_confirmed" and audit[0]["operation"] == "create_ai_confirmed"
    assert client.get("/api/snapshot").json()["workspace_revision"] == rev0 + 1

    # 10. question the dataset cannot answer
    r10 = chat(client, "Which colleges do our attendees come from?")
    assert r10["tool_trace"][0]["tool"] == "check_data_availability"
    assert r10["tool_trace"][0]["source_type"] == "insufficient_data"
    assert "cannot answer" in r10["reply"] and "university / college" in r10["reply"]

    hist = client.get("/api/chat/history?conversation_id=demo").json()["messages"]
    assert len(hist) == 14
    assert hist[11]["pending_action"]["status"] == "confirmed"


def test_followups_receive_history(scripted):
    client, adapter = scripted
    seen = {}

    def spy(user_text, results, step, history):
        seen.setdefault("h", history)
        return demo_script(user_text, results, step, history)

    adapter.script = spy
    chat(client, "Where is the biggest bottleneck?", conv="hist")
    seen.clear()
    chat(client, "Why does that matter?", conv="hist")
    roles = [r for r, _ in seen["h"]]
    assert roles == ["user", "model"]
    assert "bottleneck" in seen["h"][0][1].lower()
    assert "[tools used: diagnose_performance]" in seen["h"][1][1]


def test_reject_leaves_database_unchanged(scripted):
    client, _ = scripted
    before_tasks = client.get("/api/tasks").json()["summary"]["total"]
    before_audit = len(client.get("/api/audit").json()["entries"])
    before_rev = client.get("/api/snapshot").json()["workspace_revision"]
    r = chat(client, "Create a task for Arjun to check the form drop-off", conv="rej")
    aid = r["pending_actions"][0]["action_id"]
    rej = client.post(f"/api/actions/{aid}/reject")
    assert rej.json()["status"] == "rejected"
    assert client.post(f"/api/actions/{aid}/confirm").status_code == 409  # cannot confirm a rejected action
    assert client.get("/api/tasks").json()["summary"]["total"] == before_tasks
    assert len(client.get("/api/audit").json()["entries"]) == before_audit
    assert client.get("/api/snapshot").json()["workspace_revision"] == before_rev


def test_stale_action_rejected_and_campaign_update(scripted):
    client, _ = scripted
    r = chat(client, "Cut the Intent Capture budget to the pilot tranche", conv="camp")
    act = r["pending_actions"][0]
    assert act["payload"]["patch"] == {"planned_budget_inr": 2000}
    assert act["payload"]["before"] == {"planned_budget_inr": 8000}
    # another change lands first -> stale
    client.patch("/api/tasks/1", json={"priority": "high"})
    stale = client.post(f"/api/actions/{act['action_id']}/confirm")
    assert stale.status_code == 409 and "Workspace changed" in stale.json()["detail"]
    # ask again and confirm on the latest revision
    act2 = chat(client, "Cut the Intent Capture budget to the pilot tranche", conv="camp")["pending_actions"][0]
    assert client.post(f"/api/actions/{act2['action_id']}/confirm").status_code == 200
    sim = client.post("/api/simulate", json={"preset": "base"}).json()
    assert sim["inputs"]["bets_budget_inr"] == 54000
    assert sim["results"]["budget_headroom_inr"] == 6425


def test_staging_validates_inputs(fresh):
    from app.ai.tools import CopilotToolset
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        ts = CopilotToolset(db, "val", "2025-03-15")
        assert ts.create_task("Do thing", owner="Nobody")["status"] == "error"
        assert ts.create_task("Do thing", owner="Arjun", campaign="Nonexistent")["status"] == "error"
        assert ts.create_task("Do thing", owner="Arjun", due_date="18/03/2025")["status"] == "error"
        ok = ts.create_task("Do thing", owner="meera")
        assert ok["payload"]["owner_name"] == "Meera Iyer" and ok["payload"]["due_date"] == "2025-03-18"
        assert ts.update_campaign("B05", planned_budget_inr=-1)["status"] == "error"
        assert ts.update_campaign("B05", status="deleted")["status"] == "error"
        assert ts.calculate("pct_change", [2050, 2321])["result"] == pytest.approx(13.219512, rel=1e-6)
        assert ts.calculate("divide", [1, 0])["status"] == "error"
        assert ts.check_data_availability("ticket revenue by day")["available"] is False
        assert ts.check_data_availability("opt-out events")["available"] is True
        assert ts.get_metric_definition("show-up rate")["metric"] == "show_up_rate"
    finally:
        db.close()


def test_confirm_blocked_in_baseline_mode(scripted):
    client, _ = scripted
    act = chat(client, "Create a task for Nisha", conv="base")["pending_actions"]
    # owner Nisha is resolved; switch to baseline before confirming
    aid = act[0]["action_id"]
    client.post("/api/snapshot", json={"snapshot_date": "2025-03-15", "mode": "baseline"})
    res = client.post(f"/api/actions/{aid}/confirm")
    assert res.status_code == 409
    client.post("/api/snapshot", json={"snapshot_date": "2025-03-15", "mode": "live"})


def test_model_errors_degrade_gracefully(fresh):
    def boom(*a):
        raise LLMError("rate_limited", "The Gemini API rate limit was reached.")

    copilot.set_adapter_override(ScriptedAdapter(boom))
    try:
        r = chat(fresh, "hello", conv="err")
        assert r["status"] == "rate_limited" and "rate limit" in r["reply"]
        assert fresh.get("/api/chat/history?conversation_id=err").json()["messages"] == []
    finally:
        copilot.set_adapter_override(None)


def test_unknown_tool_and_bad_args_reported_to_model(fresh):
    calls = {"n": 0}

    def script(user, results, step, history):
        if step == 0:
            return ModelTurn(tool_calls=[ToolCall("drop_tables", {}), ToolCall("get_overview", {"bogus": 1})])
        calls["results"] = results
        return ModelTurn(text="done")

    copilot.set_adapter_override(ScriptedAdapter(script))
    try:
        r = chat(fresh, "x", conv="bad")
        assert r["status"] == "ok"
        assert [t["status"] for t in r["tool_trace"]] == ["error", "error"]
        assert "Unknown tool" in calls["results"][0][1]["error"]
    finally:
        copilot.set_adapter_override(None)


def test_gemini_adapter_parses_function_calls_and_text():
    from google.genai import types

    ad = GeminiAdapter.__new__(GeminiAdapter)
    ad._types = types
    resp = types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=[
        types.Part(text="Checking."),
        types.Part(function_call=types.FunctionCall(name="get_overview", args={"as_of": "2025-03-15"})),
    ]))])
    conv = {"contents": []}
    turn = ad.parse_response(resp, conv)
    assert turn.tool_calls[0].name == "get_overview" and turn.tool_calls[0].args == {"as_of": "2025-03-15"}
    assert turn.text == "Checking." and len(conv["contents"]) == 1
    ad.add_tool_results(conv, [("get_overview", {"status": "ok"})])
    assert conv["contents"][-1].parts[0].function_response.name == "get_overview"
    with pytest.raises(LLMError):
        ad.parse_response(types.GenerateContentResponse(candidates=[]))

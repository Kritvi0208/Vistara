"""A deterministic stand-in for Gemini used ONLY by tests and local QA.

It never invents numbers: on the first step it chooses real Vistara tools by intent,
and on the second step it writes its reply exclusively from the returned tool payloads.
This lets the test-suite exercise the real orchestration loop, tools, follow-up
history, staging and confirmation without network access or an API key.
"""
from app.ai.llm import ModelTurn, ToolCall


def _fmt(n):
    return f"{n:,.0f}" if isinstance(n, (int, float)) else str(n)


def _plan(text, history):
    t = text.lower()
    prior = " ".join(h[1].lower() for h in history)
    if "college" in t or "university" in t or "ticket" in t or "revenue" in t:
        return [ToolCall("check_data_availability", {"topic": text})]
    if "create a task" in t or "create task" in t:
        due = "2025-03-18" if "18" in t else None
        return [ToolCall("create_task", {"title": "Investigate conversion of the 734 eligible unregistered leads",
                                         "owner": "Arjun", "campaign": "Last-Mile Conversion Lab",
                                         "due_date": due, "priority": "high",
                                         "description": "Segment by first-touch campaign, check opt-out eligibility, propose 2-touch sequence."})]
    if "cut" in t and "budget" in t:
        return [ToolCall("update_campaign", {"campaign": "Intent Capture", "planned_budget_inr": 2000,
                                             "reason": "Release only the ₹2,000 pilot tranche"})]
    if "734" in t or "prioriti" in t:
        return [ToolCall("get_overview", {}), ToolCall("evaluate_initiative", {"campaign": "Conversion Lab"})]
    if "compare" in t or "scenario" in t:
        return [ToolCall("compare_scenarios", {})]
    if "why" in t and ("bottleneck" in prior or "findings" in prior or "leak" in prior):
        return [ToolCall("simulate_scenario", {"preset": "base"}), ToolCall("simulate_scenario", {"preset": "no_new_bets"})]
    if "bottleneck" in t:
        return [ToolCall("diagnose_performance", {})]
    if "funnel" in t or "briefing" in t or "status" in t:
        return [ToolCall("get_overview", {})]
    return [ToolCall("get_alerts", {})]


def _write(results):
    out = []
    for name, r in results:
        if r.get("status") == "error":
            out.append(f"Tool {name} failed: {r['error']}")
            continue
        if name == "get_overview":
            k = r["kpis"]
            out.append(f"As of {r['snapshot_date']} ({r['source_type']}): {_fmt(k['identified_external_people'])} identified, "
                       f"{_fmt(k['external_registrations'])} registrations, {_fmt(k['confirmed_registrations'])} confirmed, "
                       f"{_fmt(k['unregistered_eligible_people'])} eligible unregistered, spend ₹{_fmt(k['net_spend_inr'])}.")
        elif name == "diagnose_performance":
            out.append("Findings: " + "; ".join(f["title"] for f in r["findings"]))
        elif name == "simulate_scenario":
            out.append(f"{r['scenario']}: {_fmt(r['results']['projected_unique_attendees'])} projected attendees (projection).")
        elif name == "compare_scenarios":
            out.append("Scenarios: " + "; ".join(f"{s['preset']} {_fmt(s['projected_unique_attendees'])}" for s in r["scenarios"]))
        elif name == "evaluate_initiative":
            m = r["modelled"]
            out.append(f"{r['campaign']['name']}: +{_fmt(m['modelled_incremental_attendees'])} attendees for ₹{_fmt(m['planned_budget_inr'])} "
                       f"(marginal CPA ₹{_fmt(m['marginal_cpa_inr'])}); pool {r['target_pool']['eligible_unregistered']} eligible. "
                       f"Consent: {r['target_pool']['consent_note']}")
        elif name in ("create_task", "update_campaign", "update_task"):
            out.append(f"Staged for your confirmation: {r['summary']} Press Confirm to save.")
        elif name == "check_data_availability":
            out.append(("The dataset cannot answer this: no field for " + r["missing"] + ".") if not r["available"]
                       else "Matching fields: " + ", ".join(f["field"] for f in r["matching_fields"]))
        elif name == "get_alerts":
            out.append("Alerts: " + "; ".join(a["title"] for a in r["alerts"]))
    return "\n".join(out)


def demo_script(user_text, results, step, history):
    msg = user_text.split("User:", 1)[-1].strip()
    if step == 0:
        return ModelTurn(tool_calls=_plan(msg, history))
    return ModelTurn(text=_write(results))

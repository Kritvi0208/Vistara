"""Product-level tests: data integrity, simulator, campaigns, tasks, experiments, provenance, reset, security."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- data & provenance
def test_data_quality_all_checks_pass(client):
    dq = client.get("/api/data-quality").json()
    failed = [c for c in dq["checks"] if c["status"] != "pass"]
    assert not failed, failed
    assert dq["dataset"]["immutable"] is True
    assert dq["summary"]["total"] >= 19


def test_final_attendance_breakdown(client):
    k = client.get("/api/overview?as_of=2025-04-20&mode=baseline").json()["kpis"]
    assert (k["day1_unique_attendees"], k["day2_unique_attendees"], k["repeat_both_days_attendees"]) == (1430, 1345, 725)
    assert k["day1_unique_attendees"] + k["day2_unique_attendees"] - k["repeat_both_days_attendees"] == 2050
    assert round(k["cost_per_attendee_inr"], 2) == 133.66


def test_paid_social_creator_share_wording(client):
    camps = {c["campaign_id"]: c for c in client.get("/api/campaigns?as_of=2025-04-20&mode=baseline").json()["campaigns"]}
    spend = camps["C02"]["actuals"]["spend_inr"] + camps["C03"]["actuals"]["spend_inr"]
    att = camps["C02"]["actuals"]["verified_attendees"] + camps["C03"]["actuals"]["verified_attendees"]
    assert spend == 152000 and round(spend / 274000 * 100, 1) == 55.5
    assert att == 515 and round(att / 2050 * 100, 1) == 25.1 and round(att / 1925 * 100, 1) == 26.8
    assert camps["C02"]["efficiency"]["label"] == "underperforming"
    assert camps["C05"]["efficiency"]["label"] == "efficient"


def test_snapshot_isolation_no_future_leakage(client):
    for d in ("2025-03-15", "2025-04-11"):
        k = client.get(f"/api/overview?as_of={d}").json()["kpis"]
        assert k["unique_verified_external_attendees"] == 0
        assert k["confirmed_to_attended_pct"] is None and k["cost_per_attendee_inr"] is None
    camps = client.get("/api/campaigns?as_of=2025-03-15").json()["campaigns"]
    assert all(c["actuals"]["verified_attendees"] == 0 for c in camps)


def test_invalid_inputs_rejected(client):
    assert client.get("/api/overview?as_of=2025-02-30").status_code == 422
    assert client.get("/api/overview?as_of=15-03-2025").status_code == 422
    assert client.get("/api/overview?mode=admin").status_code == 422
    assert client.post("/api/simulate", json={"new_reg_rate": 1.5}).status_code == 422
    assert client.post("/api/chat", json={"message": "", "conversation_id": "x"}).status_code == 422
    assert client.post("/api/chat", json={"message": "hi", "conversation_id": "../etc"}).status_code == 422
    assert client.post("/api/actions/doesnotexist/confirm").status_code == 404


# ---------------------------------------------------------------- simulator
def test_scenarios_match_strategy(client):
    rows = {s["preset"]: s for s in client.get("/api/scenarios/compare?as_of=2025-03-15").json()["scenarios"]}
    assert rows["no_new_bets"]["projected_unique_attendees"] == 1862
    assert rows["base"]["projected_unique_attendees"] == 2321
    assert rows["stretch"]["projected_unique_attendees"] == 2600
    assert rows["stretch"]["uncapped_attendees"] == 2683 and rows["stretch"]["capacity_constrained"] is True
    assert rows["base"]["budget_headroom_inr"] == 425
    assert round(rows["base"]["projected_blended_cpa_inr"]) == 129


def test_base_bet_contributions_and_marginal_cpa(client):
    sim = client.post("/api/simulate", json={"preset": "base", "as_of": "2025-03-15"}).json()
    b = {x["campaign_id"]: x for x in sim["bet_breakdown"]}
    assert {k: round(v["modelled_incremental_attendees"]) for k, v in b.items()} == {"B01": 132, "B02": 100, "B03": 126, "B04": 76, "B05": 25}
    assert {k: v["marginal_cpa_inr"] for k, v in b.items()} == {"B01": 68, "B02": 80, "B03": 175, "B04": 171, "B05": 320}
    assert sim["results"]["delta_vs_no_new_bets"] == 459
    assert round(sim["results"]["incremental_cpa_of_bets_inr"]) == 131
    assert sim["inputs"]["bets_budget_inr"] == 60000
    cohort = sim["cohort_breakdown"]
    assert cohort["retained_confirmed"] == pytest.approx(1215.05) and cohort["new_bets_confirmed"] == pytest.approx(283.5)
    assert sim["funnel"]["cumulative_identified"] == 4043 and sim["funnel"]["cumulative_registrations"] == 3117


def test_simulator_warnings_and_caps(client):
    r = client.post("/api/simulate", json={"preset": "base", "existing_unreg_converted": 800, "recovered_confirmations": 200}).json()
    codes = {w["code"] for w in r["warnings"]}
    assert {"unreg_pool", "recovery_pool"} <= codes
    s = client.post("/api/simulate", json={"preset": "stretch"}).json()
    assert s["results"]["projected_unique_attendees"] == 2600 and "daily_cap" in {w["code"] for w in s["warnings"]}
    tight = client.post("/api/simulate", json={"preset": "base", "total_budget_override_inr": 260000}).json()
    assert tight["results"]["budget_feasible"] is False and tight["results"]["budget_headroom_inr"] == -39575
    assert any(w["code"] == "budget_shortfall" for w in tight["warnings"])


def test_portfolio_changes_flow_into_projection(fresh):
    assert fresh.patch("/api/campaigns/B05", json={"status": "stopped"}).status_code == 200
    sim = fresh.post("/api/simulate", json={"preset": "base"}).json()
    assert sim["results"]["projected_unique_attendees"] == 2294
    assert sim["results"]["budget_headroom_inr"] == 8425
    assert next(b for b in sim["bet_breakdown"] if b["campaign_id"] == "B05")["included"] is False
    # a new campaign with modelled levers is picked up too
    r = fresh.post("/api/campaigns", json={"campaign_name": "Metro Station Pop-ups", "channel": "offline", "owner_name": "Kabir",
                                          "planned_budget_inr": 5000, "status": "planned", "lever_new_leads": 100})
    assert r.status_code == 200 and r.json()["campaign_id"] == "N01"
    sim2 = fresh.post("/api/simulate", json={"preset": "base"}).json()
    assert sim2["inputs"]["new_bets_people"] == 500 and sim2["inputs"]["bets_budget_inr"] == 57000
    assert sim2["results"]["projected_unique_attendees"] > 2294


def test_custom_scenario_persists_and_is_used_by_default(fresh):
    r = fresh.post("/api/scenarios/apply", json={"preset": "custom", "show_up_rate": 0.88, "capacity_cap": 2400})
    assert r.status_code == 200 and r.json()["active_scenario"] == "custom"
    again = fresh.post("/api/simulate", json={}).json()  # default = active scenario
    assert again["preset_used"] == "custom" and again["inputs"]["show_up_rate"] == 0.88
    assert again["inputs"]["capacity_cap"] == 2400
    assert fresh.get("/api/overview").json()["targets"]["unique_capacity_cap"] == 2400


# ---------------------------------------------------------------- campaigns & adjustments
def test_campaign_edit_persists_and_validates(fresh):
    assert fresh.patch("/api/campaigns/C02", json={"planned_budget_inr": 70000, "status": "paused", "owner_name": "Riya"}).status_code == 200
    c = next(x for x in fresh.get("/api/campaigns").json()["campaigns"] if x["campaign_id"] == "C02")
    assert (c["planned_budget_inr"], c["status"], c["owner_name"]) == (70000, "paused", "Riya Kapoor")
    assert fresh.patch("/api/campaigns/C02", json={"owner_name": "Nobody"}).status_code == 422
    assert fresh.patch("/api/campaigns/C02", json={"status": "archived"}).status_code == 400
    assert fresh.patch("/api/campaigns/C02", json={}).status_code == 422
    assert fresh.patch("/api/campaigns/ZZZ", json={"status": "paused"}).status_code == 404
    assert fresh.post("/api/campaigns", json={"campaign_name": "X", "channel": "y"}).status_code == 422
    assert fresh.post("/api/campaigns", json={"campaign_name": "Bad dates", "channel": "test", "planned_start_at": "2025-04-01",
                                             "planned_end_at": "2025-03-01"}).status_code == 422


def test_funnel_adjustments_update_analytics_live_only(fresh):
    r = fresh.post("/api/adjustments", json={"campaign_id": "C04", "effective_date": "2025-03-15", "delta_registrations": 50,
                                            "delta_confirmed": 40, "delta_spend_inr": 2000, "reason": "Offline society sign-ups"})
    assert r.status_code == 200
    live = fresh.get("/api/overview?as_of=2025-03-15&mode=live").json()["kpis"]
    base = fresh.get("/api/overview?as_of=2025-03-15&mode=baseline").json()["kpis"]
    assert live["external_registrations"] == 1612 and live["confirmed_registrations"] == 1319 and live["net_spend_inr"] == 191575
    assert base["external_registrations"] == 1562 and base["net_spend_inr"] == 189575
    assert live["funnel_source_type"] == "user_adjusted_actual"
    c04 = next(c for c in fresh.get("/api/campaigns?as_of=2025-03-15").json()["campaigns"] if c["campaign_id"] == "C04")
    assert c04["actuals"]["source_type"] == "user_adjusted_actual"
    # the simulator starts from the adjusted confirmations
    sim = fresh.post("/api/simulate", json={"preset": "base"}).json()
    assert sim["inputs"]["starting_confirmed"] == 1319
    # attendee deltas before the festival are rejected; empty adjustments are rejected
    assert fresh.post("/api/adjustments", json={"campaign_id": "C04", "effective_date": "2025-03-15", "delta_attendees": 5, "reason": "x y z"}).status_code == 422
    assert fresh.post("/api/adjustments", json={"campaign_id": "C04", "effective_date": "2025-03-15", "reason": "nothing"}).status_code == 422
    adj_id = r.json()["id"]
    assert fresh.delete(f"/api/adjustments/{adj_id}").status_code == 200
    assert fresh.get("/api/overview?as_of=2025-03-15").json()["kpis"]["external_registrations"] == 1562


def test_post_event_attendee_adjustment_updates_cpa(fresh):
    fresh.post("/api/adjustments", json={"campaign_id": "C02", "effective_date": "2025-04-13", "delta_attendees": 60, "reason": "Late scan upload"})
    k = fresh.get("/api/overview?as_of=2025-04-20").json()["kpis"]
    assert k["unique_verified_external_attendees"] == 2110
    assert round(k["cost_per_attendee_inr"], 2) == round(274000 / 2110, 2)
    c02 = next(c for c in fresh.get("/api/campaigns?as_of=2025-04-20").json()["campaigns"] if c["campaign_id"] == "C02")
    assert c02["actuals"]["verified_attendees"] == 400 and c02["actuals"]["cost_per_attendee_inr"] == 232.5


def test_baseline_mode_is_read_only(fresh):
    fresh.post("/api/snapshot", json={"snapshot_date": "2025-03-15", "mode": "baseline"})
    assert fresh.post("/api/tasks", json={"title": "x task", "due_date": "2025-03-20"}).status_code == 409
    assert fresh.patch("/api/campaigns/B01", json={"status": "paused"}).status_code == 409
    assert fresh.patch("/api/constraints", json={"unique_capacity_cap": 2000}).status_code == 409
    assert fresh.get("/api/overview").status_code == 200
    fresh.post("/api/snapshot", json={"snapshot_date": "2025-03-15", "mode": "live"})


def test_constraints_update_feeds_budget(fresh):
    fresh.patch("/api/constraints", json={"total_budget_inr": 320000})
    ov = fresh.get("/api/overview?as_of=2025-03-15").json()
    assert ov["kpis"]["budget_remaining_inr"] == 130425 and ov["budget_plan"]["unallocated_reserve_inr"] == 20425
    sim = fresh.post("/api/simulate", json={"preset": "base"}).json()
    assert sim["results"]["budget_headroom_inr"] == 20425


# ---------------------------------------------------------------- tasks & experiments
def test_task_lifecycle_and_flags(fresh):
    data = fresh.get("/api/tasks").json()
    assert data["summary"]["total"] == 6 and data["summary"]["overdue"] == 1
    r = fresh.post("/api/tasks", json={"title": "Book metro signage", "owner_name": "Dev", "campaign_id": "B01",
                                      "due_date": "2025-03-20", "priority": "high"})
    tid = r.json()["id"]
    t = next(x for x in fresh.get("/api/tasks").json()["tasks"] if x["id"] == tid)
    assert t["owner_name"] == "Dev Malhotra" and t["is_upcoming"] is True and t["is_overdue"] is False
    fresh.patch(f"/api/tasks/{tid}", json={"status": "done", "due_date": "2025-03-10"})
    t = next(x for x in fresh.get("/api/tasks").json()["tasks"] if x["id"] == tid)
    assert t["status"] == "done" and t["is_overdue"] is False
    assert fresh.post("/api/tasks", json={"title": "bad", "due_date": "2025-02-30"}).status_code == 422
    assert fresh.post("/api/tasks", json={"title": "bad", "due_date": "2025-03-20", "campaign_id": "NOPE"}).status_code == 422
    assert fresh.post("/api/tasks", json={"title": "bad", "due_date": "2025-03-20", "owner_name": "Ghost"}).status_code == 422
    assert fresh.delete(f"/api/tasks/{tid}").status_code == 200
    assert fresh.patch(f"/api/tasks/{tid}", json={"status": "done"}).status_code == 404
    # overdue changes with the snapshot date
    fresh.post("/api/snapshot", json={"snapshot_date": "2025-03-25"})
    assert fresh.get("/api/tasks").json()["summary"]["overdue"] >= 4


@pytest.mark.parametrize("exp,payload,code", [
    ("EXP-B02", {"control_size": 100, "treatment_size": 100, "observed_value": 20.0}, "scale"),
    ("EXP-B02", {"control_size": 100, "treatment_size": 100, "observed_value": 19.99}, "change"),
    ("EXP-B02", {"control_size": 100, "treatment_size": 100, "observed_value": 10.0}, "change"),
    ("EXP-B02", {"control_size": 100, "treatment_size": 100, "observed_value": 9.99}, "stop"),
    ("EXP-B02", {"control_size": 99, "treatment_size": 100, "observed_value": 30.0}, "insufficient_evidence"),
    ("EXP-B03", {"treatment_size": 5, "observed_value": 180.0}, "scale"),
    ("EXP-B03", {"treatment_size": 5, "observed_value": 250.0}, "change"),
    ("EXP-B03", {"treatment_size": 5, "observed_value": 250.01}, "stop"),
    ("EXP-B03", {"treatment_size": 4, "observed_value": 100.0}, "insufficient_evidence"),
    ("EXP-B04", {"control_size": 100, "treatment_size": 100, "observed_value": 0}, "not_calculable"),
    ("EXP-B05", {"treatment_size": 30, "observed_value": 200.0}, "scale"),
    ("EXP-B05", {"treatment_size": 29, "observed_value": 150.0}, "insufficient_evidence"),
])
def test_experiment_gates_exact_boundaries(fresh, exp, payload, code):
    r = fresh.patch(f"/api/experiments/{exp}", json=payload).json()
    assert r["experiment"]["decision_code"] == code


def test_experiment_notes_and_clear(fresh):
    fresh.patch("/api/experiments/EXP-B01", json={"control_size": 120, "treatment_size": 120, "observed_value": 2.0, "notes": "Wave 1"})
    alerts = fresh.get("/api/alerts").json()["alerts"]
    assert any("stop expansion" in a["title"] for a in alerts)
    e = next(x for x in fresh.get("/api/experiments").json()["experiments"] if x["id"] == "EXP-B01")
    assert e["notes"] == "Wave 1" and e["decision_code"] == "stop"
    r = fresh.patch("/api/experiments/EXP-B01", json={"clear_observation": True}).json()
    assert r["experiment"]["observed_value"] is None and r["experiment"]["decision_code"] == "insufficient_evidence"


# ---------------------------------------------------------------- reset, revision history, alerts
def test_reset_restores_everything(fresh):
    fresh.patch("/api/campaigns/B03", json={"planned_budget_inr": 1})
    fresh.post("/api/tasks", json={"title": "temp", "due_date": "2025-03-20"})
    fresh.post("/api/adjustments", json={"campaign_id": "C01", "effective_date": "2025-03-10", "delta_spend_inr": 999, "reason": "temp row"})
    fresh.patch("/api/constraints", json={"unique_capacity_cap": 2000})
    assert fresh.get("/api/workspace").json()["change_count"] == 4
    fresh.post("/api/reset")
    ws = fresh.get("/api/workspace").json()
    assert ws["revision"] == 1 and ws["change_count"] == 0 and ws["snapshot_date"] == "2025-03-15"
    assert fresh.get("/api/tasks").json()["summary"]["total"] == 6
    assert fresh.get("/api/adjustments").json()["adjustments"] == []
    assert fresh.post("/api/simulate", json={"preset": "base"}).json()["results"]["projected_unique_attendees"] == 2321
    assert fresh.get("/api/data-quality").json()["dataset"]["immutable"] is True


def test_alerts_reflect_plan(fresh):
    titles = [a["title"] for a in fresh.get("/api/alerts").json()["alerts"]]
    assert any("Thin reserve: ₹425" in t for t in titles)
    assert any("projects 2,321 attendees" in t for t in titles)
    post = [a["title"] for a in fresh.get("/api/alerts?as_of=2025-04-20").json()["alerts"]]
    assert any("2,050 verified unique attendees (-150 vs 2,200 goal)" in t for t in post)


def test_diagnosis_findings(client):
    d = client.get("/api/diagnosis?as_of=2025-04-20&mode=baseline").json()
    ids = {f["id"] for f in d["findings"]}
    assert {"DIAG-PAID-CONCENTRATION", "DIAG-UNDERPERFORMERS", "DIAG-CONFIRMED-NOSHOWS"} <= ids
    paid = next(f for f in d["findings"] if f["id"] == "DIAG-PAID-CONCENTRATION")
    assert "25.1% of all" in paid["evidence"] and "26.8% of the 1,925" in paid["evidence"]


# ---------------------------------------------------------------- branding, static UI & secrets
def test_branding_and_static_assets(client):
    h = client.get("/health").json()
    assert h["service"] == "Vistara" and h["tagline"] == "Intelligence in Every Move."
    html = client.get("/").text
    assert "<title>Vistara" in html and "Vistara AI Analyst" in html and "Vistara Command Center" in html
    assert client.get("/static/vendor/chart.umd.min.js").status_code == 200
    assert client.get("/static/js/app.js").status_code == 200
    assert client.get("/api/overview").headers["cache-control"] == "no-store"
    for p in list((ROOT / "app").rglob("*.py")) + list((ROOT / "app" / "static").rglob("*.[hj][ts]*")):
        if "vendor" in p.parts:
            continue
        assert "GrowthOS" not in p.read_text(encoding="utf-8"), p


def test_env_example_has_no_secret():
    env = (ROOT / ".env.example").read_text()
    line = next(l for l in env.splitlines() if l.startswith("GEMINI_API_KEY"))
    assert line.strip() == "GEMINI_API_KEY="
    gi = (ROOT / ".gitignore").read_text()
    assert ".env" in gi and "data/*.db" in gi


def test_post_event_budget_plan_not_double_counted(client):
    bp = client.get("/api/overview?as_of=2025-04-20&mode=baseline").json()["budget_plan"]
    assert bp["plan_applies"] is False and bp["unallocated_reserve_inr"] == 26000

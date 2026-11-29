"""Core regression tests carried over from the original suite (updated for Vistara)."""
from app.ai.tools import CopilotToolset
from app.database import SessionLocal


def test_health_and_dictionary(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    d = client.get("/api/dictionary").json()
    assert len(d["workbook_checksum"]) == 64
    assert d["ingestion_audit"]["daily_marketing"] == {"raw": 483, "deduplicated": 481}
    assert d["ingestion_audit"]["registration_history"] == {"raw": 5911, "deduplicated": 5907}
    assert d["ingestion_audit"]["checkins"] == {"raw": 3390, "deduplicated": 3370}


def test_snapshot_isolation_and_targets(client):
    r14 = client.get("/api/overview?as_of=2025-03-14").json()
    assert r14["targets"]["target_version"] == "Attendee launch plan"
    assert r14["targets"]["marketing_budget_inr"] == 240000
    assert r14["kpis"]["net_spend_inr"] == 189575
    assert r14["kpis"]["budget_remaining_inr"] == 50425
    assert r14["kpis"]["unique_verified_external_attendees"] == 0
    assert r14["kpis"]["cost_per_attendee_inr"] is None

    r15 = client.get("/api/overview?as_of=2025-03-15").json()
    assert r15["targets"]["target_version"] == "Attendee revised plan"
    assert r15["targets"]["marketing_budget_inr"] == 300000
    assert r15["kpis"]["net_spend_inr"] == 189575
    assert r15["kpis"]["budget_remaining_inr"] == 110425
    assert r15["kpis"]["identified_external_people"] == 2393
    assert r15["kpis"]["external_registrations"] == 1562
    assert r15["kpis"]["confirmed_registrations"] == 1279
    assert r15["kpis"]["unregistered_eligible_people"] == 734
    assert r15["kpis"]["unique_verified_external_attendees"] == 0

    r20 = client.get("/api/overview?as_of=2025-04-20").json()
    assert r20["kpis"]["net_spend_inr"] == 274000
    assert r20["kpis"]["identified_external_people"] == 3625
    assert r20["kpis"]["external_registrations"] == 2800
    assert r20["kpis"]["confirmed_registrations"] == 2500
    assert r20["kpis"]["verified_admissions_total"] == 3250
    assert r20["kpis"]["unique_verified_external_attendees"] == 2050
    assert r20["kpis"]["walkin_attendees"] == 125
    assert r20["kpis"]["confirmed_to_attended_pct"] == 77.0


def test_campaign_cpa_and_conversion_accuracy(client):
    camps = {c["campaign_id"]: c for c in client.get("/api/campaigns?as_of=2025-04-20").json()["campaigns"]}
    assert camps["C05"]["campaign_name"] == "Student Referrals"
    assert camps["C05"]["actuals"]["spend_inr"] == 19000
    assert camps["C05"]["actuals"]["verified_attendees"] == 275
    assert camps["C05"]["actuals"]["cost_per_attendee_inr"] == 69.09

    assert camps["C04"]["actuals"]["cost_per_attendee_inr"] == 80.52
    assert camps["C02"]["actuals"]["cost_per_attendee_inr"] == 273.53
    assert camps["C03"]["actuals"]["cost_per_attendee_inr"] == 337.14

    # Weighted score check (Campus Takeover B03 = 4.00/5)
    assert camps["B01"]["weighted_score"] == 4.5
    assert camps["B02"]["weighted_score"] == 4.45
    assert camps["B03"]["weighted_score"] == 4.0
    assert camps["B04"]["weighted_score"] == 3.65
    assert camps["B05"]["weighted_score"] == 2.6


def test_simulation_presets_and_constraints(client):
    nb = client.post("/api/simulate", json={"preset": "no_new_bets", "as_of": "2025-03-15"}).json()
    assert nb["results"]["projected_unique_attendees"] == 1862

    base = client.post("/api/simulate", json={"preset": "base", "as_of": "2025-03-15"}).json()
    assert base["results"]["projected_unique_attendees"] == 2321
    assert base["results"]["delta_vs_no_new_bets"] == 459
    assert base["results"]["budget_feasible"] is True
    assert base["results"]["budget_headroom_inr"] == 425

    # Reduce total budget to 2.60L -> shortfall of 39,575
    tight = client.post(
        "/api/simulate",
        json={"preset": "base", "total_budget_override_inr": 260000, "as_of": "2025-03-15"},
    ).json()
    assert tight["results"]["budget_feasible"] is False
    assert tight["results"]["budget_headroom_inr"] == -39575

    # 90% show-up + capacity cap 2,000
    capped = client.post(
        "/api/simulate",
        json={"preset": "base", "show_up_rate": 0.90, "capacity_cap": 2000, "as_of": "2025-03-15"},
    ).json()
    assert capped["results"]["capacity_constrained"] is True
    assert capped["results"]["projected_unique_attendees"] == 2000


def test_validation_guards(client):
    # Negative planned budget rejected
    bad_camp = client.post("/api/campaigns", json={
        "campaign_name": "Invalid Budget",
        "channel": "test",
        "planned_budget_inr": -500,
    })
    assert bad_camp.status_code == 422

    # Show-up rate > 100% rejected
    bad_sim = client.post("/api/simulate", json={"show_up_rate": 1.25})
    assert bad_sim.status_code == 422


def test_experiment_gate_boundaries(client):
    # Insufficient sample gate
    r1 = client.patch("/api/experiments/EXP-B01", json={"control_size": 50, "treatment_size": 50, "observed_value": 12.0}).json()
    assert r1["experiment"]["decision_code"] == "insufficient_evidence"

    # Scale equality boundary (>= 8.0)
    r2 = client.patch("/api/experiments/EXP-B01", json={"control_size": 100, "treatment_size": 100, "observed_value": 8.0}).json()
    assert r2["experiment"]["decision_code"] == "scale"

    # Change range (3.0 <= val < 8.0)
    r3 = client.patch("/api/experiments/EXP-B01", json={"observed_value": 3.0}).json()
    assert r3["experiment"]["decision_code"] == "change"

    # Stop (< 3.0)
    r4 = client.patch("/api/experiments/EXP-B01", json={"observed_value": 2.9}).json()
    assert r4["experiment"]["decision_code"] == "stop"

    # Lower-is-better CPA gate (EXP-B05: scale <= 200, stop > 350)
    r5 = client.patch("/api/experiments/EXP-B05", json={"treatment_size": 30, "observed_value": 350.0}).json()
    assert r5["experiment"]["decision_code"] == "change"
    r6 = client.patch("/api/experiments/EXP-B05", json={"treatment_size": 30, "observed_value": 351.0}).json()
    assert r6["experiment"]["decision_code"] == "stop"


def test_spend_adjustment_and_reset(client):
    # Add ₹5,000 spend adjustment on Paid Social (C02)
    adj = client.post("/api/adjustments", json={
        "campaign_id": "C02",
        "effective_date": "2025-03-15",
        "delta_spend_inr": 5000,
        "reason": "Late invoice reconciliation",
    })
    assert adj.status_code == 200

    ov = client.get("/api/overview?as_of=2025-03-15&mode=live").json()
    assert ov["kpis"]["net_spend_inr"] == 194575
    assert ov["kpis"]["spend_source_type"] == "user_adjusted_actual"

    # Baseline mode must ignore user adjustments
    ov_base = client.get("/api/overview?as_of=2025-03-15&mode=baseline").json()
    assert ov_base["kpis"]["net_spend_inr"] == 189575
    assert ov_base["kpis"]["spend_source_type"] == "baseline_actual"

    # Reset restores live workspace back to baseline
    rst = client.post("/api/reset")
    assert rst.status_code == 200
    ov_after = client.get("/api/overview?as_of=2025-03-15&mode=live").json()
    assert ov_after["kpis"]["net_spend_inr"] == 189575


def test_ai_tools_and_confirmation_gate(client):
    db = SessionLocal()
    try:
        ts = CopilotToolset(db=db, conversation_id="pytest_conv", default_as_of="2025-03-15")
        # Zero divisor guard
        err_calc = ts.calculate("divide", [100, 0])
        assert err_calc["status"] == "error"

        # Missing data check
        mdef = ts.get_metric_definition("university_breakdown")
        assert mdef["source_type"] == "insufficient_data"

        # Stage task 1 -> reject -> confirm no task created
        before_cnt = len(client.get("/api/tasks").json()["tasks"])
        staged1 = ts.create_task(title="Investigate Paid Social drop-off", owner="Arjun Verma",
                                 campaign="C02", due_date="2025-03-18", priority="high")
        assert staged1["staged_for_confirmation"] is True
        assert len(client.get("/api/tasks").json()["tasks"]) == before_cnt

        rej = client.post(f"/api/actions/{staged1['action_id']}/reject")
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"
        assert len(client.get("/api/tasks").json()["tasks"]) == before_cnt

        # Stage task 2 -> confirm -> idempotent repeat confirm
        staged2 = ts.create_task(title="Investigate Paid Social drop-off", owner="Arjun Verma",
                                 campaign="C02", due_date="2025-03-18", priority="high")
        conf1 = client.post(f"/api/actions/{staged2['action_id']}/confirm")
        assert conf1.status_code == 200
        assert conf1.json()["status"] == "confirmed"
        assert len(client.get("/api/tasks").json()["tasks"]) == before_cnt + 1

        # Re-confirm must NOT duplicate task
        conf2 = client.post(f"/api/actions/{staged2['action_id']}/confirm")
        assert conf2.status_code == 200
        assert len(client.get("/api/tasks").json()["tasks"]) == before_cnt + 1

        # Stale workspace revision must reject with 409 Conflict
        staged_stale = ts.create_task(title="Stale revision test", owner="Nisha Rao",
                                      campaign="B01", due_date="2025-03-25", priority="low")
        # Mutate workspace so revision increments
        client.patch("/api/constraints", json={"unique_capacity_cap": 2550})
        conflict = client.post(f"/api/actions/{staged_stale['action_id']}/confirm")
        assert conflict.status_code == 409
    finally:
        db.close()
        client.post("/api/reset")


def test_drilldown_trends_and_scenario_persistence(client):
    detail = client.get("/api/campaigns/C02?as_of=2025-04-20")
    assert detail.status_code == 200
    d_json = detail.json()
    assert len(d_json["daily_series"]) > 0
    assert d_json["actuals"]["spend_inr"] == 93000

    trends = client.get("/api/trends?as_of=2025-03-15&granularity=week")
    assert trends.status_code == 200
    assert len(trends.json()["series"]) >= 8

    applied = client.post(
        "/api/scenarios/apply",
        json={"preset": "custom", "show_up_rate": 0.88, "capacity_cap": 2400},
    )
    assert applied.status_code == 200
    assert applied.json()["active_scenario"] == "custom"
    ov = client.get("/api/overview").json()
    assert ov["active_scenario"] == "custom"
    assert ov["targets"]["unique_capacity_cap"] == 2400
    client.post("/api/reset")

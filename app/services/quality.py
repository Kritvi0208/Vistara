"""Data provenance and data-quality checks (recomputed from immutable source tables)."""
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    AuditLog,
    SourceCheckin,
    SourceDailyMarketing,
    SourceMetadata,
    SourcePerson,
    SourceRegistration,
)
from app.services.analytics import compute_overview
from app.services.snapshots import get_workspace

# Expected audited values for the supplied workbook (documented in README §6).
EXPECTED = {
    "daily_marketing": (483, 481),
    "people": (3685, 3685),
    "registration_history": (5911, 5907),
    "checkins": (3390, 3370),
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_data_quality(db: Session) -> Dict[str, Any]:
    meta = {m.key: m.value for m in db.query(SourceMetadata).all()}
    audit = json.loads(meta.get("ingestion_audit", "{}"))
    stored = meta.get("workbook_checksum", "")
    wb_path = Path(get_settings().original_workbook_path)
    current = _sha256(wb_path) if wb_path.exists() else None

    checks: List[Dict[str, Any]] = []

    def add(group: str, name: str, actual, expected, rule: str):
        checks.append({
            "group": group, "check": name, "actual": actual, "expected": expected,
            "status": "pass" if actual == expected else "fail", "rule": rule,
        })

    add("Provenance", "Workbook SHA-256 unchanged since ingestion", current, stored,
        "Original workbook is read-only; checksum recomputed from disk on every request")
    for key, (raw, dedup) in EXPECTED.items():
        a = audit.get(key, {})
        add("Deduplication", f"{key.replace('_', ' ').title()} raw → deduplicated",
            f"{a.get('raw')} → {a.get('deduplicated')}", f"{raw} → {dedup}",
            "Identical stable IDs from import retries kept once")

    types = dict(db.query(SourcePerson.person_type, func.count()).group_by(SourcePerson.person_type).all())
    add("Exclusions", "External people (internal/staff/test excluded)", types.get("external", 0), 3625,
        "person_type = 'external' only; 40 internal, 10 staff, 10 test excluded")
    ext_ids = {p for (p,) in db.query(SourcePerson.person_id).filter(SourcePerson.person_type == "external")}
    regs = [r for (r,) in db.query(SourceRegistration.person_id)]
    add("Exclusions", "External registrations", sum(1 for r in regs if r in ext_ids), 2800,
        "Registrations joined to external people only (raw 2,840)")

    final = compute_overview(db, as_of_date="2025-04-20", mode="baseline")["kpis"]
    add("Attendance", "Final external confirmations", final["confirmed_registrations"], 2500,
        "Latest status before next-day 00:00 IST = confirmed")
    add("Attendance", "Verified external admissions (events)", final["verified_admissions_total"], 3250,
        "result='admitted' AND verification='verified' AND external")
    add("Attendance", "Unique verified external attendees", final["unique_verified_external_attendees"], 2050,
        "COUNT(DISTINCT person_id) across both days — repeat entries counted once")
    add("Attendance", "Visitors on both days", final["repeat_both_days_attendees"], 725,
        "Day-1 ∩ Day-2 unique visitors (1,430 + 1,345 − 725 = 2,050)")
    add("Attendance", "Unattributed walk-ins", final["walkin_attendees"], 125,
        "Verified attendees with no registration record")
    add("Attendance", "Confirmed → attended rate", final["confirmed_to_attended_pct"], 77.0,
        "(2,050 − 125 walk-ins) ÷ 2,500 confirmations")
    total_spend = db.query(func.sum(SourceDailyMarketing.marketing_spend_inr)).scalar() or 0
    add("Spend", "Final net marketing spend (₹)", int(total_spend), 274000,
        "Sum of deduplicated Daily Marketing incl. 4 negative vendor credits")
    m15 = compute_overview(db, as_of_date="2025-03-15", mode="baseline")["kpis"]
    add("Snapshot 15 Mar", "Spend to date (₹)", m15["net_spend_inr"], 189575, "activity_date ≤ 2025-03-15")
    add("Snapshot 15 Mar", "Identified external people", m15["identified_external_people"], 2393,
        "first_seen_at < 2025-03-16T00:00+05:30")
    add("Snapshot 15 Mar", "Confirmed registrations", m15["confirmed_registrations"], 1279,
        "Status as of end of 15 Mar IST — no future leakage")
    add("Snapshot 15 Mar", "Eligible unregistered (no opt-out)", m15["unregistered_eligible_people"], 734,
        "831 unregistered minus those with an opted_out event before cutoff")
    late = db.query(SourceCheckin).filter(SourceCheckin.occurred_at < "2025-03-16").count()
    add("Snapshot 15 Mar", "Check-ins visible before the festival", late, 0,
        "No attendance can leak into pre-event snapshots")

    passed = sum(1 for c in checks if c["status"] == "pass")
    return {
        "dataset": {
            "file": wb_path.name,
            "description": "CampusFest 2025 attendee acquisition workbook supplied with the assignment (synthetic records).",
            "history_start": meta.get("history_start"),
            "history_end": meta.get("history_end"),
            "timezone": meta.get("timezone", "Asia/Kolkata"),
            "currency": meta.get("currency", "INR"),
            "stored_checksum": stored,
            "current_checksum": current,
            "immutable": current == stored,
        },
        "ingestion_audit": audit,
        "checks": checks,
        "summary": {"passed": passed, "total": len(checks)},
    }


def workspace_info(db: Session) -> Dict[str, Any]:
    ws = get_workspace(db)
    changes = db.query(AuditLog).count()
    last = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
    return {
        "snapshot_date": ws.snapshot_date,
        "mode": ws.mode,
        "revision": ws.revision,
        "active_scenario": ws.active_scenario,
        "updated_at": ws.updated_at,
        "change_count": changes,
        "last_change": {
            "entity_type": last.entity_type, "entity_id": last.entity_id,
            "operation": last.operation, "actor": last.actor, "created_at": last.created_at,
        } if last else None,
    }

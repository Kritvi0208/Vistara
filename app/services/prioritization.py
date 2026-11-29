from typing import Any, Dict

from app.models import ExperimentItem


def compute_weighted_score(
    impact: float,
    efficiency: float,
    confidence: float,
    speed: float,
    feasibility: float,
) -> float:
    """Weighted decision matrix: 0.35*I + 0.25*E + 0.20*C + 0.10*S + 0.10*F."""
    return round(
        0.35 * impact
        + 0.25 * efficiency
        + 0.20 * confidence
        + 0.10 * speed
        + 0.10 * feasibility,
        2,
    )


def evaluate_experiment_gate(exp: ExperimentItem) -> Dict[str, Any]:
    """
    Evaluate unambiguous scale/change/stop decision rules:
    - Insufficient sample gate -> Continue testing / insufficient evidence
    - Scale threshold includes equality
    - Change range excludes scale boundary and includes stop boundary
    - Beyond stop boundary -> Stop expansion
    """
    has_sample = (
        exp.observed_value is not None
        and exp.treatment_size >= exp.min_sample_size
        and (
            exp.min_sample_unit != "people_per_arm"
            or exp.control_size >= exp.min_sample_size
        )
    )

    sample_note = (
        f"Needs >= {exp.min_sample_size} {exp.min_sample_unit.replace('_', ' ')}"
        + (" in both arms" if exp.min_sample_unit == "people_per_arm" else "")
    )
    if not has_sample:
        decision = "Continue testing (insufficient evidence)"
        code = "insufficient_evidence"
    elif exp.metric_type == "cost_per_attendee" and exp.observed_value <= 0:
        # Zero/negative incremental conversions make incremental CPA meaningless: never auto-scale.
        decision = "Not calculable (no positive incremental conversions)"
        code = "not_calculable"
    elif exp.higher_is_better:
        val = exp.observed_value
        if val >= exp.scale_threshold:
            decision = "Scale"
            code = "scale"
        elif val >= exp.stop_threshold:
            decision = "Change / Iterate"
            code = "change"
        else:
            decision = "Stop expansion"
            code = "stop"
    else:
        val = exp.observed_value
        if val <= exp.scale_threshold:
            decision = "Scale"
            code = "scale"
        elif val <= exp.stop_threshold:
            decision = "Change / Iterate"
            code = "change"
        else:
            decision = "Stop expansion"
            code = "stop"

    return {
        "id": exp.id,
        "name": exp.name,
        "campaign_id": exp.campaign_id,
        "hypothesis": exp.hypothesis,
        "early_indicator": exp.early_indicator,
        "metric_type": exp.metric_type,
        "metric_unit": exp.metric_unit,
        "scale_threshold": exp.scale_threshold,
        "stop_threshold": exp.stop_threshold,
        "higher_is_better": exp.higher_is_better,
        "min_sample_size": exp.min_sample_size,
        "min_sample_unit": exp.min_sample_unit,
        "control_size": exp.control_size,
        "treatment_size": exp.treatment_size,
        "observed_value": exp.observed_value,
        "status": exp.status,
        "decision_code": code,
        "decision_label": decision,
        "biggest_risk": exp.biggest_risk,
        "corrective_action": exp.corrective_action,
        "notes": getattr(exp, "notes", "") or "",
        "sample_requirement": sample_note,
        "updated_at": exp.updated_at,
    }

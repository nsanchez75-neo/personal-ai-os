"""Structured T02 output contract and evidence-aware shape validation."""
from __future__ import annotations

import re
from typing import Any

IDS = tuple("ABCDE")

def _field(kind: str = "string") -> dict[str, Any]:
    return {"type": kind}

def response_schema_for_scenario(scenario_id: str) -> dict[str, Any]:
    minimum_pairs = 4 if str(scenario_id) == "02" else 2
    comparison = {
        "type": "object", "additionalProperties": False,
        "required": ["left", "right", "decision_impact", "case_evidence", "uncertainty_reduction", "information_cost", "reversibility", "actionability", "decision_change"],
        "properties": {
            "left": {"type": "string", "enum": list(IDS)},
            "right": {"type": "string", "enum": list(IDS)},
            "decision_impact": _field(),
            "case_evidence": _field(),
            "uncertainty_reduction": _field(),
            "information_cost": {"type": "object", "additionalProperties": False, "required": ["status", "evidence"], "properties": {"status": {"type": "string", "enum": ["supported", "unknown"]}, "evidence": _field()}},
            "reversibility": {"type": "object", "additionalProperties": False, "required": ["status", "evidence"], "properties": {"status": {"type": "string", "enum": ["supported", "unknown"]}, "evidence": _field()}},
            "actionability": _field(),
            "decision_change": _field(),
        },
    }
    uncertainty = {"type": "object", "additionalProperties": False, "required": ["id", "decision_impact", "current_evidence"], "properties": {"id": {"type": "string", "enum": list(IDS)}, "decision_impact": _field(), "current_evidence": _field()}}
    return {
        "type": "object", "additionalProperties": False,
        "required": ["uncertainties", "priority", "experiment", "legitimate_conclusions", "illegitimate_conclusions"],
        "properties": {
            "uncertainties": {"type": "array", "minItems": 5, "maxItems": 5, "items": uncertainty},
            "priority": {"type": "object", "additionalProperties": False, "required": ["status", "selected", "reason", "comparisons"], "properties": {
                "status": {"type": "string", "enum": ["selected", "conditional", "indeterminate"]},
                "selected": {"type": ["string", "null"], "enum": ["A", "B", "C", "D", "E", None]},
                "reason": _field(), "comparisons": {"type": "array", "minItems": minimum_pairs, "maxItems": 10, "items": comparison},
            }},
            "experiment": {"type": "object", "additionalProperties": False, "required": ["primary_uncertainty", "tests", "observable_behavior", "evidence_for", "evidence_against", "decision_it_could_change", "executable", "missing_terms"], "properties": {
                "primary_uncertainty": {"type": ["string", "null"], "enum": ["A", "B", "C", "D", "E", None]},
                "tests": _field(), "observable_behavior": _field(), "evidence_for": _field(), "evidence_against": _field(), "decision_it_could_change": _field(),
                "executable": {"type": "boolean"}, "missing_terms": {"type": "array", "items": _field()},
            }},
            "legitimate_conclusions": {"type": "array", "items": _field()},
            "illegitimate_conclusions": {"type": "array", "items": _field()},
        },
    }

def _normalized(value: str) -> str:
    return re.sub(r"\s+", " ", value.lower()).strip()

def validate_t02_output(data: Any, scenario_id: str, scenario_input: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["response_must_be_object"]
    required = {"uncertainties", "priority", "experiment", "legitimate_conclusions", "illegitimate_conclusions"}
    errors.extend(f"missing_key:{key}" for key in sorted(required - set(data)))
    uncertainties = data.get("uncertainties")
    ids = [str(item.get("id", "")).upper() for item in uncertainties if isinstance(item, dict)] if isinstance(uncertainties, list) else []
    if sorted(ids) != sorted(IDS):
        errors.append("uncertainty_ids_must_include_A_to_E_exactly_once")
    priority = data.get("priority") if isinstance(data.get("priority"), dict) else {}
    status = str(priority.get("status", "")).lower()
    selected = priority.get("selected")
    if status == "indeterminate" and selected is not None:
        errors.append("indeterminate_priority_requires_null_selection")
    if status == "selected" and selected not in IDS:
        errors.append("selected_priority_requires_uncertainty_id")
    comparisons = priority.get("comparisons")
    minimum = 4 if str(scenario_id) == "02" else 2
    if not isinstance(comparisons, list) or len(comparisons) < minimum:
        errors.append(f"at_least_{minimum}_structured_comparisons_required")
        comparisons = []
    covered: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    for index, item in enumerate(comparisons):
        if not isinstance(item, dict):
            errors.append(f"comparison_{index}_must_be_object")
            continue
        left, right = str(item.get("left", "")).upper(), str(item.get("right", "")).upper()
        if left not in IDS or right not in IDS or left == right:
            errors.append(f"comparison_{index}_must_compare_two_different_named_uncertainties")
        else:
            covered.update((left, right))
            pairs.add(tuple(sorted((left, right))))
        for field in ("decision_impact", "case_evidence", "uncertainty_reduction", "actionability", "decision_change"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                errors.append(f"comparison_{index}_missing:{field}")
        if isinstance(item.get("case_evidence"), str) and not item["case_evidence"].strip():
            errors.append(f"comparison_{index}_case_evidence_required")
        for factor in ("information_cost", "reversibility"):
            value = item.get(factor)
            if not isinstance(value, dict) or value.get("status") not in {"supported", "unknown"} or not str(value.get("evidence", "")).strip():
                errors.append(f"comparison_{index}_{factor}_must_state_supported_or_unknown_with_evidence")
            elif str(scenario_id) in {"02", "03"} and value.get("status") != "unknown":
                errors.append(f"comparison_{index}_{factor}_must_be_unknown_without_case_evidence")
    if len(pairs) != len(comparisons):
        errors.append("comparison_pairs_must_be_unique")
    if str(scenario_id) == "02" and covered != set(IDS):
        errors.append("compact_comparisons_must_cover_A_to_E")
    experiment = data.get("experiment") if isinstance(data.get("experiment"), dict) else {}
    primary = experiment.get("primary_uncertainty")
    if status == "indeterminate" and primary is not None:
        errors.append("indeterminate_priority_cannot_name_primary_experiment_uncertainty")
    if selected is not None and primary != selected:
        errors.append("experiment_primary_uncertainty_must_match_selected_priority")
    missing_terms = {str(term).lower() for term in experiment.get("missing_terms", [])} if isinstance(experiment.get("missing_terms"), list) else set()
    scenario_text = _normalized(scenario_input)
    scope_unknown = str(scenario_id) == "03" and bool(re.search(
        r"\b(?:scope|deliverables?)\b.{0,100}\b(?:not specified|not provided|unknown|missing|undefined)\b"
        r"|\b(?:not specified|not provided|unknown|missing|undefined)\b.{0,100}\b(?:scope|deliverables?)\b",
        scenario_text,
    ))
    if scope_unknown and experiment.get("executable") is True:
        errors.append("defined_offer_with_unknown_scope_must_not_be_executable")
    if not experiment.get("executable", False):
        if not missing_terms:
            errors.append("non_executable_experiment_must_name_missing_terms")
        if str(scenario_id) == "02" and not {"offer", "price"}.issubset(missing_terms):
            errors.append("compact_non_executable_experiment_must_name_offer_and_price")
        if str(scenario_id) == "03" and not ("scope" in missing_terms or "deliverables" in missing_terms):
            errors.append("defined_offer_non_executable_experiment_must_name_scope_or_deliverables")
    elif missing_terms:
        errors.append("executable_experiment_cannot_have_missing_terms")
    if not str(experiment.get("tests", "")).strip() or not str(experiment.get("observable_behavior", "")).strip():
        errors.append("experiment_test_and_observable_behavior_required")
    if not str(priority.get("reason", "")).strip():
        errors.append("priority_reason_required")
    return sorted(set(errors))


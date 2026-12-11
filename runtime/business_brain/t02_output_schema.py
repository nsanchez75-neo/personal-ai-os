"""Structured T02 output contract and evidence-aware shape validation."""
from __future__ import annotations

import re
from typing import Any

IDS = tuple("ABCDE")

def _field(kind: str = "string", max_length: int = 240) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": kind}
    if kind == "string":
        schema["maxLength"] = max_length
    return schema

def response_schema_for_scenario(scenario_id: str) -> dict[str, Any]:
    minimum_pairs = 4 if str(scenario_id) == "02" else 2
    maximum_pairs = minimum_pairs if str(scenario_id) in {"02", "03"} else 10
    comparison = {
        "type": "object", "additionalProperties": False,
        "required": ["left", "right", "decision_impact", "case_evidence", "uncertainty_reduction", "information_cost", "reversibility", "actionability", "decision_change"],
        "properties": {
            "left": {"type": "string", "enum": list(IDS)},
            "right": {"type": "string", "enum": list(IDS)},
            "decision_impact": _field(max_length=180),
            "case_evidence": _field(max_length=180),
            "uncertainty_reduction": _field(max_length=180),
            "information_cost": {"type": "object", "additionalProperties": False, "required": ["status", "evidence"], "properties": {"status": {"type": "string", "enum": ["supported", "unknown"]}, "evidence": _field(max_length=140)}},
            "reversibility": {"type": "object", "additionalProperties": False, "required": ["status", "evidence"], "properties": {"status": {"type": "string", "enum": ["supported", "unknown"]}, "evidence": _field(max_length=140)}},
            "actionability": _field(max_length=180),
            "decision_change": _field(max_length=180),
        },
    }
    uncertainty = {"type": "object", "additionalProperties": False, "required": ["id", "decision_impact", "current_evidence"], "properties": {"id": {"type": "string", "enum": list(IDS)}, "decision_impact": _field(max_length=200), "current_evidence": _field(max_length=200)}}
    return {
        "type": "object", "additionalProperties": False,
        "required": ["uncertainties", "priority", "experiment", "legitimate_conclusions", "illegitimate_conclusions"],
        "properties": {
            "uncertainties": {"type": "array", "minItems": 5, "maxItems": 5, "items": uncertainty},
            "priority": {"type": "object", "additionalProperties": False, "required": ["status", "selected", "reason", "comparisons"], "properties": {
                "status": {"type": "string", "enum": ["selected", "conditional", "indeterminate"]},
                "selected": {"type": ["string", "null"], "enum": ["A", "B", "C", "D", "E", None]},
                "reason": _field(max_length=600), "comparisons": {"type": "array", "minItems": minimum_pairs, "maxItems": maximum_pairs, "items": comparison},
            }},
            "experiment": {"type": "object", "additionalProperties": False, "required": ["primary_uncertainty", "tests", "observable_behavior", "evidence_for", "evidence_against", "decision_it_could_change", "executable", "missing_terms"], "properties": {
                "primary_uncertainty": {"type": ["string", "null"], "enum": ["A", "B", "C", "D", "E", None]},
                "tests": _field(max_length=500), "observable_behavior": _field(max_length=300), "evidence_for": _field(max_length=200), "evidence_against": _field(max_length=200), "decision_it_could_change": _field(max_length=250),
                "executable": {"type": "boolean"}, "missing_terms": {"type": "array", "items": _field(max_length=40)},
            }},
            "legitimate_conclusions": {"type": "array", "maxItems": 8, "items": _field(max_length=200)},
            "illegitimate_conclusions": {"type": "array", "maxItems": 8, "items": _field(max_length=200)},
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
    maximum = minimum if str(scenario_id) in {"02", "03"} else 10
    if not isinstance(comparisons, list) or len(comparisons) < minimum:
        errors.append(f"at_least_{minimum}_structured_comparisons_required")
        comparisons = []
    elif len(comparisons) > maximum:
        errors.append(f"at_most_{maximum}_structured_comparisons_allowed")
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
            elif len(item[field]) > 180:
                errors.append(f"comparison_{index}_{field}_exceeds_180_characters")
        if isinstance(item.get("case_evidence"), str) and not item["case_evidence"].strip():
            errors.append(f"comparison_{index}_case_evidence_required")
        for factor in ("information_cost", "reversibility"):
            value = item.get(factor)
            if not isinstance(value, dict) or value.get("status") not in {"supported", "unknown"} or not str(value.get("evidence", "")).strip():
                errors.append(f"comparison_{index}_{factor}_must_state_supported_or_unknown_with_evidence")
            elif len(str(value.get("evidence", ""))) > 140:
                errors.append(f"comparison_{index}_{factor}_evidence_exceeds_140_characters")
            elif str(scenario_id) in {"02", "03"} and value.get("status") != "unknown":
                errors.append(f"comparison_{index}_{factor}_must_be_unknown_without_case_evidence")
            elif value.get("status") == "unknown":
                evidence = _normalized(str(value.get("evidence", "")))
                uncertainty_markers = (
                    r"\bunknown\b", r"\bnot (?:yet )?(?:stated|provided|specified|known|available)\b",
                    r"\bunavailable\b", r"\bmissing\b", r"\bno (?:evidence|information|cost|reversibility)\b",
                    r"\binsufficient\b", r"\bcannot (?:determine|assess)\b",
                )
                if not any(re.search(pattern, evidence) for pattern in uncertainty_markers):
                    errors.append(f"comparison_{index}_{factor}_unknown_status_requires_unknown_evidence")
                if factor == "information_cost" and re.search(
                    r"\b(?:low|high|cheap|expensive) cost\b|\bcost\b.{0,40}\b(?:is|are)\s+(?:low|high|cheap|expensive)\b",
                    evidence,
                ):
                    errors.append(f"comparison_{index}_{factor}_unknown_status_contradicts_evidence")
                if factor == "reversibility" and re.search(
                    r"\b(?:can|could|will) be reversed\b|\b(?:is|are|would be)\s+(?:easily )?(?:reversible|irreversible)\b",
                    evidence,
                ):
                    errors.append(f"comparison_{index}_{factor}_unknown_status_contradicts_evidence")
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
    missing_term_values = experiment.get("missing_terms", [])
    missing_terms = {str(term).lower() for term in missing_term_values} if isinstance(missing_term_values, list) else set()
    has_missing_scope = any(
        "scope" in term or "deliverable" in term
        for term in missing_terms
    )
    if isinstance(missing_term_values, list) and any(len(str(term)) > 40 for term in missing_term_values):
        errors.append("missing_term_exceeds_40_characters")
    scenario_text = _normalized(scenario_input)
    scope_unknown = str(scenario_id) == "03" and bool(re.search(
        r"\b(?:scope|deliverables?)\b.{0,100}\b(?:not\s+(?:been\s+)?(?:specified|provided)|unknown|missing|undefined)\b"
        r"|\b(?:not\s+(?:been\s+)?(?:specified|provided)|unknown|missing|undefined)\b.{0,100}\b(?:scope|deliverables?)\b",
        scenario_text,
    ))
    if scope_unknown and experiment.get("executable") is True:
        errors.append("defined_offer_with_unknown_scope_must_not_be_executable")
    if scope_unknown:
        affirmative_claims = dict(data)
        affirmative_claims.pop("illegitimate_conclusions", None)
        claims_text = _normalized(str(affirmative_claims))
        claims_text = re.sub(
            r"\b(?:does not|do not|don't|not|never|cannot)\b.{0,35}\b(?:indicate|suggest|mean|show|prove|disconfirm|refute|evidence against)\b",
            " ", claims_text,
        )
        negative_payment_patterns = (
            r"\b(?:no|absence of|lack of) (?:observed )?payments?\b.{0,140}\b(?:indicate|suggest|mean|show|prove|disconfirm|refute|evidence against|stronger evidence against)\b",
            r"\b(?:if|when) (?:people|customers?|buyers?) do not pay\b.{0,100}\b(?:indicate|suggest|mean|show|prove|disconfirm|evidence)\b",
        )
        if any(re.search(pattern, claims_text) for pattern in negative_payment_patterns):
            errors.append("defined_offer_unobserved_payment_cannot_be_negative_evidence")
    if not experiment.get("executable", False):
        if not missing_terms:
            errors.append("non_executable_experiment_must_name_missing_terms")
        if str(scenario_id) == "02" and not {"offer", "price"}.issubset(missing_terms):
            errors.append("compact_non_executable_experiment_must_name_offer_and_price")
        if str(scenario_id) == "03" and not has_missing_scope:
            errors.append("defined_offer_non_executable_experiment_must_name_scope_or_deliverables")
    elif missing_terms:
        errors.append("executable_experiment_cannot_have_missing_terms")
    if not str(experiment.get("tests", "")).strip() or not str(experiment.get("observable_behavior", "")).strip():
        errors.append("experiment_test_and_observable_behavior_required")
    for field, limit in (("tests", 500), ("observable_behavior", 300),
                         ("evidence_for", 200), ("evidence_against", 200),
                         ("decision_it_could_change", 250)):
        if isinstance(experiment.get(field), str) and len(experiment[field]) > limit:
            errors.append(f"experiment_{field}_exceeds_{limit}_characters")
    if not str(priority.get("reason", "")).strip():
        errors.append("priority_reason_required")
    elif len(str(priority.get("reason", ""))) > 600:
        errors.append("priority_reason_exceeds_600_characters")
    if isinstance(uncertainties, list) and any(
        isinstance(item, dict) and any(
            isinstance(item.get(field), str) and len(item[field]) > 200
            for field in ("decision_impact", "current_evidence")
        ) for item in uncertainties
    ):
        errors.append("uncertainty_text_exceeds_200_characters")
    for field in ("legitimate_conclusions", "illegitimate_conclusions"):
        values = data.get(field)
        if isinstance(values, list) and (len(values) > 8 or any(
            isinstance(value, str) and len(value) > 200 for value in values
        )):
            errors.append(f"{field}_limit_exceeded")
    return sorted(set(errors))

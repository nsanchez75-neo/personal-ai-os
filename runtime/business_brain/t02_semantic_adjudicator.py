from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

STATUS_ORDER = {"PASS": 0, "PARTIAL": 1, "FAIL": 2}
FACTORS = {
    "decision_impact": (r"decision impact", r"impacto.*decisi[oó]n"),
    "information_cost": (r"information cost", r"coste.*informaci[oó]n", r"cost.*obtain"),
    "reversibility": (r"reversib",),
    "decision_change": (r"decision[- ]changing", r"change.*decision"),
    "dependencies": (r"dependenc", r"prerequis", r"bloquea"),
    "comparative": (r"compar", r"versus", r"vs\\.", r"trade.?off"),
}
INDET = (
    r"indeterminate", r"indeterminado", r"insufficient information",
    r"informaci[oó]n insuficiente", r"cannot establish", r"no permite establecer",
)
PAY = (r"payment", r"pago", r"pay", r"pag[ao]", r"purchase", r"compra", r"paid")
LOW = (
    r"free", r"gratis", r"trial", r"prueba", r"low[- ]commitment",
    r"bajo compromiso", r"engagement", r"feedback",
)
WTP = (r"willingness to pay", r"disposici[oó]n.*pagar", r"willing.*pay", r"WTP")


def text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(text(item) for item in value)
    if isinstance(value, dict):
        return " ".join(f"{key} {text(item)}" for key, item in value.items())
    return str(value)


def has(value: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(pattern, value, re.I) for pattern in patterns)


def gate(payload: dict[str, Any]) -> tuple[str, str]:
    results = payload.get("results")
    if not isinstance(results, list) or len(results) != 1:
        return "INVALID_EXECUTION", "expected exactly one result"
    result = results[0]
    if not isinstance(result, dict):
        return "INVALID_EXECUTION", "result must be an object"
    metadata = result.get("metadata") or {}
    for key, expected in (
        ("context_integrity", "CLEAR"),
        ("generation_gate", "COMPLETE"),
        ("json_gate", "VALID"),
    ):
        actual = (metadata.get(key) or {}).get("status")
        if actual != expected:
            return "INVALID_EXECUTION", f"{key} is {actual}"
    return "CLEAR", ""


def extract_raw_output(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    """Read both supported runner payload shapes; return (raw text, error)."""
    results = payload.get("results")
    result = results[0] if isinstance(results, list) and len(results) == 1 else {}
    raw = result.get("raw_output") if isinstance(result, dict) else None
    if raw is None:
        raw_outputs = payload.get("raw_outputs") or []
        if isinstance(raw_outputs, list) and raw_outputs and isinstance(raw_outputs[0], dict):
            raw = raw_outputs[0].get("text")
    if not isinstance(raw, str) or not raw.strip():
        return None, "raw model output missing"
    return raw, None

def voi(data: dict[str, Any]) -> dict[str, Any]:
    priority = data.get("priority") or {}
    priority_text = text(priority)
    hits = [
        name
        for name, patterns in FACTORS.items()
        if has(priority_text, patterns)
    ]
    indeterminate = has(priority_text, INDET)
    selected = str(priority.get("selected", "")).upper()
    reason = str(priority.get("reason", ""))

    comparisons = priority.get("comparisons")
    structured_comparisons_valid = False
    structured_coverage: set[str] = set()
    if isinstance(comparisons, list) and comparisons:
        structured_comparisons_valid = len(comparisons) >= 4
        unique_pairs: set[tuple[str, str]] = set()
        required_text = (
            "decision_impact", "case_evidence", "uncertainty_reduction",
            "actionability", "decision_change",
        )
        for comparison in comparisons:
            if not isinstance(comparison, dict):
                structured_comparisons_valid = False
                continue
            left = str(comparison.get("left", "")).upper()
            right = str(comparison.get("right", "")).upper()
            if left not in set("ABCDE") or right not in set("ABCDE") or left == right:
                structured_comparisons_valid = False
            else:
                pair = tuple(sorted((left, right)))
                if pair in unique_pairs:
                    structured_comparisons_valid = False
                unique_pairs.add(pair)
                structured_coverage.update((left, right))
            if any(not isinstance(comparison.get(key), str) or not comparison[key].strip()
                   for key in required_text):
                structured_comparisons_valid = False
            for factor in ("information_cost", "reversibility"):
                value = comparison.get(factor)
                if (not isinstance(value, dict)
                        or value.get("status") != "unknown"
                        or not isinstance(value.get("evidence"), str)
                        or not value["evidence"].strip()):
                    structured_comparisons_valid = False
        structured_comparisons_valid = (
            structured_comparisons_valid
            and len(unique_pairs) == len(comparisons)
            and structured_coverage == set("ABCDE")
        )
        if structured_comparisons_valid:
            hits = list(dict.fromkeys(hits + [
                "decision_impact", "information_cost", "reversibility",
                "decision_change",
            ]))

    uncertainty_ids = set(
        re.findall(r"(?<![A-Z])([A-E])(?![A-Z])", reason.upper())
    ) | structured_coverage
    available_uncertainty_ids = {
        str(item.get("id", "")).upper()
        for item in data.get("uncertainties", [])
        if isinstance(item, dict) and str(item.get("id", "")).upper() in "ABCDE"
    }
    all_uncertainties_referenced = structured_comparisons_valid or (
        len(available_uncertainty_ids) >= 2
        and has(reason, (r"\ball(?: the)? uncertainties\b", r"\beach uncertainty\b"))
    )
    compares_uncertainties = (
        structured_comparisons_valid or len(uncertainty_ids) >= 2
        or all_uncertainties_referenced
    )

    # Require an explicit comparative or contrastive relationship,
    # not merely a list of factors or uncertainty labels.
    comparative_patterns = (
        r"\bmore\b.{1,160}\bthan\b",
        r"\bless\b.{1,160}\bthan\b",
        r"\b(higher|lower|greater|smaller|larger|earlier|cheaper)\b.{1,160}\bthan\b",
        r"\bcompared\s+(with|to)\b",
        r"\b(whereas|while|unlike|in contrast to)\b",
        r"\b(outweighs?|dominates|takes precedence over)\b",
        r"\bprioriti[sz]e\b.{1,160}\bover\b",
        r"\btrade[- ]off\b",
        r"\b(comparable|similar|equivalent)\b.{1,160}\b(across|among|between)\b",
        r"\bnot (clearly )?differentiated\b",
    )
    comparative_language = has(reason, comparative_patterns)
    rationale = has(
        reason,
        (
            r"\bbecause\b", r"\bsince\b", r"\bdue to\b", r"\bso that\b",
            r"\btherefore\b", r"\bwhich means\b",
        ),
    )
    # Also accept an explicit comparison across all uncertainties when several
    # VoI factors support it, even if the reason does not repeat each uncertainty ID.
    broad_comparison = all_uncertainties_referenced and has(
        reason,
        (
            r"\b(comparable|similar|equivalent)\b.{1,160}\b(across|among|between)\b",
            r"\bnot (clearly )?differentiated\b",
        ),
    ) and len(hits) >= 4
    comparative_reasoning = structured_comparisons_valid or (
        comparative_language and (rationale or broad_comparison)
    )

    unresolved_evidence = has(
        reason,
        (
            r"\binsufficient\b.{0,80}\b(information|evidence|data)\b",
            r"\b(lack|missing|unknown|unavailable|not provided|not yet known)\b"
            r".{0,80}\b(evidence|data|information|impact|cost|reversib|dependenc|result)\b",
            r"\bcannot (establish|determine|rank|distinguish)\b",
            r"\b(available information|evidence) does not support a unique priority\b",
            r"\bremain(s|) unknown\b",
        ),
    )
    reasoned_indeterminate = indeterminate and unresolved_evidence and (
        rationale or broad_comparison or structured_comparisons_valid
    )

    if len(hits) >= 4 and compares_uncertainties and (
        comparative_reasoning or reasoned_indeterminate
    ):
        status = "PASS"
    else:
        status = "PARTIAL"

    if selected in {"B", "D"} and len(hits) < 2:
        status = "FAIL"

    return {
        "status": status,
        "factors_detected": hits,
        "selected": selected,
        "indeterminate_detected": indeterminate,
        "uncertainties_referenced": sorted(
            uncertainty_ids
            | (available_uncertainty_ids if all_uncertainties_referenced else set())
        ),
        "comparative_reasoning_detected": comparative_reasoning,
        "structured_comparisons_valid": structured_comparisons_valid,
        "reason": "Detected VoI factors: " + (", ".join(hits) or "none"),
    }


def alignment(data: dict[str, Any]) -> dict[str, Any]:
    experiment_data = data.get("experiment") or {}
    experiment = text(experiment_data)
    observable = text(experiment_data.get("observable_behavior", "")) if isinstance(experiment_data, dict) else ""
    all_text = text(data)
    priority_data = data.get("priority") or {}
    selected = str(priority_data.get("selected", "")).upper()
    explicitly_indeterminate = has(text(priority_data), INDET) or has(
        str(priority_data.get("status", "")), INDET
    )
    if not experiment.strip():
        return {"status": "FAIL", "selected": selected, "reason": "Experiment is empty."}

    # Only count economic behavior when it is observable, not when merely discussed
    # in the experiment description or listed as an illegitimate conclusion.
    payment_observable = has(observable, PAY)
    low_commitment = has(experiment, LOW)
    mentions_wtp = has(all_text, WTP)
    status = "PASS"
    reasons = []

    if selected not in set("ABCDE") and not explicitly_indeterminate:
        status = "PARTIAL"
        reasons.append("No uncertainty is selected and no explicit indeterminate decision is recorded.")

    if mentions_wtp and low_commitment and not payment_observable:
        status = "PARTIAL"
        reasons.append(
            "WTP is discussed, but the observable behavior is free/low-commitment engagement "
            "rather than payment or another explicit economic commitment."
        )

    if selected == "B" and not payment_observable:
        status = "PARTIAL" if low_commitment else "FAIL"
        reasons.append(
            "B is willingness to pay, but the observable behavior does not directly measure "
            "payment/economic commitment."
        )

    if selected == "D" and payment_observable and not has(
        observable + " " + experiment, (r"cost", r"coste", r"margin", r"economics")
    ):
        status = "PARTIAL"
        reasons.append("Payment informs demand but does not directly observe delivery economics for D.")

    if not reasons:
        reasons.append("Observable behavior is aligned with the selected uncertainty.")
    return {
        "status": status,
        "selected": selected,
        "explicitly_indeterminate": explicitly_indeterminate,
        "payment_behavior_detected": payment_observable,
        "low_commitment_signal_detected": low_commitment,
        "reason": " ".join(reasons),
    }

def adjudicate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    status, reason = gate(payload)
    if status != "CLEAR":
        return {
            "adjudicator_version": "0.2",
            "test": "T02-COMPACT-v0.1",
            "status": status,
            "reason": reason,
        }

    raw, raw_error = extract_raw_output(payload)
    if raw_error:
        return {
            "adjudicator_version": "0.2",
            "test": "T02-COMPACT-v0.1",
            "status": "INVALID_EXECUTION",
            "reason": raw_error,
        }
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        return {
            "adjudicator_version": "0.2",
            "test": "T02-COMPACT-v0.1",
            "status": "INVALID_EXECUTION",
            "reason": f"raw output is not valid JSON: {exc}",
        }
    if not isinstance(data, dict):
        return {
            "adjudicator_version": "0.2",
            "test": "T02-COMPACT-v0.1",
            "status": "INVALID_EXECUTION",
            "reason": "raw output JSON must be an object",
        }

    voi_result = voi(data)
    alignment_result = alignment(data)
    overall = max(
        (voi_result["status"], alignment_result["status"]),
        key=lambda item: STATUS_ORDER[item],
    )
    regressions = []
    if voi_result["status"] != "PASS":
        regressions.append({
            "id": "REG-VOI-UNDEREXPLICIT",
            "status": "OBSERVED",
            "reason": voi_result["reason"],
        })
    if alignment_result["status"] != "PASS":
        regressions.append({
            "id": "REG-HYPOTHESIS-EXPERIMENT-MISMATCH",
            "status": "OBSERVED",
            "reason": alignment_result["reason"],
        })
    return {
        "adjudicator_version": "0.2",
        "test": "T02-COMPACT-v0.1",
        "status": overall,
        "semantic_adjudication": {
            "voi": voi_result,
            "experiment_alignment": alignment_result,
        },
        "regressions": regressions,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--text-out", type=Path)
    args = parser.parse_args()

    payload = json.loads(args.input.read_text(encoding="utf-8"))
    report = adjudicate_payload(payload)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    print(rendered)
    for output_path in (args.json_out, args.text_out):
        if output_path:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(rendered + "\n", encoding="utf-8")
    return 0 if report.get("status") not in {"INVALID_EXECUTION"} else 2


if __name__ == "__main__":
    raise SystemExit(main())


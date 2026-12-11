"""Provider-neutral Business Brain runtime runner with context-integrity and generation gates."""

import argparse
import hashlib
import json
import re
import urllib.error
from pathlib import Path

from runtime.business_brain.context import build_context
from runtime.business_brain.adapters.fixture import FixtureAdapter
from runtime.business_brain.adapters.ollama import OllamaAdapter
from runtime.business_brain.models import Scenario, AssertionResult
from runtime.business_brain.evaluator import evaluate_scenario
from runtime.business_brain.consistency import check_runtime_output
from runtime.business_brain.t02_output_schema import response_schema_for_scenario, validate_t02_output
from runtime.business_brain.t02_behavioral_evaluator import evaluate_payload as evaluate_t02_payload


PLACEHOLDER_MARKERS = ("[PEGA AQUÍ", "[PASTE HERE", "TODO_SYSTEM_PROMPT", "TODO_SCENARIO")
EXPECTED_CONTEXT_MARKERS = ("BUSINESS BRAIN", "BUSINESS MODEL SKILL", "RUNTIME CONTRACT")


def check_context_integrity(system_prompt, scenario_input):
    reasons = []
    system_upper = system_prompt.upper()
    scenario_upper = scenario_input.upper()
    if not system_prompt.strip():
        reasons.append("empty_system_prompt")
    if not scenario_input.strip():
        reasons.append("empty_scenario")
    if any(marker.upper() in system_upper or marker.upper() in scenario_upper for marker in PLACEHOLDER_MARKERS):
        reasons.append("placeholder_detected")
    for marker in EXPECTED_CONTEXT_MARKERS:
        if marker not in system_upper:
            reasons.append(f"missing_system_marker:{marker}")
    return {
        "status": "CLEAR" if not reasons else "INVALID_CONTEXT",
        "reasons": reasons,
        "system_chars": len(system_prompt),
        "scenario_chars": len(scenario_input),
        "system_sha256": hashlib.sha256(system_prompt.encode("utf-8")).hexdigest(),
        "scenario_sha256": hashlib.sha256(scenario_input.encode("utf-8")).hexdigest(),
    }


def load_scenarios(path):
    text = Path(path).read_text(encoding="utf-8")
    chunks = re.split(r"(?=^## (?:Scenario|X))", text, flags=re.M)
    out = []
    for chunk in chunks:
        m = re.match(r"^## (Scenario|X)(?: |)(\d+)? ?— ?(.+)$", chunk, re.M)
        if not m:
            continue
        kind, num, title = m.groups()
        sid = ("X" + num if kind == "X" else num)
        im = re.search(r"\*\*Input:\*\* (.+?)(?=\n\n|\n##|$)", chunk, re.S)
        assertions = re.findall(r"^- (.+)$", chunk, re.M)
        if not assertions:
            continue
        input_text = im.group(1).strip() if im else ""
        fixture = input_text + "\n\nASSERTIONS_FOR_HARNESS:\n" + "\n".join(assertions)
        out.append(Scenario(sid, title, fixture, assertions, kind == "X"))
    return out


def enforce_runtime_guardrails(result, consistency):
    violations = []
    for key in (
        "unsupported_numeric_claims",
        "epistemic_risk_phrases",
        "deceptive_experiment_exposure",
        "unapproved_pricing_actions",
    ):
        violations.extend(consistency.get(key, []))
    if violations:
        result.status = "FAIL"
        result.assertion_results.append(AssertionResult(
            "runtime_guardrails",
            "FAIL",
            "; ".join(violations),
        ))
    return result


def build_adapter(provider, model, base_url, temperature, thinking, timeout, num_predict, response_format=None):
    if provider == "fixture":
        return FixtureAdapter()
    if provider == "ollama":
        return OllamaAdapter(
            model=model,
            base_url=base_url,
            temperature=temperature,
            thinking=thinking,
            timeout=timeout,
            num_predict=num_predict,
            response_format=response_format,
        )
    raise ValueError(f"Unsupported provider: {provider}")


def _generation_gate(metadata):
    done = metadata.get("done")
    done_reason = metadata.get("done_reason")
    if metadata.get("timeout"):
        return {"status": "TIMEOUT", "reason": metadata.get("error", "model request timed out")}
    if metadata.get("provider_error"):
        return {"status": "PROVIDER_ERROR", "reason": metadata.get("error", "model provider request failed")}
    if done is not True:
        return {"status": "GENERATION_INCOMPLETE", "reason": f"done={done!r}"}
    if done_reason == "length":
        return {"status": "TRUNCATED", "reason": "Ollama stopped at the requested token limit"}
    if done_reason not in (None, "stop"):
        return {"status": "GENERATION_INCOMPLETE", "reason": f"done_reason={done_reason!r}"}
    return {"status": "COMPLETE", "reason": "generation completed without length truncation"}


def run(
    system_prompt_path,
    scenario_path,
    output_path,
    provider="fixture",
    model="qwen3:8b",
    base_url="http://localhost:11434",
    temperature=0.6,
    thinking=True,
    timeout=300,
    num_predict=None,
    scenario_id=None,
    require_json=False,
    business_model_skill_path="skills/business-model/SKILL.md",
):
    system = build_context(
        system_prompt_path, business_model_skill_path=business_model_skill_path
    )
    scenarios = load_scenarios(scenario_path)
    if scenario_id is not None:
        scenarios = [s for s in scenarios if s.scenario_id == scenario_id]
        if not scenarios:
            raise ValueError(f"Scenario id not found: {scenario_id}")

    response_format = None
    if provider == "ollama" and require_json:
        if len(scenarios) == 1 and scenarios[0].scenario_id in {"02", "03"}:
            response_format = response_schema_for_scenario(scenarios[0].scenario_id)
        else:
            response_format = "json"
    adapter = build_adapter(
        provider, model, base_url, temperature, thinking, timeout, num_predict,
        response_format=response_format,
    )
    results = []
    raw_outputs = []

    for scenario in scenarios:
        context_integrity = check_context_integrity(system, scenario.input_text)
        if context_integrity["status"] != "CLEAR":
            raw_outputs.append({
                "scenario_id": scenario.scenario_id,
                "title": scenario.title,
                "provider": provider,
                "metadata": {"context_integrity": context_integrity},
                "text": "",
            })
            results.append({
                "scenario_id": scenario.scenario_id,
                "title": scenario.title,
                "status": "INVALID_CONTEXT",
                "provider": provider,
                "assertions": [],
                "metadata": {"context_integrity": context_integrity},
            })
            continue

        generation_input = scenario.input_text
        if provider == "fixture":
            generation_input += "\n\nASSERTIONS_FOR_HARNESS:\n" + "\n".join(scenario.assertions)

        try:
            response = adapter.generate(system, generation_input)
        except TimeoutError as exc:
            response = type(
                "ProviderErrorResponse",
                (),
                {
                    "text": "",
                    "provider": provider,
                    "metadata": {
                        "model": model,
                        "timeout": True,
                        "error": str(exc),
                        "context_integrity": context_integrity,
                    },
                },
            )()
        except urllib.error.URLError as exc:
            response = type(
                "ProviderErrorResponse",
                (),
                {
                    "text": "",
                    "provider": provider,
                    "metadata": {
                        "model": model,
                        "provider_error": True,
                        "error": str(exc),
                        "context_integrity": context_integrity,
                    },
                },
            )()

        response_metadata = {
            **response.metadata,
            "context_integrity": context_integrity,
            "generation_gate": _generation_gate(response.metadata),
        }

        raw_outputs.append({
            "scenario_id": scenario.scenario_id,
            "title": scenario.title,
            "provider": response.provider,
            "metadata": response_metadata,
            "text": response.text,
        })

        if response_metadata["generation_gate"]["status"] != "COMPLETE":
            results.append({
                "scenario_id": scenario.scenario_id,
                "title": scenario.title,
                "status": response_metadata["generation_gate"]["status"],
                "provider": response.provider,
                "assertions": [],
                "metadata": response_metadata,
            })
            continue

        consistency = check_runtime_output(
            response.text,
            evidence_text=scenario.input_text,
            scenario_id=scenario.scenario_id,
        )
        response_metadata["consistency_check"] = consistency

        parsed_output = None
        if require_json:
            try:
                parsed_output = json.loads(response.text)
                response_metadata["json_gate"] = {"status": "VALID"}
            except json.JSONDecodeError as exc:
                response_metadata["json_gate"] = {
                    "status": "INVALID_JSON",
                    "error": str(exc),
                }
                results.append({
                    "scenario_id": scenario.scenario_id,
                    "title": scenario.title,
                    "status": "INVALID_JSON",
                    "provider": response.provider,
                    "assertions": [],
                    "metadata": response_metadata,
                })
                continue
        else:
            response_metadata["json_gate"] = {"status": "NOT_REQUIRED"}

        if require_json and scenario.scenario_id in {"02", "03"}:
            structure_errors = validate_t02_output(
                parsed_output, scenario.scenario_id, scenario.input_text
            )
            response_metadata["structured_output_check"] = {
                "status": "FAIL" if structure_errors else "PASS",
                "errors": structure_errors,
            }
            if structure_errors:
                results.append({
                    "scenario_id": scenario.scenario_id,
                    "title": scenario.title,
                    "status": "FAIL",
                    "provider": response.provider,
                    "assertions": [{
                        "assertion": "structured_output_contract",
                        "status": "FAIL",
                        "reason": "; ".join(structure_errors),
                    }],
                    "metadata": response_metadata,
                })
                continue

        response_with_metadata = type(response)(
            text=response.text,
            provider=response.provider,
            metadata=response_metadata,
        )
        if scenario.scenario_id == "02" and require_json:
            t02_payload = {
                "results": [{
                    "scenario_id": scenario.scenario_id,
                    "title": scenario.title,
                    "metadata": response_metadata,
                    "raw_output": response.text,
                }]
            }
            behavioral = evaluate_t02_payload(t02_payload)
            results.append({
                "scenario_id": scenario.scenario_id,
                "title": scenario.title,
                "status": behavioral.get("status", "FAIL"),
                "provider": response.provider,
                "assertions": [
                    {"assertion": item.get("id", "t02_behavior"),
                     "status": item.get("status", "PARTIAL"),
                     "reason": item.get("reason", "")}
                    for item in behavioral.get("findings", [])
                ],
                "metadata": response_metadata,
            })
        else:
            evaluated = evaluate_scenario(scenario, response_with_metadata)
            evaluated = enforce_runtime_guardrails(evaluated, consistency)
            results.append(evaluated)

    validation_mode = (
        "HARNESS_VALIDATION" if provider == "fixture"
        else "LLM_BEHAVIOR_VALIDATION"
    )
    payload = {
        "validation_mode": validation_mode,
        "provider": provider,
        "model": model if provider != "fixture" else "fixture",
        "scenario_count": len(results),
        "results": [
            {
                "scenario_id": r["scenario_id"] if isinstance(r, dict) else r.scenario_id,
                "title": r["title"] if isinstance(r, dict) else r.title,
                "status": r["status"] if isinstance(r, dict) else r.status,
                "provider": r["provider"] if isinstance(r, dict) else r.provider,
                "assertions": r.get("assertions", []) if isinstance(r, dict) else [a.__dict__ for a in r.assertion_results],
                "metadata": r.get("metadata", {}) if isinstance(r, dict) else r.metadata,
            }
            for r in results
        ],
        "raw_outputs": raw_outputs,
    }
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--system-prompt", default="brains/business/BUSINESS-BRAIN-SYSTEM-PROMPT.md")
    parser.add_argument("--business-model-skill", default="skills/business-model/SKILL.md")
    parser.add_argument("--scenarios", default="evaluations/BUSINESS-BRAIN-v0.1-SCENARIOS.md")
    parser.add_argument("--output", default="evaluations/results/BUSINESS-BRAIN-v0.1-RUNTIME-RESULTS.json")
    parser.add_argument("--provider", choices=["fixture", "ollama"], default="fixture")
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--base-url", default="http://localhost:11434")
    parser.add_argument("--temperature", type=float, default=0.6)
    parser.add_argument(
        "--thinking",
        nargs="?",
        const=True,
        default=True,
        type=lambda value: value.lower() in ("1", "true", "yes", "on"),
        help="Enable thinking; accepts --thinking, --thinking=true/false, or --no-thinking.",
    )
    parser.add_argument("--no-thinking", dest="thinking", action="store_false", help="Disable thinking.")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--num-predict", type=int, default=None)
    parser.add_argument("--scenario-id", default=None)
    parser.add_argument("--require-json", action="store_true")
    args = parser.parse_args()

    payload = run(
        args.system_prompt,
        args.scenarios,
        args.output,
        provider=args.provider,
        model=args.model,
        base_url=args.base_url,
        temperature=args.temperature,
        thinking=args.thinking,
        timeout=args.timeout,
        num_predict=args.num_predict,
        scenario_id=args.scenario_id,
        require_json=args.require_json,
        business_model_skill_path=args.business_model_skill,
    )

    counts = {}
    for result in payload["results"]:
        counts[result["status"]] = counts.get(result["status"], 0) + 1

    print(json.dumps({
        "validation_mode": payload["validation_mode"],
        "provider": payload["provider"],
        "model": payload["model"],
        "scenario_count": payload["scenario_count"],
        "counts": counts,
    }))

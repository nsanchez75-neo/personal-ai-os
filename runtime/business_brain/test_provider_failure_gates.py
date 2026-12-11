import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from runtime.business_brain.runner import run


class BrokenAdapter:
    def generate(self, system_prompt, scenario_input):
        raise urllib.error.HTTPError(
            "http://localhost:11434/api/chat", 500, "missing llama-server", {}, None
        )


class ProviderFailureGateTests(unittest.TestCase):
    def test_http_or_connection_error_is_reported_as_provider_error(self):
        from runtime.business_brain.runner import _generation_gate
        result = _generation_gate({"provider_error": True, "error": "HTTP 500"})
        self.assertEqual(result, {"status": "PROVIDER_ERROR", "reason": "HTTP 500"})

    def test_timeout_remains_distinct_from_provider_error(self):
        from runtime.business_brain.runner import _generation_gate
        result = _generation_gate({"timeout": True, "error": "timed out", "provider_error": True})
        self.assertEqual(result, {"status": "TIMEOUT", "reason": "timed out"})

    def test_runner_saves_report_when_provider_returns_http_500(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            system = root / "system.md"
            skill = root / "skill.md"
            scenario = root / "scenario.md"
            output = root / "result.json"
            system.write_text("BUSINESS BRAIN system", encoding="utf-8")
            skill.write_text("BUSINESS MODEL SKILL rules", encoding="utf-8")
            scenario.write_text(
                "## Scenario 02 — provider error\n\n"
                "**Input:** Minimal test input.\n\n"
                "**Required assertions:**\n- report provider error\n",
                encoding="utf-8",
            )
            with patch("runtime.business_brain.runner.build_adapter", return_value=BrokenAdapter()):
                result = run(
                    str(system), str(scenario), str(output), provider="ollama",
                    scenario_id="02", require_json=True,
                    business_model_skill_path=str(skill),
                )
            self.assertEqual(result["results"][0]["status"], "PROVIDER_ERROR")
            self.assertTrue(output.exists())
            saved = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(saved["results"][0]["metadata"]["generation_gate"]["status"], "PROVIDER_ERROR")


if __name__ == "__main__":
    unittest.main()

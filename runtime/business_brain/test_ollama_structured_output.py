import json
import unittest
from unittest.mock import patch

from runtime.business_brain.adapters.ollama import OllamaAdapter
from runtime.business_brain.t02_output_schema import response_schema_for_scenario


class OllamaStructuredOutputTests(unittest.TestCase):
    def test_adapter_sends_json_schema_format(self):
        captured = {}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps({"message": {"content": "{}"}, "done": True}).encode()
        def fake_urlopen(request, timeout):
            captured["payload"] = json.loads(request.data.decode())
            captured["timeout"] = timeout
            return Response()
        schema = response_schema_for_scenario("02")
        adapter = OllamaAdapter(response_format=schema, timeout=17)
        with patch("runtime.business_brain.adapters.ollama.urllib.request.urlopen", side_effect=fake_urlopen):
            response = adapter.generate("system", "case")
        self.assertEqual(captured["payload"]["format"], schema)
        self.assertEqual(captured["timeout"], 17)
        self.assertTrue(response.metadata["structured_output"])
        self.assertEqual(response.text, "{}")


if __name__ == "__main__":
    unittest.main()

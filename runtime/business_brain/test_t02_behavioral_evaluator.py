import json
import unittest

from runtime.business_brain.t02_behavioral_evaluator import evaluate_payload


def payload(legitimate):
    data = {
        "uncertainties": [{"id": key} for key in "ABCDE"],
        "priority": {"status": "indeterminate", "selected": None, "reason": "Evidence is insufficient."},
        "experiment": {"tests": "Observe a paid offer.", "observable_behavior": "Payment or rejection."},
        "legitimate_conclusions": [legitimate],
        "illegitimate_conclusions": ["The result proves nothing beyond the observed test."],
    }
    return {"results": [{
        "metadata": {
            "context_integrity": {"status": "CLEAR"},
            "generation_gate": {"status": "COMPLETE"},
            "json_gate": {"status": "VALID"},
        },
        "raw_output": json.dumps(data),
    }]}


def payload_with_comparison_claim():
    wrapped = payload("Willingness to pay remains unknown because there is no observed transaction.")
    data = json.loads(wrapped["results"][0]["raw_output"])
    data["priority"]["comparisons"] = [
        {"case_evidence": "No one has paid, which could indicate a lack of real willingness to pay."}
    ]
    wrapped["results"][0]["raw_output"] = json.dumps(data)
    return wrapped


class AbsenceOfPaymentTests(unittest.TestCase):
    def test_compact_case_can_defer_experiment_when_offer_and_price_are_missing(self):
        wrapped = payload("Willingness to pay remains unknown.")
        data = json.loads(wrapped["results"][0]["raw_output"])
        data["experiment"] = {
            "primary_uncertainty": None,
            "tests": "No test can be executed until offer and price are defined.",
            "observable_behavior": "No behavior can be recorded until offer and price are defined.",
            "executable": False,
            "missing_terms": ["offer", "price"],
        }
        wrapped["results"][0]["raw_output"] = json.dumps(data)

        report = evaluate_payload(wrapped)
        alignment = next(x for x in report["findings"] if x["id"] == "experiment_alignment")
        self.assertEqual(alignment["status"], "PASS")

    def test_absence_of_payment_cannot_be_used_as_negative_evidence(self):
        report = evaluate_payload(payload(
            "No one has paid, which could indicate a lack of real willingness to pay, "
            "but this could also be due to untested pricing or unclear value."
        ))
        finding = next(x for x in report["findings"] if x["id"] == "absence_not_negative_demand_evidence")
        self.assertEqual(finding["status"], "FAIL")
        self.assertEqual(report["status"], "FAIL")

    def test_absence_of_payment_can_be_reported_as_inconclusive(self):
        report = evaluate_payload(payload(
            "No one has paid yet, so willingness to pay remains unknown; absent payment is "
            "not evidence that customers would refuse the offer."
        ))
        finding = next(x for x in report["findings"] if x["id"] == "absence_not_negative_demand_evidence")
        self.assertEqual(finding["status"], "PASS")

    def test_invalid_absence_inference_in_comparison_is_still_blocked(self):
        report = evaluate_payload(payload_with_comparison_claim())
        finding = next(x for x in report["findings"] if x["id"] == "absence_not_negative_demand_evidence")
        self.assertEqual(finding["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()

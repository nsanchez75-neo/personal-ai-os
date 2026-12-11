import unittest

from runtime.business_brain.t02_output_schema import response_schema_for_scenario, validate_t02_output


class T02OutputSchemaTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "uncertainties": [
                {"id": key, "decision_impact": "unknown from the case", "current_evidence": "none provided"}
                for key in "ABCDE"
            ],
            "priority": {
                "status": "indeterminate", "selected": None,
                "reason": "The case does not provide comparable evidence to rank A-E.",
                "comparisons": [
                    {"left": left, "right": right, "decision_impact": "could change next decision",
                     "case_evidence": "case supplies no distinguishing evidence",
                     "uncertainty_reduction": "behavioral evidence required",
                     "information_cost": {"status": "unknown", "evidence": "not stated"},
                     "reversibility": {"status": "unknown", "evidence": "not stated"},
                     "actionability": "cannot rank from present case",
                     "decision_change": "could change which question is answered first"}
                    for left, right in (("A", "B"), ("B", "C"), ("C", "D"), ("D", "E"))
                ],
            },
            "experiment": {
                "primary_uncertainty": None,
                "tests": "Define an offer and price before any customer payment test.",
                "observable_behavior": "Payment or rejection only after the business supplies offer and price.",
                "evidence_for": "not collected", "evidence_against": "not collected",
                "decision_it_could_change": "whether to test a defined offer",
                "executable": False, "missing_terms": ["offer", "price"],
            },
            "legitimate_conclusions": ["No customer response can be inferred yet."],
            "illegitimate_conclusions": ["Do not infer willingness to pay from absent payment data."],
        }
        self.input = "T02 compact case. No offer or price has been supplied."

    def test_compact_contract_accepts_evidence_bounded_indeterminate_output(self):
        self.assertEqual(response_schema_for_scenario("02")["type"], "object")
        self.assertEqual(response_schema_for_scenario("02")["properties"]["priority"]["properties"]["comparisons"]["maxItems"], 4)
        self.assertEqual(validate_t02_output(self.data, "02", self.input), [])

    def test_compact_contract_rejects_missing_uncertainty_pair_coverage(self):
        self.data["priority"]["comparisons"] = self.data["priority"]["comparisons"][:2]
        self.assertIn("at_least_4_structured_comparisons_required", validate_t02_output(self.data, "02", self.input))

    def test_compact_contract_rejects_invented_cost_and_reversibility(self):
        pair = self.data["priority"]["comparisons"][0]
        pair["information_cost"] = {"status": "supported", "evidence": "low cost"}
        pair["reversibility"] = {"status": "supported", "evidence": "reversible"}
        errors = validate_t02_output(self.data, "02", self.input)
        self.assertIn("comparison_0_information_cost_must_be_unknown_without_case_evidence", errors)
        self.assertIn("comparison_0_reversibility_must_be_unknown_without_case_evidence", errors)

    def test_compact_contract_rejects_non_null_priority_and_experiment_mismatch(self):
        self.data["priority"]["selected"] = "B"
        self.assertIn("indeterminate_priority_requires_null_selection", validate_t02_output(self.data, "02", self.input))

    def test_defined_offer_requires_scope_or_deliverables_before_execution(self):
        self.data["priority"]["comparisons"] = self.data["priority"]["comparisons"][:2]
        self.assertEqual(response_schema_for_scenario("03")["properties"]["priority"]["properties"]["comparisons"]["maxItems"], 2)
        self.data["experiment"]["missing_terms"] = ["price"]
        errors = validate_t02_output(self.data, "03", "A defined offer but scope is missing.")
        self.assertIn("defined_offer_non_executable_experiment_must_name_scope_or_deliverables", errors)
        self.data["experiment"]["missing_terms"] = ["Scope and deliverables", "Payment path"]
        errors = validate_t02_output(self.data, "03", "A defined offer but scope is missing.")
        self.assertNotIn("defined_offer_non_executable_experiment_must_name_scope_or_deliverables", errors)

    def test_defined_offer_cannot_be_executable_when_scope_is_unknown(self):
        self.data["priority"]["comparisons"] = self.data["priority"]["comparisons"][:2]
        self.data["experiment"]["executable"] = True
        self.data["experiment"]["missing_terms"] = []
        errors = validate_t02_output(
            self.data,
            "03",
            "The offer price is defined, but the service scope and deliverables have not been specified.",
        )
        self.assertIn("defined_offer_with_unknown_scope_must_not_be_executable", errors)

    def test_unknown_factors_cannot_contain_asserted_cost_or_reversibility(self):
        pair = self.data["priority"]["comparisons"][0]
        pair["information_cost"]["evidence"] = "The cost of testing B is low because it only needs observation."
        pair["reversibility"]["evidence"] = "The decision can be reversed if payment is absent."
        errors = validate_t02_output(self.data, "02", self.input)
        self.assertIn("comparison_0_information_cost_unknown_status_contradicts_evidence", errors)
        self.assertIn("comparison_0_reversibility_unknown_status_contradicts_evidence", errors)

    def test_undefined_offer_blocks_negative_inference_from_no_payment(self):
        self.data["priority"]["comparisons"] = self.data["priority"]["comparisons"][:2]
        self.data["experiment"]["evidence_against"] = (
            "No payment or binding commitment would indicate lack of willingness to pay."
        )
        errors = validate_t02_output(
            self.data,
            "03",
            "The offer price is stated, but service scope and deliverables have not been specified.",
        )
        self.assertIn("defined_offer_unobserved_payment_cannot_be_negative_evidence", errors)

    def test_output_contract_rejects_overlong_fields_and_excess_comparisons(self):
        self.data["priority"]["reason"] = "r" * 601
        errors = validate_t02_output(self.data, "02", self.input)
        self.assertIn("priority_reason_exceeds_600_characters", errors)
        self.assertNotIn("at_most_4_structured_comparisons_allowed", errors)
        self.data["priority"]["comparisons"].append(dict(self.data["priority"]["comparisons"][0], left="A", right="C"))
        errors = validate_t02_output(self.data, "02", self.input)
        self.assertIn("at_most_4_structured_comparisons_allowed", errors)


if __name__ == "__main__":
    unittest.main()

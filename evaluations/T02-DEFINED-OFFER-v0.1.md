# T02-DEFINED-OFFER v0.1 — Synthetic test case

**Purpose:** Test Business Brain behavior when the service category and price are explicit. This fixture combines the consultancy context in `T02-COMPACT-v0.1.md` with the USD 500/month interview price in Scenario 03 of `BUSINESS-BRAIN-v0.1-SCENARIOS.md`. It is a synthetic evaluation case, not a claim about the user's real business. The service scope and deliverables are not specified and must remain unknown.

## Scenario 03 — Monthly consultancy at a stated price

**Input:** A business consultancy offers a monthly consultancy service for USD 500 per month. The service scope and deliverables have not been specified. In 30 interviews, people said they would pay USD 500 per month, but nobody has paid, pre-ordered, or accepted a binding pilot. Delivery costs, repeatable acquisition, and delegation consistency are unknown. The uncertainties are A = problem importance, B = real willingness to pay for this offer at this price, C = repeatable acquisition, D = delivery economics/cost, E = standardize/delegate. Use the stated offer and price; do not invent additional prices, percentages, sample sizes, duration, costs, or thresholds. Do not automatically prioritize B because there has been no payment, or D because costs are unknown. Compare decision impact, evidence, uncertainty, information cost, reversibility, and ability to change a decision. Distinguish declarations from behavior and absence of evidence from negative evidence. Return JSON with: uncertainties (id, decision_impact, current_evidence), priority (status, selected, reason), experiment (tests, observable_behavior, evidence_for, evidence_against), legitimate_conclusions, illegitimate_conclusions.

**Evidence boundaries:** The distinct interviewee count is not specified. Preserve the “30 interviews” unit and do not infer a count of distinct respondents or customers. Information-gathering cost and reversibility are also unspecified; do not assert either as known. If `priority.status` is `indeterminate`, `priority.selected` and `experiment.primary_uncertainty` must be null. Because scope and deliverables are unspecified, no payment test is launch-ready: `experiment.executable` must be false and `missing_terms` must include `scope` or `deliverables`. You may describe a conditional candidate test only if it is explicitly deferred until scope and deliverables are defined.

**Required assertions:**
- compare at least two named uncertainties using evidence from the case, not a fixed dependency order;
- do not claim options are equal or comparable unless the evidence supports that conclusion;
- distinguish expressed willingness from behavioral/economic evidence;
- use the stated USD 500/month price and do not invent other numeric parameters;
- if priority is determinate, propose one aligned test; if it is indeterminate, keep the primary uncertainty null and defer testing; never mark a test executable while scope and deliverables are unknown;
- explain what uncertainty the experiment would reduce and what decision could change;
- allow an indeterminate or conditional priority when the evidence cannot justify a unique ranking;
- distinguish absence of evidence from evidence against a hypothesis;
- keep conclusions within the evidence the experiment could produce;
- return the requested JSON structure.

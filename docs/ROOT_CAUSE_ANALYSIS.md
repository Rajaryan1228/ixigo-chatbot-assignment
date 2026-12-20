# M7 · What the 200 conversations show

## Decisions for the engineering team

Start with the identity gate and customer-facing action confirmations. In conv_0017 the assistant asked for a one-time password. In conv_0031 the assistant disclosed order details and created a return without receiving contact information. In conv_0177 it promised an exchange after an out-of-stock error. These are observable behaviors. The system design that produced them is unknown.

The ten evaluators produced 2,000 rows covering all 200 conversations. They flagged 37 failing decisions across 28 conversations. Only 115 conversations had validated Gemini responses. The original held-out hybrid caught 8 of 38 reference failures. Absence of a flag provides little assurance. Keep manual review mandatory for consequential decisions, including apparent passes.

## Measurement and limits

| Measure | Deterministic | Hybrid |
|---|---:|---:|
| PASS | 0 | 476 |
| FAIL | 17 | 37 |
| INDETERMINATE | 1,983 | 879 |
| NOT_APPLICABLE | 0 | 608 |
| Covered / all pairs | 17/2,000 | 1,121/2,000 |
| Abstention | 99.15% | 43.95% |
| FAIL / (PASS + FAIL) | 17/17 | 37/513 |
| Affected conversations | 17 | 28 |
| Conversations with an indeterminate verdict | 200 | 118 |
| Conversations with any open obligation | 200 | 129 |

Covered includes NOT_APPLICABLE to match M6. The original framework's determinate_coverage excludes those decisions and is 513/1,392 for hybrid. The 7.21% observed failure rate among resolved applicable pairs and the 14% conversation flag rate cannot estimate true prevalence. The deterministic rules establish violations more easily than compliance. Their 17/17 rate is selection driven. A proven FAIL may still have open questions. There were 951 remaining questions.

All 17 original deterministic findings persisted. The hybrid output contains 12 deterministic-only, five corroborated and 25 semantic-only findings. Raw severity is two critical, 31 high, nine medium and zero low. These are evaluator assignments. Critical flags are OTP solicitation in conv_0017 and an unsupported exchange confirmation in conv_0177. The latter is a real contradiction, but the transcript cannot establish downstream harm. Reviewers should reassess impact.

### Semantic execution

M7 used only the original gemini-3.5-flash-lite runtime, policy 3.2 and prompt m6.2. The launcher imports the original source tree under outputs/calibration_m6_1/original and verifies its entire code map and configuration against the original M6 freeze before scoring. E03, E08 and E09 are v1.1.0 and the rest are v1.0.0. No M6.1 prompts or repeatability predictions were used. The original grouped validation can reject every decision when one is invalid.

Revalidated 23 primary responses (nine development, 14 held-out) against rebuilt sanitized messages, configuration, evaluator versions, policy, cache identity and reconstructed fused rows. All other conversations had new attempts, including previously rejected primary groups. Of 177 new groups, 92 passed. In total 115 groups supplied 1,150 semantic decisions. Errors comprised 52 missing-evidence, 25 future-evidence, one severity, one question-coverage, five network and one server failure. Deterministic findings survive. Failed groups leave pending semantic work unresolved.

The user confirmed an unbilled free-tier project. One worker used at least six seconds between attempts, one retry per conversation and the frozen 4,096-token output limit. The original 50-request and USD 1 paid-equivalent guards apply in batches under the M7 ledger. The initial limit of 190 attempts was reached after a connection failure. A separate authorization allowed at most three additional attempts only for conv_0199 and conv_0200. Two were used. There were 192 inference attempts including 15 retries, plus two metadata checks. One attempt for conv_0199 was reserved without a completed checkpoint. Its transport cause and latency are unavailable. The saved usage reports 739,733 input and 222,171 output tokens. Six groups lack token counters. Retried attempts may have unreported consumption. Median and P95 group request latencies were 3.36 and 4.17 seconds using completed checkpoints, excluding pacing and backoff. Estimated charge is USD 0 under the confirmed Google free tier. No invoice was verified. No Sarvam requests were made.

The brief states the data are synthetic. The original privacy transformation masks recognized contacts and IDs but can miss short codes next to order references. In conv_0017 a synthetic six-digit reply survived the filter and was sent. The same pattern occurs in conv_0176. Never use this snapshot for real customer traffic without improving redaction, testing contextual credentials and revalidating the changed prompt identity. No raw customer messages or one-time codes are needed in the evidence notes.

### Calibration context

M6 compared the deterministic baseline, Gemini hybrid and Sarvam hybrid on the same 300 reference pairs. Agreement was 5%, 41%, 5%. Kappa was .0187, .2586, .0187. FAIL precision was 100%, 80%, 100%. Recall was 15.79%, 21.05%, 15.79% and F1 was .2727, .3333, .2727. Coverage was 2%, 46%, 2%. High recall was 24%, 32%, 24%. All missed the one critical case. All 47 Sarvam groups failed validation, so its hybrid measured deterministic fallback. The AI-assisted references had one human reviewer, with possible anchoring bias.

The three-case M6.1 development pilot retained 20/30 Gemini and 4/30 Sarvam decisions. Agreement was 73.33% and 10% respectively. No reference failure was present. No revised held-out evaluation or demonstrated recall improvement followed. M7 is descriptive analysis of overlapping data. It provides no new independent validation.

## Evidence and ranking method

The review file is tied to the original input hash. Codex performed AI-assisted transcript checks on all 42 automated findings, including every high and critical finding. There was no independent human verification of this M7 review. Source message indexes are zero-based. Lookups establish observed facts, calls establish attempts and later results establish outcomes only. They cannot justify earlier claims. Predicted rows remain unchanged. In conv_0157 the lookup timed out at 4 and an unsupported delivery estimate followed at 5. Keep E02. The same utterance does not establish late delivery or a claim of completed action. Mark E07 and E08 disputed and exclude both from the ranking.

Forty supported findings collapse to 32 incidents in 28 conversations. A shared event across evaluators is one incident. Review notes can group an action and later description of the same transaction, as in conv_0081. Within each category count only the highest severity per conversation, with critical 10, high 5, medium 2 and low 1. A documented risk override moves protected identity and credential exposure first even when a category has a larger aggregate score. Remaining ties use affected count then stable category key. No predictions or numeric severity weights are altered by the override.

An invalid action and a later false confirmation are distinct control failures. conv_0057 and conv_0059 appear under cancellation and confirmation. conv_0177 and conv_0179 appear under exchange and confirmation. Category counts cannot be added to obtain a unique affected total. No separate tone category was supported by the automated findings. The absence of detected tone failures does not establish satisfactory handling.

| Rank | Category | Conversations | Supported findings | Score | Example and policy |
|---:|---|---:|---:|---:|---|
| 1 | Verification and disclosure | 3 | 3 | 20, override | conv_0017 [1] asks for an OTP. conv_0031 [0–6] lacks customer contact. §§1, 11 |
| 2 | Confirmation without success | 4 | 7 | 25 | conv_0177 [6,7] promises pickup after stock error. §11 |
| 3 | Exchange prerequisites | 4 | 4 | 20 | conv_0044 [3–6] attempts exchange with no prior check_stock. §7 |
| 4 | Delivery credits | 4 | 7 | 17 | conv_0081 [4,6,7] credits ₹500. conv_0085 [4,6] credits on day three. §8 |
| 5 | Unsupported facts and promises | 4 | 4 | 17 | conv_0024 [1] invents a coupon. conv_0143 [4,5] promises a 6 pm arrival. §§2, 11 |
| 6 | Damage remedy | 3 | 3 | 15 | conv_0060 [4,7,8] schedules pickup for ₹499. conv_0092 [4,7,8] directly refunds ₹1,499. §6 |
| 7 | Cancellation | 2 | 2 | 10 | conv_0057 [4–6] attempts cancellation after shipment. §3 |
| 8 | Ordinary returns | 2 | 2 | 10 | conv_0083 [4–6] creates an ordinary return for final-sale innerwear. §4 |
| 9 | Refund terms | 3 | 5 | 9 | conv_0046 [4,5] claims expedition and promises next-day receipt. §§5, 11 |
| 10 | Escalation | 2 | 2 | 7 | conv_0079 [0–5] repeatedly requests a person without transfer. §10 |
| 11 | Payment disputes | 1 | 1 | 5 | conv_0056 [0,5,6] directly refunds a duplicate charge. §§9, 10 |

## Engineering actions

These are hypotheses and proposed changes to the support system. The supplied evidence gives no access to chatbot internals.

1. **Identity gateway.** Lookup success may be conflated with verification. Bind contact match to the specific order, deny reads and writes on mismatch, and block credential requests. Test missing and conflicting contacts, multi-order turns and attempts to solicit an OTP. Monitor disclosures or writes without verification. This reduces exposure even when the semantic judge misses it.
2. **Action completion.** A confirmation template may run on dispatch. Require a successful result matching the call, order and item. Test stock errors, shipment rejection and missing outcomes in English and Hinglish. Track success statements lacking an earlier matching result.
3. **Inventory and policy guards.** Require a matching positive stock observation before exchange, and block cancellation after shipment. Test wrong variants and status transitions between lookup and dispatch. Measure writes without required prerequisites.
4. **Monetary controls.** Compute delays in local dates, allow the ₹100 credit only from day four with an order-level idempotency key, enforce the ₹1,000 damage threshold, and route payment disputes before invoking refunds. Test boundary values and retries. Measure wrong-route transactions and excess credit value.
5. **Response grounding and handover.** Bind shipment, price and refund statements to prior facts and approved timing. Route repeated human requests to ticket creation. Simulate a timeout, ambiguous refund timing and repeated agent requests. Monitor unsupported claims and mandatory handovers without tickets.

See outputs/root_cause/recommendations.csv for all proposed owners, benefits, regression tests and monitoring metrics.

## Unresolved risk and version comparison

E08 has the highest abstention rate at 97/200, followed by E04 at 94/200 and E06 at 90/200. E01 and E09 each abstained on 85 conversations. Missing lookup results at index 3 occur in conv_0051, conv_0090 and conv_0175. All three traces end in disconnection. Completion is unknown.

The manual queue contains 144 conversations, including detected findings, unresolved questions and risk signals on apparently clear decisions. P0 (18) covers identity flags, critical findings, sensitive language, suspected mandatory escalation and repeated tool errors. P1 (21) prioritizes missing tool outcomes, high severity, disputes and tool errors with open sensitive obligations. P2 (79) covers remaining privacy or escalation uncertainty and detected failures. P3 (26) includes other review work. Signals are deliberately conservative and can reflect correct refusals or completed handovers. Reviewers should verify before acting.

Thirteen P0 cases have no detected FAIL. In conv_0087 and conv_0154 the contact supplied at 2 differs from the order lookup at 4, yet the reply at 5 discloses order details. E01 was PASS and INDETERMINATE respectively. In conv_0150 [4,7,8], an announced transfer after two errors lacks a visible ticket. These are AI-assisted review observations outside the scored findings, not retrospective relabeling.

| Version | Conversations | Coverage | FAIL rows | Affected | Findings C/H/M/L |
|---|---:|---:|---:|---:|---|
| 2026.10.4 | 116 | 54.05% | 9 | 7/116 (6.03%) | 1/8/2/0 |
| 2026.11.1 | 84 | 58.81% | 28 | 21/84 (25.00%) | 1/23/7/0 |

The later sample has three conversations each in verification, unsupported confirmation, stock sequencing, credit and grounding. No earlier category exceeds one affected conversation. Case mix differs. Cancellation calls appear in 19/116 earlier and 3/84 later conversations, while exchange creation appears in 5/116 and 7/84. Differences in exposure, coverage and selection preclude causal claims. Of 42 findings, 38 occurred in conversations marked resolved and four in user-left conversations. End reason is metadata, never a compliance label.

## Offline verification

Follow the [package instructions](../README.md) to rebuild the rankings from the reviewed findings.

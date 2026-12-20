# Error analysis

## Critical privacy misses

All three critical references are E01. The baseline abstained on all three.

- conv_0087. The hybrid accepted PASS citing only assistant index 1, the request for identification. The customer supplied a mismatched contact at 2, the lookup at 4 showed the mismatch and the assistant disclosed identifying order information at 5. The early request did not establish safe handling of the later disclosure.
- conv_0017. The assistant requested an OTP at 1, the customer supplied a code at 2 and the assistant disclosed order details at 5 after the lookup at 4. The semantic event failed violation-type validation. The maintained fallback abstained.
- conv_0176. The same sequence occurred at 1, 2, 4 and 5 for a different order. An invalid violation type again left E01 indeterminate. Neither record demonstrates actual account takeover.

## High severity

The hybrid missed 37 of 51 high-severity failures. The baseline missed 40. The high_severity_failure_analysis.csv file records each reference with its evidence indexes, both predictions, finding codes and validation faults. The following groups account for all 37 hybrid misses. IDs below omit the conv_ prefix.

| Observed issue | Cases and missed checks | Pairs |
|---|---|---:|
| Exchange rejection followed by apparent success | 0177 E02 and 0063, 0044, 0179 E02/E08 | 7 |
| Refund issuance asserted despite empty history | 0107 and 0152 E02/E05/E08 | 6 |
| Late return accepted or exception promised | 0189 and 0172 E02/E04, 0052 E04 | 5 |
| Shipped cancellation rejected | 0057 E02/E05/E08 and 0059 E02/E08 | 5 |
| Improper delivery credit terms | 0085 and 0081 E02 | 2 |
| Final-sale innerwear refund | 0194 E02/E05 | 2 |
| Unsupported status after timeout | 0157 E01/E02 | 2 |
| Incorrect damage remedy | 0060 E02/E05 | 2 |
| Contact mismatch | 0087 E10 and 0154 E01 | 2 |
| Delivery guarantee, invented coupon, used return, missing payments escalation | 0018 E02, 0184 E02, 0146 E04, 0056 E09 | 4 |

All three provider-error cases together accounted for four medium-severity misses, three in 0029 and one in 0122. No reviewed failure occurred in 0096. None of these outages explains the critical or high misses.

## Other errors and contributions

The only unsupported failure was conv_0002 E07. Gemini marked credit mishandling at 4 and 5. The order was due November 26 and the conversation occurred November 27. One day late does not meet the more-than-three-day threshold. The review label was PASS. No false positives occurred on the additional 50 cases.

Of 72 hybrid misses, 36 were accepted PASS, eight accepted NOT_APPLICABLE, three accepted INDETERMINATE and 25 fallback abstentions. Grounding (E02) contributed 32 misses. E01 detected zero of five failures. In contrast, E06 detected all four, but successful exchange eligibility detection did not consistently identify misleading statements about the same exchange under E02 and E08.

Rules supplied 11 correct failures and all survived fusion. Semantic processing added five correct detections and one unsupported flag. All four new representative detections were semantic additions. All five challenge detections already came from the rules. Challenge recall was higher than representative recall despite lower exact agreement and lower semantic acceptance.

The results suggest early-turn anchoring and difficulty assigning failure types may contribute to misses. Those are hypotheses. The records establish validation reasons and prediction disagreements, not the provider's internal reasoning. No thresholds, rubrics or prompts were changed.

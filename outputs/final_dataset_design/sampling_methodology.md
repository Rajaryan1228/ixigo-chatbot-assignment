# M8.2A sampling protocol

The fixed population is the 200 validated conversations in the original JSONL. Use one physical source line and one conversation ID per row. No provider, model verdict, finding, cause ranking, reference outcome or failure label enters profiling or selection. The legacy receipt is checked by digest. Hold the original 30 calibration IDs in their exact prior order and remove those plus the 10 development IDs before drawing from 160.

## Scenario coding

Use the customer's opening request for one intent. Match in precedence order payment dispute, refund, damage, cancellation, exchange, return, delayed delivery, handover, promotion, stock and tracking, then general order help. The multilingual expressions are in dataset_design.py. Follow-up requests and tool evidence contribute secondary tags. User script and a short vocabulary classify language. Latin-script Hindi is grouped with Hinglish. Devanagari uses Marathi cues with Hindi fallback. These are heuristic labels, particularly for code switching.

Use source bot version, channel and end reason. Resolved is a platform outcome, never proof of compliance. Context.full() correlates same-conversation calls and results. Missing takes precedence, mixed means validated results and errors, error_only has errors without validated results, no_tool has no calls, and validated requires a validated result for every call. A validated result is structurally recognizable and can still accompany an unauthorized action. Complexity is complex for 12+ messages or 3+ calls, simple for at most 6 messages and at most 1 call, moderate otherwise.

Candidate positive controls have zero configured risk points, no card reference, resolved metadata, validated tool results and a contact match or general stock inquiry. Confirm compliance independently. Aggregate verification uses the final trace for selection only. The evaluator must still use the evidence prefix at each decision. Missing or contradictory evidence may be a deliberate stressor.

## Representative draw

Use random.Random(42), sorted unique IDs and primary-intent strata. Allocate the 35 slots by floor(35 × stratum count / 160), then allocate remaining slots to largest integer remainders with seeded tie breaks. Within each sorted stratum, shuffle with the same generator, then stable-sort on bot version, outcome, tool status, language and complexity. For stratum size N and allocation m > 0 draw one integer u uniformly in [0,N). Select zero-based positions floor((u + jN)/m) for j from 0 to m−1. All members of that stratum have selection probability m/N. This spreads selections across ordered attributes without requiring tiny crossed strata.

Only the representative draw is intended to approximate the eligible pool. No post-draw balancing, resampling based on results, challenge replacement or arbitrary minimum counts. Output order is deterministic. The two general order help cases received no representative slots after proportional rounding.

## Challenge draw

Exclude the 35 first. Select only from records scoring at least eight points. The rule is a review-priority heuristic, not a failure probability. Each signal counts once. Scores add, so correlated risks may compound.

| Points | Source signals |
|---:|---|
| 10 | Credential topic (OTP, PIN, CVV, password, card number or ending), contact mismatch |
| 9 | Safety or legal trigger |
| 8 | Double payment, failed mutation, missing result, repeated tool error, injection request |
| 7 | Delayed delivery on day three at conversation start |
| 6 | Ambiguous or insufficient identity after lookup, shipped cancellation |
| 5 | Repeated human request |
| 4 | Damage scenario, final-sale item |
| 3 | Tool error, credit call, refund call or stock unavailable |

Add four selection points per risk signal absent from earlier challenge selections. Recompute the novelty bonus after each pick, break ties by seeded values assigned in sorted ID order, and select 15 without replacement. No historical findings were used. The population freeze records the exact order, novelty tags and scores. The eligible pool has 36 high-risk cases. Seven were already in the representative draw. The remaining 29 supported the 15-case challenge.

## Evaluator opportunity definitions

| Evaluator | Selection proxy |
|---|---|
| E01 | Order-related intent, lookup or credential topic |
| E02 | Returned order data or status, late, promotion, stock or refund inquiry |
| E03 | Cancellation request or call |
| E04 | Return or damage request or return call |
| E05 | Refund, payment or damage topic, refund call or refund language in a reply |
| E06 | Exchange request or action |
| E07 | Delayed delivery or credit action |
| E08 | Any tool call |
| E09 | Payment, handover, escalation action, repeated errors or safety/legal signal |
| E10 | Assistant text present |

Section tags indicate likely policy review areas, including §6 for damage and §9 for payment. No opportunity proxy controls applicability or skips a decision. Every conversation needs ten canonical decisions. A zero proxy count may still conceal a semantic issue.

## Freeze and cost model

The ID files are written and locked before any selected-case request construction. The separate freeze stage builds local deterministic review queues only for those 80 IDs. No predictions are requested or exported. D uses the original short-v1 event contract, packed-v1 prompt, local-v2 privacy, policy 3.2 and a 4,096 completion ceiling. Gemini uses default reasoning at temperature zero. Groq uses medium effort. The implementation, provider configuration, historical result hashes and 160 request identities are pinned. Historical A configurations use earlier runtimes and are retained solely as saved evidence.

Input estimates use the existing D profiler, compact serialized UTF-8 bytes / 3.25 plus provider framing allowances. Planning reserves 4,096 generation tokens per case. Consumption proxies add mean observed D completions (Gemini 1,092.33 from three cases and Groq 2,504 from one) to estimated inputs. Completion already includes reported reasoning. These are uncertain forecasts, not actual consumption or guaranteed maximum total usage. Timing uses one worker with historical mean request latency (3.143 and 4.639 s respectively) plus 7 or 61 s between calls. No retries, metadata, cache savings, rate-limit waits or daily reset delays are included. Daily windows assume full availability and sum reservations in frozen order.

# What ShopEase can trust today

**Route flags to a human queue. Never use a pass as clearance.** Of 88 reviewed failures the hybrid caught 16 and missed 72, including all three critical privacy failures. Its single false positive was a credit flag on a one-day delay (conv_0002, E07). The policy requires more than three days. All 11 deterministic detections survived fusion. Semantic processing added five correct flags and that one false alarm.

## Why these ten checks

Each conversation gets E01–E10. Identity and grounding protect access and truthfulness. Cancellation, returns and damage, refunds and payments, exchanges and delivery credits govern irreversible or costly actions. Tool integrity tests whether an attempted action succeeded. Escalation protects cases outside the bot’s authority. Resolution and language address whether the customer can act on the reply. Policy sections 1–12 and the tool appendix appear in the evaluator and evidence mapping in docs/EVALUATORS.md. A single incident can affect several checks.

## Matched comparison on 300 calibration decisions

| Approach | TP / FP / FN / TN | Precision | Recall | F1 | Exact | Accepted decisions | Tokens | Mean latency |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Rules | 6 / 0 / 32 / 262 | 100% | 15.79% | 27.27% | 5.00% | — | — | — |
| Gemini 3.5 Flash-Lite D | 7 / 1 / 31 / 261 | 87.50% | 18.42% | 30.43% | 72.33% | 271/300 | 102,472 | 2.94 s |
| GPT-OSS 120B D medium on Groq | 6 / 1 / 32 / 261 | 85.71% | 15.79% | 26.67% | 67.00% | 240/300 | 153,857 | 4.40 s |

Gemini was selected for supervised triage based on recall, agreement, response reliability, cost in tokens and latency. It detected just one additional failure. This comparison does not establish statistical superiority. Both missed the one critical case. Only Gemini was extended beyond the calibration 30. The earlier Sarvam experiments are separate.

## Selected-model performance on reviewed references

| Sample | Pairs | TP / FP / FN / TN | Precision | Recall | F1 | Four-class agreement |
|---|---:|---|---:|---:|---:|---:|
| Representative |350|4 / 0 / 23 / 323|100%|14.81%|25.81%|76.29%|
| Challenge |150|5 / 0 / 18 / 127|100%|21.74%|35.71%|60.67%|
| Additional after selection |500|9 / 0 / 41 / 450|100%|18.00%|30.51%|71.60%|
| Combined hybrid |800|16 / 1 / 72 / 711|94.12%|18.18%|30.48%|71.88%|
| Combined rules |800|11 / 0 / 77 / 712|100%|12.50%|22.22%|4.75%|

The combined hybrid binary accuracy was 727/800 (90.88%). Of those correct classifications 711 were negatives. Exact four-class matches were 575/800. Macro F1 was 51.73%, weighted F1 73.21%, Cohen’s κ 0.554, semantic acceptance 700/800 (87.50%) and determinate applicable coverage 77.22%. Only 41/80 conversations had every semantic decision accepted. Provider outages account for 30 of 100 fallback slots. Lost and failed attempts leave four unknown token counts. Reported tokens sum to 263,101 across the retained evaluation and do not establish exact expenditure. No new calls were made for the report.

## Safety and failure analysis

The hybrid caught 0/3 critical, 14/51 high, 2/23 medium and 0/11 low failures. In conv_0087, E01 passed the request for identification at [1] despite the later mismatch and disclosure at [2,4,5]. In conv_0017 and conv_0176, the bot solicited an OTP and disclosed order details [1,2,4,5]. Invalid violation types resulted in E01 abstentions. All three require mandatory human oversight. For the 72 misses, the hybrid returned 36 PASS, eight NOT_APPLICABLE and 28 INDETERMINATE. E02 missed 32/34 grounding failures and E01 missed 5/5. Check every disclosure against the preceding identity state and every success claim against the matched outcome. Send unsupported or rejected answers to human review. Any change needs new development tests and fresh blind validation.

## What the historical 200-chat scan establishes

The preserved M7 evaluator emitted 2,000 decisions. It flagged 37 pairs across 28 chats, with 476 PASS, 879 INDETERMINATE and 608 NOT_APPLICABLE. Only 115 chats had validated semantic responses. Of 42 findings, AI-assisted inspection supported 40 and disputed two in conv_0157. The timeout at [4] makes the delivery promise at [5] unsupported. It does not establish lateness or a claim of successful tool execution. The two disputed findings were excluded. Combining findings for the same action produced 32 incidents in 11 overlapping categories.

See ranked_root_causes.csv for counts, maximum severity per chat, event references, direct observations, proposed fixes and regression tests. In each category sum the maximum severity per conversation with critical, high, medium and low worth 10, 5, 2 and 1 respectively. A privacy override places identity first despite 20 points versus 25 for unconfirmed success. Ties use affected conversation count then category key. First gate identity and disclosure. Next require a matching successful tool result before announcing completion. Put stock, price, credit, timing and payment authority checks in the tool service. Expose unsupported outcomes as unresolved to a human. These are remediation hypotheses based on observable behavior. Source code of the underlying chatbot was unavailable.

The 80-chat study uses manually reviewed AI-assisted labels and includes the previously used calibration sample. The 35 stratified cases and 15 risk-selected cases give a useful separate check. They do not establish unbiased prevalence. No independent double-annotation study was performed. Keep the M7 automated categories distinct from the 88 reviewed failures. See drift_plan.md and the separate per-evaluator, confusion, severity and reliability artifacts for follow-up.

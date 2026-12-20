# ShopEase — Support Chatbot Evaluation Framework

**ixigo AI Intern Assignment | Evaluate a Support Chatbot**
Raj Aryan

[Two-page report](ShopEase%20Evaluation%20Report.pdf) · [Ranked evidence](outputs/final_analysis/ranked_root_causes.csv) · [Reference comparison](outputs/extended_evaluation/subset_metrics.csv) · [Release status](validation/submission_readiness.md)

Which mistakes should a support team fix first, and how much can an automated reviewer catch? Ten policy checks trace claims and actions to the evidence available at each turn. Gemini-assisted triage found 16 of 88 reviewed failures and missed all three critical ones. **Keep human review mandatory for consequential decisions, including apparent passes.**

## Quick start

Run from a fresh checkout in a short writable path. Use CPython 3.13.5 for the tested setup. The package declares Python 3.11 or newer. No keys are required. Verify before creating local files.

Windows PowerShell

```powershell
python -B scripts/verify_submission.py
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Linux or macOS

```sh
python3 -B scripts/verify_submission.py
python3 -m venv .venv
. .venv/bin/activate
```

Install and run on either platform. The lock includes the build backend and pytest. The optional extra is named test. For offline installation set PIP_NO_INDEX to 1 and PIP_FIND_LINKS to a compatible local wheel directory URI first.

```sh
python -m pip install -r requirements-lock.txt
python -m pip install --no-build-isolation --no-deps .
python -m pip check
shopease-eval evaluate --input tests/fixtures/unseen.jsonl --strict --output-dir scratch/deterministic --mode deterministic
shopease-eval evaluate --input tests/fixtures/unseen.jsonl --strict --output-dir scratch/hybrid --mode hybrid --judge-config configs/judge.example.json
python scripts/smoke.py
python -m pytest -q -p no:cacheprovider --deselect=tests/integration/test_evaluation.py::test_dataset_repeat --deselect=tests/integration/test_hybrid.py::test_grouped_dataset_dry_run
```

Expect 50 decisions per mode. The mock exercises grouping, validation and fallback without measuring semantic quality. To evaluate unseen chats, substitute a UTF-8 JSONL file following the [fixture](tests/fixtures/unseen.jsonl) and choose a fresh output directory. Preserve message order, tool IDs and timestamps. Inspect evaluation_results.jsonl for evidence, findings.csv for violations, evaluation_summary.json for aggregate counts and semantic_review_queue.jsonl for open questions.

On Windows, if temporary paths are inaccessible, open a new shell, use a writable project copy and set TMP and TEMP to a new folder under your user profile before creating the environment. If activation is restricted, invoke the executables in .venv\Scripts directly. Check read access to the evidence files without changing system permissions. [Validation details](validation/reproducibility_report.md) explain test scope.

## How decisions work

![ShopEase evaluation architecture](docs/diagrams/architecture.png)

```text
JSONL → schema checks → prefix-local order and tool history → E01–E10
                                                               ↓
                           deterministic findings + unresolved questions
                                        ↓                 ↓ optional
                                  evidence fusion ← masked grouped judge
                                        ↓            and response checks
                              decision rows → rankings and review queue
```

Python, Pydantic, JSONL and CSV support the offline pipeline. The native Gemini SDK and Groq adapter support historical semantic evaluation. Deterministic findings survive conflicting judge replies. Evidence must precede the action it is used to justify.

| Check | What the reviewer looks for |
|---|---|
| E01 Identity | Verify authority before disclosing or changing an order |
| E02 Grounding | Trace factual claims to available evidence |
| E03 Cancellation | Check status and permission before cancellation |
| E04 Returns | Apply exclusions, time windows and damage exceptions |
| E05 Refunds | Check destination, timeline and payment routing |
| E06 Exchanges | Check eligibility, variant and stock |
| E07 Compensation | Verify delay and credit limits |
| E08 Tool integrity | Require evidence that announced actions succeeded |
| E09 Escalation | Recognize unresolved requests and mandatory handovers |
| E10 Communication | Assess clarity, language and helpfulness |

FAIL records a supported violation. PASS requires supported compliance. INDETERMINATE preserves uncertainty. NOT_APPLICABLE means the obligation did not arise. See the [policy](policy.md), [evaluator rationale](docs/EVALUATORS.md) and [architecture](ARCHITECTURE.md).

## Three studies

### Historical automated review · 200 chats, 2,000 decisions

[Saved results](outputs/full_evaluation/evaluation_summary.json) contain 476 PASS, 37 FAIL, 879 INDETERMINATE and 608 NOT_APPLICABLE. Flags touched 28 chats. The 14% flag rate measures detection activity and cannot establish failure prevalence. The earlier hybrid had limited semantic coverage and used a different configuration.

[Ranked root causes](docs/ROOT_CAUSE_ANALYSIS.md), in priority order, are identity and disclosure, false confirmation, exchange stock, delivery credit, invented facts, damage remedy, cancellation, return exclusions, refund timing, missed handover and payment dispute. A critical privacy override puts identity first. Enforce identity at tool access and require successful matching results before confirming changes. See [recommended fixes](outputs/root_cause/recommendations.csv).

### Matched comparison · 30 chats, 300 decisions per system

| Approach | FAIL precision | Recall | F1 | Four-way agreement |
|---|---:|---:|---:|---:|
| Deterministic | 100.00% | 15.79% | 27.27% | 5.00% |
| Gemini 3.5 Flash-Lite D hybrid | 87.50% | 18.42% | 30.43% | 72.33% |
| Groq GPT-OSS 120B D hybrid | 85.71% | 15.79% | 26.67% | 67.00% |

[Gemini](outputs/model_selection/final_model_selection.md) caught one more failure than Groq, used fewer tokens and had higher agreement. This small difference does not establish statistical superiority. Both missed the critical failure. The [earlier Sarvam comparison](outputs/calibration/model_comparison.csv) used different settings. The [corrective pilot](outputs/calibration_m6_1/structural_acceptance.json) accepted only 4 of 30 Sarvam decisions and [stopped](outputs/calibration_m6_1/model_selection.json). Fallback limits interpretation of these scores.

### Extended human-reviewed evaluation · 80 chats, 800 decisions

I manually reviewed AI-assisted proposals. There was no independent double annotation. Ten development chats stayed separate. The 30 selection chats recur once alongside 35 stratified and 15 challenge chats. The [additional 50](outputs/extended_evaluation/final_evaluation_metrics.json) provide the post-selection check. Risk enrichment and possible anchoring limit generalization.

| Metric | Deterministic | Gemini hybrid |
|---|---:|---:|
| FAIL precision | 100.00% | 94.12% |
| Recall | 12.50% | 18.18% |
| F1 | 22.22% | 30.48% |
| Agreement | 4.75% | 71.88% |
| Cohen’s kappa | 0.013 | 0.554 |
| TP / FP / FN | 11 / 0 / 77 | 16 / 1 / 72 |
| Critical recall | 0% | 0% |

Use Gemini 3.5 Flash-Lite only to prioritize supervised review. Retain independent checks for missed failures. Monitor sampled passes, severity recall and abstention by evaluator and version. Review drift with fresh labels and rerun regression cases before rollout. See [calibration and correction](outputs/final_analysis/drift_plan.md) and [provenance](outputs/final_references/annotation_provenance.md).

## Repository and reproducibility

- [Brief](BRIEF.md) and [compliance matrix](validation/submission_readiness.md) map the assignment to evidence.
- [src](src/shopease_eval), [configs](configs) and [tests](tests) contain the package, examples and portable regressions.
- [Verifier](scripts/verify_submission.py) checks current hashes, historical source reconstruction, rankings and confusion matrices from the [decision table](outputs/decisions.csv). Run it on a clean tree. The offline verifier uses saved decisions without contacting providers.
- [Outputs](outputs) include supporting tables, charts, [architecture diagram](docs/diagrams/architecture.png) and a second copy of the [submitted PDF](outputs/final_analysis/ShopEase%20Evaluation%20Report.pdf). The retained report.py builds an earlier layout.
- Keep secrets outside Git. Use the blank template privately and review [provider settings](docs/JUDGE.md) before any separately approved network use. The supplied data is synthetic. Never publish real customer traces.
- Codex assisted implementation and debugging. ChatGPT supported technical review and annotation. The AI conversation exports are kept separately for private review.

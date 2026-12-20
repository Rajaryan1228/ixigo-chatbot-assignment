# M8.2C model selection

Supervisor selection is Gemini gemini-3.5-flash-lite, frozen D, for supervised triage and the extended evaluation. Use packed-v1, short-v1, default reasoning, temperature 0, local-v2 privacy, 4096 maximum output tokens and one worker. Keep the maintained fusion and validation path. Groq remains a completed comparison candidate.

| Calibration measure | Gemini D | Groq D medium |
|---|---:|---:|
| Failure precision | 87.50% | 85.71% |
| Failure recall | 18.42% | 15.79% |
| F1 | 30.43% | 26.67% |
| Exact agreement | 72.33% | 67.00% |
| Semantic acceptance | 90.33% | 80.00% |
| Total tokens | 102,472 | 153,857 |
| Mean latency | 2.94 s | 4.40 s |

Gemini detected seven of 38 failures and Groq six. Both missed the sole critical failure, conv_0087 E01. Gemini returned PASS. Require independent human checks of sensitive disclosures and other high-risk actions. Neither model is approved for autonomous evaluation. The one additional detection on a previously used calibration set does not establish statistical superiority.

The configuration manifest and Gemini candidate hashes are recorded in outputs/extended_evaluation/preflight_validation.json.

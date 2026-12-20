# Dependency decisions

[Static imports](imports.json) were collected before exclusion by resolving relative imports from the staged source, tests and scripts. Conditional and function-local imports are included. This inventory describes the original package. The current verifier additionally imports the standard library ast module.

Keep all 56 Python modules and both package resources. The historical runtime freeze covers 54 Python files and two resources. The two additional design modules dataset_design.py and dataset_freeze.py are verified separately against the original staging hashes. The selected adapter is judges/gemini.py and the comparison adapter is judges/groq.py. Neither is needed for a deterministic invocation.

| Module | Reason retained |
|---|---|
| groq_pilot | Imported by token_trial and token_wire |
| token_trial | Imported by alignment and dataset_freeze |
| alignment | Imported by alignment_metrics |
| alignment_metrics | Historical scoring entry point with no detected inbound static import, included in the frozen package hash set |
| corrective | Used by groq_pilot and corrective_reporting |
| corrective_reporting | Referenced from corrective |

Neither removed duplicate is a required input to the shipped scripts. The verifier reads final_dataset_design/configuration_freeze_manifest.json and the README points to extended_evaluation/subset_metrics.csv. The distinct matched model_comparison.csv remains in final_benchmark. Original paths and hashes are recorded in the [exclusions](submission_exclusion_manifest.json).

The locked environment includes the build backend, runtime dependencies and pytest. ReportLab and the optional PyMuPDF inspection utility are separate authoring dependencies. No online SDK operation is part of the verification workflow.

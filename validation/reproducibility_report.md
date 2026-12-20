# Reproduction record

The technical repository contains 193 files. The inventory checks 192 files, including both copies of the report. It excludes itself and root Git metadata. Private conversation exports are outside the release. Run the verifier on a clean checkout before installing or generating outputs.

The refresh used the existing offline Python 3.13 environment and a disposable copy. Both reports have two pages. The previous M9 installation is documented below.

## Environment

A disposable copy outside the original workspace used a fresh virtual environment, local locked wheels, disabled network package lookup, writable TMP, TEMP, TMPDIR and pytest cache disabled. No credential was required. The local package built with the documented pip options. pip check found no broken requirements. All 55 submodules plus the root imported. The registry contained E01 through E10. The README commands used explicit virtual environment executables. Activation syntax, macOS, Linux and online dependency retrieval were not tested. Git commands are manual instructions and were not executed against a remote.

The [current run](offline_test_results.txt) passed 234 tests. The original workspace's 240 passes, three permission failures and 95 setup errors were reported by the candidate in a different suite. This run demonstrates a portable path without those errors. It does not diagnose every original test. The supplied verifier was available inside the approved candidate. All 13 historical source entries were readable and matched their retained hashes. The separate M8.5B equivalence record covers the earlier code cleanup.

## Evidence

Both CLI examples produced 50 valid unique typed decisions without execution errors. Mock responses exercised integration offline. The three assignment inputs matched their workspace originals. Recounting 2,000 unique historical rows gave 476 passes, 37 failures across 28 conversations, 879 indeterminate and 608 inapplicable. All requested matched and extended metrics agreed with the frozen artifacts at their published precision. The preserved 800-row projection enables rescoring without private inputs. The 30 calibration conversations recur in the 80-chat study. No new inference ran.

PyMuPDF verified two pages and the submitted PDF SHA-256 afcc4164abfcb6e9384a764f2b0e16ec47bf52c1c273ec0ffccd9769ab871167. The earlier pilot and historical full-run summaries are separate evidence. See [workspace comparison](original_workspace_integrity.json) and [security screening](security_review.json).

## Actual portable verification output

```text
python -B scripts/verify_submission.py
Checked 42 source lines and evidence index sets, 40 supported findings, 32 incidents, 11 rankings.
192 file hashes and local Markdown links verified
56 historical package hashes restored and verified
Both copies match the validated two-page PDF
calibration 300 classification and confusion matrices verified
representative 350 classification and confusion matrices verified
challenge 150 classification and confusion matrices verified
additional 500 classification and confusion matrices verified
combined 800 classification and confusion matrices verified
```

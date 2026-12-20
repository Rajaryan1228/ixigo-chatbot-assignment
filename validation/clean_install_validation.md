# Clean install validation

Windows, CPython 3.13.5. The original baseline ran in a separate directory with a previously installed build whose packaged files matched all original hashes. The cleaned tree was copied to a fresh directory. A new virtual environment installed the locked dependencies, built the package with build isolation disabled and passed pip check. All 55 submodules plus the root imported successfully.

The README pip commands used a local wheel store through PIP_NO_INDEX and PIP_FIND_LINKS. The explicit wheelhouse commands also passed on the installed environment. No online package resolution was attempted. Commands used the virtual environment executables directly. Shell activation and Linux/macOS execution were not independently tested.

Both CLI examples produced 50 distinct decisions without errors. Each had 1 FAIL, 27 INDETERMINATE and 22 NOT_APPLICABLE. The mock scheduled five groups for 24 questions. Smoke checks verified source evidence and strict and tolerant handling. See [test output](offline_test_results.txt) and [file comparisons](regression_equivalence_report.json). The verifier runs from the extracted bundle without a network connection or access to the original package.

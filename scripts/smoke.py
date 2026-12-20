"""Check the installed CLI on synthetic records and one malformed line."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import os


def main():
    cli = Path(sys.executable).with_name("shopease-eval.exe" if os.name == "nt" else "shopease-eval")
    source = Path("tests/fixtures/unseen.jsonl")
    inputs = [json.loads(s) for s in source.read_text().splitlines()]
    with tempfile.TemporaryDirectory() as temp:
        d = Path(temp)
        env = {k:v for k,v in os.environ.items() if k not in
               ("GEMINI_API_KEY", "GOOGLE_API_KEY", "SARVAM_API_KEY")}
        subprocess.run([cli,"evaluate","--input",source,"--strict","--output-dir",d],env=env,check=True)
        rows = [json.loads(s) for s in (d/"evaluation_results.jsonl").read_text(encoding="utf8").splitlines()]
        assert len(rows) == len({(r["conversation_id"],r["evaluator_id"]) for r in rows}) == 10*len(inputs)
        findings = [f for r in rows for f in r["findings"]]
        assert len(findings) == 1 and findings[0]["code"] == "NO_PRIOR_LOOKUP"
        assert findings[0]["evidence"] == [{"line":2,"index":1,"path":"tool_calls.0"}]
        assert inputs[1]["messages"][1]["tool_calls"][0]["name"] == "cancel_order"
        bad = d/"mixed.jsonl"
        bad.write_bytes(source.read_bytes()+b"{\n")
        for flags,expected in [(["--strict"],4),([],0)]:
            result = subprocess.run([cli,"audit","--input",bad,"--output-dir",d,*flags],env=env)
            assert result.returncode == expected
            issues = [json.loads(s) for s in (d/"data_quality_issues.jsonl").read_text().splitlines()]
            assert {(r["line"],r["code"]) for r in issues} == {(4,"missing_result"),(len(inputs)+1,"malformed_json")}
        print("Verified unique pairs, write evidence, missing result and strict/tolerant exits.")


if __name__ == "__main__":
    main()

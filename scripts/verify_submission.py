"""Run from package root in normal Python mode, offline."""
import ast
import csv, hashlib, json, re, shutil, subprocess, sys, tempfile
from pathlib import Path
from urllib.parse import unquote
from scoring import score, V

if not __debug__:
    raise RuntimeError("Remove Python optimization flags")
def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):
    return json.loads(Path(path).read_bytes())

inventory_path = "validation/submission_inventory.json"
manifest = read(inventory_path)
# An owner's local checkout may also contain separately inventoried private files.
private_index = Path(".git/info/private-files.json")
private = read(private_index) if private_index.is_file() else {}
assert all(name.startswith("ai_chats/") for name in private)
assert not any(name.startswith("ai_chats/") for name in manifest)
for name, checksum in private.items():
    assert digest(name) == checksum, "Private copy changed"
actual = set()
for entry in Path(".").rglob("*"):
    if entry.parts[0] == ".git":
        continue
    assert not entry.is_symlink(), entry
    if entry.is_file() and entry.as_posix() != inventory_path:
        actual.add(entry.as_posix())
assert actual == set(manifest) | set(private), "Unexpected or missing files. Verify a clean copy before installing."

for name, checksum in manifest.items():
    assert digest(name) == checksum, name
    if name.endswith(".md"):
        for link in re.findall(r"\]\(([^)]+)\)", Path(name).read_text("utf8")):
            assert (Path(name).parent / unquote(link.split("#")[0])).exists(), link
print(len(manifest), "file hashes and local Markdown links verified")
m = read("outputs/final_references/reference_manifest.json")
assert digest("conversations.jsonl") == m["source_sha256"]
assert digest("policy.md") == m["policy_sha256"]
assert digest("outputs/final_dataset_design/configuration_freeze_manifest.json") == m["configuration_sha256"]
assert len({json.loads(line)["conversation_id"] for line in Path("conversations.jsonl").read_bytes().splitlines() if line.strip()}) == 200
freeze=read("outputs/final_dataset_design/configuration_freeze_manifest.json")
assert freeze["candidates"]["gemini"]["policy"]==digest("src/shopease_eval/policy_v3_2.json")
def executable(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if ast.get_docstring(node) is not None:
                node.body.pop(0)
    return ast.dump(tree)


history = read("validation/source_change_manifest.json")
frozen = freeze["deterministic"]["package_hashes"]
# Two design utilities were recorded in the staging inventory outside the runtime freeze.
design = {"src/shopease_eval/dataset_freeze.py", "src/shopease_eval/dataset_design.py"}
assert set(frozen).isdisjoint(design)
assert set(frozen) | design == {p for p in history["files"] if p.startswith("src/")}
for path, record in history["files"].items():
    current = Path(path).read_bytes()
    assert digest(path) == record["candidate"], path
    lines = current.decode("utf8").splitlines(keepends=True)
    for start, stop, prior in reversed(record["restore"]):
        lines[start:stop] = prior
    original = "".join(lines).encode("utf8")
    assert hashlib.sha256(original).hexdigest() == record["original"], path
    if path in frozen:
        assert record["original"] == frozen[path], path
    if path.startswith("src/") and path.endswith(".py"):
        assert executable(original) == executable(current), path
    if record["original"] == record["candidate"]:
        assert original == current
print(len(frozen), "historical package hashes restored and verified")
pdf = read("outputs/final_analysis/pdf_validation.json")
reports = ["ShopEase Evaluation Report.pdf", "outputs/final_analysis/ShopEase Evaluation Report.pdf"]
assert pdf["pages"] == 2 and pdf["paths"] == reports
for report in reports:
    assert digest(report) == pdf["sha256"], report
print("Both copies match the validated two-page PDF")
with tempfile.TemporaryDirectory() as tmp:
    for name in ("conversations.jsonl","outputs/root_cause/root_cause_rankings.csv","outputs/root_cause/root_cause_findings.jsonl"):
        (Path(tmp)/name).parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(name,Path(tmp)/name)
    ranked = Path("outputs/final_analysis/ranked_root_causes.csv")
    (Path(tmp)/ranked.parent).mkdir()
    subprocess.run([sys.executable,Path("scripts/final_rankings.py").resolve()],cwd=tmp,check=True)
    assert digest(Path(tmp)/ranked) == digest(ranked)

with open("outputs/decisions.csv", newline="") as stream:
    rows = list(csv.DictReader(stream))
expected = {(c, f"E{i:02}", s) for s, ids in m["subsets"].items() for c in ids for i in range(1,11)}
assert len(rows)==800 and len({r["conversation_id"] for r in rows})==80
assert {(r["conversation_id"],r["evaluator_id"],r["subset"]) for r in rows} == expected
assert len({(r["conversation_id"],r["evaluator_id"]) for r in rows})==800
assert all(bool(r["groq"])==(r["subset"]=="calibration") for r in rows)
ext = read("outputs/extended_evaluation/final_evaluation_metrics.json")
matched = read("outputs/final_benchmark/classification_metrics.json")
cm = read("outputs/final_benchmark/confusion_matrices.json")
assert cm["order"]==V
for subset,n in dict(calibration=300,representative=350,challenge=150,additional=500,combined=800).items():
    data=[r for r in rows if subset in ("combined",r["subset"]) or
          (subset=="additional" and r["subset"]!="calibration")]
    assert len(data)==n
    for col, model in [("baseline","deterministic"),("gemini_D","gemini"),("groq","groq")]:
        if model=="groq" and subset!="calibration":
            continue
        assert all(r["reference"] in V and r[col] in V for r in data)
        metrics, matrix=score([({"verdict":r["reference"],"severity":r["severity"]},{"verdict":r[col]}) for r in data])
        if subset=="calibration":
            assert dict(metrics, partial=len(data)<300, execution_coverage=len(data)/300)==matched[model] and matrix==cm["matrices"][model], model
        if model!="groq":
            target=ext[subset][col]
            assert metrics==target["classification"] and matrix==target["matrix"], (subset,col)
    print(subset,n,"classification and confusion matrices verified")

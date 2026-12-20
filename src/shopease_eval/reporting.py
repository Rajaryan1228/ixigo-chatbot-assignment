"""Stable offline artifacts. All rates carry their component counts."""
import csv
import json
from collections import Counter
from pathlib import Path

from .evaluation import Result, Severity, Verdict

OUTPUTS = ("evaluation_summary.json", "run_manifest.json", "evaluation_results.jsonl",
           "semantic_review_queue.jsonl", "evaluation_errors.jsonl", "evaluator_metrics.csv", "findings.csv")


def metrics(rows: list[Result]) -> dict:
    """Summarize verdicts while tracking abstentions separately from resolved decisions."""
    counts = Counter(r.verdict for r in rows)
    determinate = counts[Verdict.FAIL] + counts[Verdict.PASS]
    applicable = determinate + counts[Verdict.UNKNOWN]
    severity = Counter(f.severity for r in rows for f in r.findings)
    return dict(total=len(rows), **{k.value: counts[k] for k in Verdict},
                applicable=applicable, determinate=determinate,
                determinate_coverage=determinate / applicable if applicable else None,
                failure_rate=counts[Verdict.FAIL] / determinate if determinate else None,
                semantic_reviews=sum(len(r.reviews) for r in rows),
                execution_errors=sum(bool(r.execution_error) for r in rows),
                affected_conversations=len({r.conversation_id for r in rows if r.findings}),
                **{k.value: severity[k] for k in Severity})


def write(directory: Path, source: Path, rows: list[Result], errors: list[dict], manifest: dict) -> dict:
    """Export decision rows, review queues and aggregate evidence for the run."""
    measures = {k: metrics([r for r in rows if r.evaluator_id == k])
                for k in manifest["evaluator_versions"]}
    summary = dict(overall=metrics(rows), evaluators=measures)
    if "judge_mode" in manifest:
        summary.update(judge_mode=manifest["judge_mode"], metrics_source=manifest["metrics_source"])
    files = {
        "evaluation_summary.json": json.dumps(summary, indent=2, sort_keys=True) + "\n",
        "run_manifest.json": json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        "evaluation_results.jsonl": "".join(r.model_dump_json() + "\n" for r in rows),
        "semantic_review_queue.jsonl": "".join(q.model_dump_json() + "\n" for r in rows for q in r.reviews),
        "evaluation_errors.jsonl": "".join(json.dumps(e, sort_keys=True) + "\n" for e in errors),
    }
    directory.mkdir(parents=True, exist_ok=True)
    for name in [*files, "evaluator_metrics.csv", "findings.csv"]:
        target = directory / name
        if target.is_symlink() or target.exists() and (
                target.samefile(source) or target.stat().st_nlink > 1 or not target.is_file()):
            raise OSError("Unsafe destination")
    for name, content in files.items():
        (directory / name).write_text(content, encoding="utf8", newline="\n")
    with (directory / "evaluator_metrics.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["evaluator_id", *summary["overall"]])
        for k, measure in measures.items():
            writer.writerow([k, *measure.values()])
    with (directory / "findings.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["conversation_id", "evaluator_id", "event_id", "code", "severity",
                         "rule", "section", "outcome", "rationale", "evidence"])
        for r in rows:
            for item in r.findings:
                writer.writerow([r.conversation_id, r.evaluator_id, item.event_id, item.code,
                                 item.severity, item.rule, item.section, item.outcome,
                                 item.rationale, json.dumps([x.model_dump() for x in item.evidence])])
    return summary

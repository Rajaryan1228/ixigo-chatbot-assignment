"""Command-line audit, deterministic evaluation and optional grouped judging."""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from .audit import audit
from .ingestion import InvalidDataset, load_jsonl


def safe_label(value: str) -> str:
    """Mask contact-like strings at the export boundary."""
    if "@" in value or re.search(r"(?:\d[ .()-]*){10}", value):
        return "[redacted]"
    return value


def safe_issue(issue: dict) -> dict:
    return {k: safe_label(v) if isinstance(v, str) else v for k, v in issue.items()}


def main(argv: list[str] | None = None) -> int:
    """Dispatch audit and evaluation commands, translating validation failures into exit codes."""
    parser = argparse.ArgumentParser(prog="shopease-eval")
    commands = parser.add_subparsers(required=True, dest="command")
    from .evaluators.registry import REGISTRY
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--input", type=Path, required=True)
    evaluate.add_argument("--output-dir", type=Path)
    evaluate.add_argument("--mode", choices=["deterministic", "hybrid"], default="deterministic")
    evaluate.add_argument("--judge-config", type=Path)
    evaluate.add_argument("--model")
    evaluate.add_argument("--max-requests", type=int)
    evaluate.add_argument("--max-conversations", type=int)
    evaluate.add_argument("--cache", action=argparse.BooleanOptionalAction)
    evaluate.add_argument("--dry-run", action="store_true")
    evaluate.add_argument("--authorize-external", action="store_true")
    evaluate.add_argument("--strict", action="store_true")
    evaluate.add_argument("--conversation-id", action="append")
    evaluate.add_argument("--evaluator", action="append", choices=REGISTRY)
    for name in ("inspect", "context-audit"):
        sub = commands.add_parser(name)
        sub.add_argument("--input", type=Path, required=True)
        sub.add_argument("--output-dir", type=Path, default=Path("outputs/context"))
        if name == "inspect":
            sub.add_argument("--conversation-id", required=True)
    command = commands.add_parser("audit")
    command.add_argument("--input", type=Path, required=True)
    command.add_argument("--output-dir", type=Path, default=Path("outputs/audit"))
    command.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)
    status = 0
    try:
        data = load_jsonl(args.input, strict=getattr(args, "strict", False))
    except InvalidDataset as exc:
        data = exc.dataset
        status = 4
    except FileNotFoundError:
        print("Input file missing", file=sys.stderr)
        return 3
    except OSError as exc:
        print(f"Cannot read input: {exc}", file=sys.stderr)
        return 2

    if args.command == "evaluate":
        from .runner import run
        if args.max_conversations is not None and args.max_conversations < 1:
            return 2
        if args.mode == "deterministic" and (args.dry_run or args.authorize_external or
                args.model or args.judge_config or args.cache is not None or args.max_requests is not None):
            print("Judge options require hybrid mode", file=sys.stderr)
            return 2
        if args.output_dir is None:
            args.output_dir = Path("outputs/hybrid" if args.mode == "hybrid" else "outputs/evaluation")
        try:
            return run(data, args)
        except (ValueError, TypeError):
            print("Check judge configuration, authorization, price limits and credentials.", file=sys.stderr)
            return 2
        except OSError:
            print("Evaluation output unavailable", file=sys.stderr)
            return 5
    if args.command != "audit":
        from .inspection import export
        try:
            return export(data, args.input, args.output_dir, getattr(args, "conversation_id", None))
        except OSError:
            print("Cannot write context", file=sys.stderr)
            return 5
    report = audit(data)
    report["duplicate_conversation_ids"] = [
        safe_label(key) for key in report["duplicate_conversation_ids"]
    ]
    for field in ("by_channel", "by_bot_version", "by_end_reason", "calls_by_tool",
                  "results_by_tool", "errors_by_tool", "error_codes"):
        masked: Counter[str] = Counter()
        for label, count in report[field].items():
            masked[safe_label(label)] += count
        report[field] = masked
    report["trace_issues"] = [safe_issue(i) for i in report["trace_issues"]]
    summary = args.output_dir / "dataset_audit.json"
    issues = args.output_dir / "data_quality_issues.jsonl"
    try:
        for target in (summary, issues):
            if target.is_symlink() or (target.exists() and (
                target.samefile(args.input) or target.stat().st_nlink > 1 or not target.is_file()
            )):
                print("Unsafe output target", file=sys.stderr)
                return 2
        args.output_dir.mkdir(parents=True, exist_ok=True)
        summary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8", newline="\n")
        issues.write_text("".join(json.dumps(safe_issue(i), sort_keys=True) + "\n"
                                  for i in data.issues),
                          encoding="utf-8", newline="\n")
    except OSError as exc:
        print(f"Cannot write audit: {exc}", file=sys.stderr)
        return 5
    print(f"Valid {len(data.records)}, rejected {data.rejected}, blank {data.blank_lines}, "
          f"messages {report['messages']}, missing results {report['missing_results']}, "
          f"issues {len(data.issues)}")
    if not data.records:
        print("No usable conversations", file=sys.stderr)
        return status or 2
    return status


if __name__ == "__main__":
    sys.exit(main())

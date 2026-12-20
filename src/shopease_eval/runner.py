"""One isolated result per selected conversation and evaluator."""
from argparse import Namespace
import platform
from time import perf_counter

from .context import Context
from .evaluation import Result, Verdict, sections
from .evaluators.base import Check, Trace
from .evaluators.registry import REGISTRY, VERSIONS
from .ingestion import Dataset
from .policy import CONFIG, CONFIG_HASH
from .privacy import public_id
from .reporting import write


def evaluate(context: Context, keys: list[str] | None = None) -> list[Result]:
    """Run each selected check independently so an exception cannot erase other results."""
    rows = []
    trace = None
    for key in keys or REGISTRY:
        fn, rules = REGISTRY[key]
        try:
            if trace is None:
                trace = Trace(context)
            check = Check(trace, key, rules)
            fn(check)
            rows.append(check.finish().model_copy(update={"evaluator_version": VERSIONS[key]}))
        except Exception as exc:
            rows.append(Result(conversation_id=public_id(context.conversation.conversation_id),
                               evaluator_id=key, evaluator_version=VERSIONS[key],
                               verdict=Verdict.UNKNOWN, method="deterministic",
                               rules=sections(rules), reason="execution_error",
                               execution_error=type(exc).__name__))
    return rows


def run(data: Dataset, args: Namespace) -> int:
    """Evaluate accepted records and write decisions with their run metadata."""
    start = perf_counter()
    selected = set(args.conversation_id or [])
    keys = [k for k in REGISTRY if not args.evaluator or k in args.evaluator]
    if selected - {c.conversation_id for _, c in data.records}:
        print("Conversation unavailable")
        return 2
    records = [(line, c) for line, c in data.records if not selected or c.conversation_id in selected]
    records = records[:args.max_conversations]
    if data.rejected and args.strict:
        records = []
    rows = [row for line, c in records for row in evaluate(Context(c, line), keys)]
    errors = [dict(stage="ingestion", line=i["line"], code=i["code"])
              for i in data.issues if i["severity"] == "fatal"]
    errors.extend(dict(stage="evaluation", conversation_id=r.conversation_id,
                       evaluator_id=r.evaluator_id, code=r.execution_error)
                  for r in rows if r.execution_error)
    manifest = dict(input_sha256=data.sha256, policy_version=CONFIG["version"],
                    config_sha256=CONFIG_HASH, evaluator_versions={k: VERSIONS[k] for k in keys},
                    mode=args.mode, python=platform.python_version(), strict=args.strict,
                    selection=sorted(public_id(i) for i in selected), processed=len(records),
                    rejected=data.rejected, evaluation_seconds=perf_counter() - start)
    judge_errors = 0
    if args.mode == "hybrid":
        from .judges.runner import ARTIFACTS, configuration, run_groups
        from .reporting import OUTPUTS
        config = configuration(args)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        for name in (*ARTIFACTS, *OUTPUTS):
            p = args.output_dir / name
            if p.is_symlink() or p.exists() and (not p.is_file() or p.stat().st_nlink > 1
                    or p.samefile(args.input) or args.judge_config and p.samefile(args.judge_config)):
                raise OSError("Unsafe destination")
        cache_dir = args.output_dir / ".judge_cache"
        if cache_dir.is_symlink() or cache_dir.resolve() in args.input.resolve().parents:
            raise OSError("Unsafe cache")
        rows, judge, judge_errors = run_groups(records, rows, config, args.output_dir,
            manifest["evaluator_versions"], args.dry_run, args.authorize_external)
        manifest.update(judge_mode=judge["mode"], model=config.model,
                        metrics_source="deterministic" if args.dry_run or config.provider == "mock" else "hybrid",
                        evaluation_seconds=perf_counter() - start)
    m = write(args.output_dir, args.input, rows, errors, manifest)["overall"]
    print(f"Processed {len(records)}, rejected {data.rejected}, results {len(rows)}, "
          f"reviews {m['semantic_reviews']}, errors {m['execution_errors']}")
    if not records:
        return 4 if data.rejected else 2
    return 6 if m["execution_errors"] else (7 if judge_errors else 0)

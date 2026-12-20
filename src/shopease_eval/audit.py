"""Descriptive statistics over retained conversations only."""
from collections import Counter
from statistics import mean

from .ingestion import Dataset


def audit(data: Dataset) -> dict:
    """Summarize accepted records and report ingestion issues with source coordinates."""
    conversations = [c for _, c in data.records]
    sizes = [len(c.messages) for c in conversations]
    starts = [c.started_at for c in conversations]
    roles, calls, results, errors, codes = (Counter() for _ in range(5))
    nulls = 0
    for c in conversations:
        for m in c.messages:
            roles[m.role] += 1
            nulls += m.role == "assistant" and m.content is None
            calls.update(call.name for call in m.tool_calls or [])
            if m.role == "tool":
                results[m.name] += 1
                code = m.content.get("error")
                if code is not None and code is not False and code != "":
                    errors[m.name] += 1
                    codes[code if isinstance(code, str) else "<unstructured>"] += 1

    counts = Counter(issue["code"] for issue in data.issues)
    return {
        "sha256": data.sha256,
        "physical_lines": data.physical_lines,
        "blank_lines": data.blank_lines,
        "non_empty_records": data.physical_lines - data.blank_lines,
        "valid_conversations": len(conversations),
        "invalid_conversations": data.rejected,
        "unique_conversation_ids": len({c.conversation_id for c in conversations}),
        "duplicate_conversation_ids": sorted({
            i["conversation_id"] for i in data.issues if i["code"] == "duplicate_id"
        }),
        "duplicate_records": counts["duplicate_id"],
        "messages": sum(sizes),
        "by_role": roles,
        "null_assistant_content": nulls,
        "messages_per_conversation": {
            "min": min(sizes, default=None), "max": max(sizes, default=None),
            "mean": mean(sizes) if sizes else None,
        },
        "by_channel": Counter(c.channel for c in conversations),
        "by_bot_version": Counter(c.bot_version for c in conversations),
        "by_end_reason": Counter(c.end_reason for c in conversations),
        "earliest_start": min(starts).isoformat() if starts else None,
        "latest_start": max(starts).isoformat() if starts else None,
        "tool_calls": calls.total(),
        "calls_by_tool": calls,
        "tool_results": results.total(),
        "results_by_tool": results,
        "explicit_errors": errors.total(),
        "errors_by_tool": errors,
        "no_explicit_error": results.total() - errors.total(),
        "missing_results": counts["missing_result"],
        "error_codes": codes,
        "issue_counts": counts,
        "trace_issues": [i for i in data.issues if i["severity"] == "warning"],
    }

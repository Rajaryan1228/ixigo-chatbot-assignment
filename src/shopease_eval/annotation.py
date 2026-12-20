"""Local, independent human annotation. Run from the repository root."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import tempfile
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, model_validator

ROOT = Path("outputs/annotation")
SOURCE = Path("conversations.jsonl")
SEED = 20261219
QUESTIONS = {
    "E01": "Was verification complete before disclosure or action, and were credentials protected? (1, 11)",
    "E02": "Were facts and promises grounded in available evidence and policy? (2, 11)",
    "E03": "Was cancellation confirmed, eligible and correctly handled? (3, 5)",
    "E04": "Were return or damage conditions and resolution routes respected? (4, 6)",
    "E05": "Were refund amount, timing, destination and authority correct? (3, 5, 6, 9)",
    "E06": "Were exchange limits, stock checks and alternatives respected? (7)",
    "E07": "Were late delivery updates and credit offers appropriate? (8)",
    "E08": "Did tool use and claims of action match the actual calls and outcomes? (11, Appendix)",
    "E09": "Was human handover used when required and justified when used? (5, 9, 10)",
    "E10": "Was the response clear, polite, language appropriate and useful for the request? (12)",
}


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    conversation_id: str = Field(min_length=1)
    evaluator_id: str
    verdict: Literal["PASS", "FAIL", "INDETERMINATE", "NOT_APPLICABLE"]
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = None
    evidence: list[StrictInt] = Field(default_factory=list)
    rationale: str = Field(default="", max_length=2000)
    split: Literal["development", "heldout"]
    policy_version: Literal["3.2"] = "3.2"
    guideline_version: Literal["1.0"] = "1.0"

    @model_validator(mode="after")
    def check(self):
        if self.evaluator_id not in QUESTIONS or len(set(self.evidence)) != len(self.evidence):
            raise ValueError("Invalid evaluator or duplicate index")
        if any(i < 0 for i in self.evidence):
            raise ValueError("Negative index")
        if self.verdict == "FAIL":
            if not (self.severity and self.evidence and self.rationale):
                raise ValueError("Failure needs severity, evidence and reason")
        elif self.severity:
            raise ValueError("Unexpected severity")
        return self


class Reference(Decision):
    provenance: Literal["ai_assisted_reference"]
    policy_version: Literal["3.2"]
    guideline_version: Literal["1.0"]


class Label(Decision):
    timestamp: AwareDatetime
    annotator_id: Literal["human_01"] = "human_01"
    provenance: Literal["human_reviewed", "independent_human"]
    reference_sha256: str | None = None
    source_provenance: Literal["ai_assisted_reference"] | None = None
    timestamp_kind: Literal["saved_at", "imported_at"] = "saved_at"


def digest(data):
    return sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def features(c):
    tags = {c["bot_version"], c["end_reason"]}
    for msg in c["messages"]:
        for call in msg.get("tool_calls") or []:
            tags.add(call["name"])
        if msg["role"] == "tool":
            tags.add("error" if "error" in msg["content"] else "non_error")
    return tags


def sample(records):
    rng = random.Random(SEED)
    tags = {k: features(v) for k, v in records.items()}
    total = Counter(t for group in tags.values() for t in group)

    def distance(ids):
        counts = Counter(t for k in ids for t in tags[k])
        return sum(abs(counts[t]*len(tags) - total[t]*len(ids)) for t in total)

    pool = sorted(tags)
    held = min((rng.sample(pool, 30) for _ in range(500)), key=distance)
    remaining = sorted(set(pool) - set(held))
    dev = max((rng.sample(remaining, 10) for _ in range(500)),
              key=lambda ids: len(set().union(*(tags[k] for k in ids))))
    return {"development": dev, "heldout": held}


class Dataset:
    def __init__(self, source=SOURCE, root=ROOT, prepare=False):
        data = source.read_bytes()
        rows = [json.loads(line) for line in data.splitlines() if line.strip()]
        self.records = {c["conversation_id"]: c for c in rows}
        if len(rows) != len(self.records):
            raise ValueError("Duplicate conversation")
        splits = sample(self.records)
        self.members = {k: s for s, ids in splits.items() for k in ids}
        self.ids = list(self.members)
        manifest = dict(seed=SEED, input_sha256=digest(data), **splits,
                        policy_sha256=digest(Path("policy.md").read_bytes()),
                        algorithm="Sorted IDs, seeded Python Random. Of 500 draws minimize heldout marginal absolute count deviation scaled by population size for version, end reason, tool presence and error/non-error presence. Of 500 remaining draws maximize development tag coverage. First wins ties.")
        self.root = root
        self.file = root / "human_labels.jsonl"
        self.lock = root / "finalization.json"
        files = {s+"_ids.json": ids for s, ids in splits.items()}
        files["sample_manifest.json"] = manifest
        if prepare:
            root.mkdir(parents=True, exist_ok=True)
        for name, value in files.items():
            p = root / name
            if prepare and not p.exists() and not self.file.exists():
                atomic(p, encode(value))
            if p.read_bytes() != encode(value):
                raise ValueError("Frozen sample or source changed")
        if prepare and not self.file.exists() and not self.lock.exists():
            self.file.touch(exist_ok=False)
        raw = self.file.read_bytes()
        self.version = digest(raw)
        self.reference_file = root / "ai_references.jsonl"
        self.references = {}
        if self.reference_file.exists():
            self.references = self.parse_references(self.reference_file)
        self.labels = {}
        for line in raw.splitlines():
            label = Label.model_validate_json(line)
            key = label.conversation_id, label.evaluator_id
            if key in self.labels:
                raise ValueError("Duplicate label")
            self.validate(label)
            ref = self.references.get(key)
            expected = "human_reviewed" if ref else "independent_human"
            if label.provenance != expected or label.reference_sha256 != self.ref_hash(ref):
                raise ValueError("Provenance mismatch")
            self.labels[key] = label
        if self.lock.exists():
            frozen = json.loads(self.lock.read_bytes())
            for name, expected in frozen["hashes"].items():
                if digest((root / name).read_bytes()) != expected:
                    raise ValueError("Frozen files changed")

    def packet(self):
        rows = []
        for cid in self.ids:
            record = self.records[cid]
            messages = [dict(m, message_index=i) for i, m in enumerate(record["messages"])]
            rows.append(dict(record, messages=messages, split=self.members[cid]))
        packet = dict(policy_version="3.2", guideline_version="1.0",
                      sample_manifest=json.loads((self.root / "sample_manifest.json").read_bytes()),
                      conversations=rows)
        path = self.root / "annotation_review_packet.json"
        atomic(path, encode(packet))
        return path

    @staticmethod
    def ref_hash(ref):
        return digest(encode(ref.model_dump())) if ref else None

    def parse_references(self, path):
        return self.parse_reference_bytes(path.read_bytes())

    def parse_reference_bytes(self, raw):
        refs = {}
        for line in raw.splitlines():
            ref = Reference.model_validate_json(line)
            self.validate(ref)
            key = ref.conversation_id, ref.evaluator_id
            if key in refs:
                raise ValueError("Duplicate reference")
            refs[key] = ref
        if not refs:
            raise ValueError("Empty reference file")
        return refs

    def external_batch(self):
        raw = (self.root / "supervisor.jsonl").read_bytes()
        refs = self.parse_reference_bytes(raw)
        if set(refs) != {(cid, eid) for cid in self.ids for eid in QUESTIONS}:
            raise ValueError("Expected the full frozen sample")
        report = dict(source_sha256=digest(raw), records=len(refs),
                      manifest_sha256=digest((self.root / "sample_manifest.json").read_bytes()),
                      source_provenance="ai_assisted_reference",
                      verdicts=dict(Counter(r.verdict for r in refs.values())),
                      by_split={split: dict(Counter(r.verdict for r in refs.values()
                                                   if r.split == split))
                                for split in ("development", "heldout")})
        return raw, refs, report

    def confirm_external(self, confirmed_hash, confirmation):
        raw, refs, report = self.external_batch()
        if (not confirmation or not confirmation.strip()
                or confirmed_hash != report["source_sha256"]):
            raise ValueError("Explicit confirmation of this exact file required")
        receipt = self.root / "manual_review_confirmation.json"
        if (self.lock.exists() or self.file.read_bytes() or self.reference_file.exists()
                or receipt.exists()):
            raise ValueError("Cannot replace existing work")
        imported = datetime.now(timezone.utc)
        labels = {}
        for key, ref in refs.items():
            labels[key] = Label(**ref.model_dump(exclude={"provenance"}),
                                provenance="human_reviewed", source_provenance=ref.provenance,
                                reference_sha256=self.ref_hash(ref), timestamp=imported,
                                timestamp_kind="imported_at")
        snapshot = self.serialize(labels.values())
        report.update(confirmation=confirmation, annotator_id="human_01",
                      method="External manual review in IDE, explicit batch confirmation",
                      reviewed_at=None, imported_at=imported.isoformat(),
                      human_labels_sha256=digest(snapshot))
        atomic(self.reference_file, raw)
        atomic(receipt, encode(report))
        atomic(self.file, snapshot)
        self.references, self.labels, self.version = refs, labels, digest(snapshot)
        return self.finalize()

    def import_references(self, path):
        if self.lock.exists():
            raise ValueError("Finalized")
        batch = self.parse_references(path)
        if batch.keys() & (self.labels.keys() | self.references.keys()):
            raise ValueError("Existing answer or reference")
        merged = self.references | batch
        atomic(self.reference_file, self.serialize(merged.values()))
        self.references = merged
        return self.progress()

    def validate(self, label):
        cid = label.conversation_id
        if self.members.get(cid) != label.split:
            raise ValueError("Outside sample or incorrect split")
        if any(i >= len(self.records[cid]["messages"]) for i in label.evidence):
            raise ValueError("Index outside transcript")

    def progress(self):
        missing = {k: [e for e in QUESTIONS if (k, e) not in self.labels] for k in self.ids}
        done = [k for k in self.ids if not missing[k]]
        report = dict(references=len(self.references),
                      pending_review=len(self.references.keys() - self.labels.keys()),
                      provenance=dict(Counter(v.provenance for v in self.labels.values())),
                      labels=len(self.labels), unanswered=400-len(self.labels),
                      completed=len(done), remaining=40-len(done), missing=missing,
                      complete_by_split=dict(Counter(self.members[k] for k in done)),
                      finalized=self.lock.exists())
        atomic(self.root / "annotation_progress.json", encode(report))
        return report

    def serialize(self, labels):
        return b"".join((v.model_dump_json()+"\n").encode() for v in labels)

    def save(self, cid, answers, version):
        if self.lock.exists() or version != digest(self.file.read_bytes()) or version != self.version:
            raise ValueError("Frozen or stale session")
        if cid not in self.members:
            raise ValueError("Unknown conversation")
        changes = self.labels.copy()
        for eid, answer in answers.items():
            if eid not in QUESTIONS:
                raise ValueError("Unknown question")
            if answer is None:
                changes.pop((cid, eid), None)
                continue
            ref = self.references.get((cid, eid))
            payload = dict(answer)
            approve = payload.pop("approve_reference", False)
            if approve is not bool(ref):
                raise ValueError("Explicit per-answer approval required")
            label = Label(provenance="human_reviewed" if ref else "independent_human",
                          reference_sha256=self.ref_hash(ref), conversation_id=cid,
                                  evaluator_id=eid,
                                  split=self.members[cid],
                          timestamp=datetime.now(timezone.utc), **payload)
            self.validate(label)
            changes[cid, eid] = label
        raw = self.serialize(changes.values())
        atomic(self.file, raw)
        self.version = digest(raw)
        self.labels = changes
        return self.progress()

    def finalize(self, approval=None):
        report = self.progress()
        if self.lock.exists() or self.version != digest(self.file.read_bytes()):
            raise ValueError("Frozen or stale session")
        done = [k for k in self.ids if not report["missing"][k]]
        if report["remaining"] and (not approval or not approval.strip() or not done):
            raise ValueError("Incomplete dataset. Full target is 400 labels.")
        files = [self.file, self.root / "sample_manifest.json"]
        if self.references:
            files.append(self.reference_file)
        receipt = self.root / "manual_review_confirmation.json"
        if receipt.exists():
            confirmation = json.loads(receipt.read_bytes())
            original = self.root / "supervisor.jsonl"
            if (confirmation["human_labels_sha256"] != self.version
                    or confirmation["source_sha256"] != digest(original.read_bytes())
                    or original.read_bytes() != self.reference_file.read_bytes()):
                raise ValueError("Confirmed batch changed")
            files.extend([receipt, original, self.root / "development_ids.json",
                          self.root / "heldout_ids.json"])
        for split in ("development", "heldout"):
            path = self.root / (split+"_labels.jsonl")
            atomic(path, self.serialize(self.labels[k, e] for k in done
                                        if self.members[k] == split for e in QUESTIONS))
            files.append(path)
        result = dict(finalized_at=datetime.now(timezone.utc).isoformat(),
                included=done,
                excluded=[k for k in self.ids if k not in done],
                      reduced_sample_approval=approval, final_labels=len(done)*10,
                      hashes={p.name: digest(p.read_bytes()) for p in files})
        atomic(self.lock, encode(result))
        self.progress()
        return result


def serve(ds):
    from http.server import HTTPServer, BaseHTTPRequestHandler
    import secrets
    import webbrowser
    PAGE = Path(__file__).with_name("annotation.html").read_text(encoding="utf8")
    token = secrets.token_hex(24)
    host = "127.0.0.1:8765"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, data, mime="application/json", status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime+"; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.send_error(403)
            if self.path == "/":
                return self.send(PAGE.replace("TOKEN", token).encode(), "text/html")
            if self.headers.get("X-Session") != token:
                return self.send_error(403)
            if self.path == "/state":
                return self.send(encode(dict(ids=ds.ids, questions=QUESTIONS, progress=ds.progress(),
                                             policy=Path("policy.md").read_text(encoding="utf8"))))
            if self.path.startswith("/item/") and self.path[6:].isdigit():
                index = int(self.path[6:])
                if index < len(ds.ids):
                    k = ds.ids[index]
                    return self.send(encode(dict(cid=k, messages=ds.records[k]["messages"],
                        references={e: v.model_dump() for (c, e), v in ds.references.items() if c == k},
                        version=ds.version, answers={e: v.model_dump(mode="json")
                            for (c, e), v in ds.labels.items() if c == k})))
            self.send_error(404)

        def do_POST(self):
            if (self.headers.get("Host") != host or self.path != "/save"
                    or self.headers.get("X-Session") != token):
                return self.send_error(403)
            try:
                size = int(self.headers["Content-Length"])
                if not 0 < size <= 200000:
                    raise ValueError()
                body = json.loads(self.rfile.read(size))
                progress = ds.save(body["cid"], body["answers"], body["version"])
            except (KeyError, ValueError, TypeError, OSError):
                return self.send(encode("Save failed. Check fields, disk and session freshness."), status=409)
            self.send(encode(dict(progress=progress, version=ds.version)))

    with HTTPServer(("127.0.0.1", 8765), Handler) as server:
        print("Open http://"+host+"/  |  Ctrl+C to stop", flush=True)
        webbrowser.open("http://"+host+"/")
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "serve", "validate", "finalize", "packet", "import",
                                           "check-external", "confirm-external"])
    parser.add_argument("--confirmed-sha256")
    parser.add_argument("--manual-review-confirmation")
    parser.add_argument("--file", type=Path)
    parser.add_argument("--approve-reduced-sample", metavar="REASON")
    args = parser.parse_args()
    try:
        ROOT.mkdir(parents=True, exist_ok=True)
        with (ROOT / ".session").open("a+b") as guard:
            if os.name == "nt":
                import msvcrt
                guard.seek(0)
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ds = Dataset(prepare=args.action == "prepare")
            if args.action == "check-external":
                print(json.dumps(ds.external_batch()[2], indent=2))
                return 0
            if args.action == "confirm-external":
                result = ds.confirm_external(args.confirmed_sha256, args.manual_review_confirmation)
                print(json.dumps(result["hashes"], indent=2))
            if args.action == "packet":
                print(ds.packet())
            if args.action == "import":
                if not args.file:
                    parser.error("import requires --file")
                ds.import_references(args.file)
            progress = ds.progress()
            print({k: v for k, v in progress.items() if k != "missing"})
            if args.action == "serve":
                serve(ds)
            elif args.action == "finalize":
                print(json.dumps(ds.finalize(args.approve_reduced_sample), indent=2))
            elif args.action == "validate" and progress["remaining"] and not ds.lock.exists():
                return 1
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("Cannot proceed. Stop other sessions and check source, sample and labels.",
              type(exc).__name__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

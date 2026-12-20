"""All test annotations are synthetic, isolated under pytest temporary roots."""
import json
from pathlib import Path

import pytest

from shopease_eval.annotation import Dataset, QUESTIONS, digest, sample


@pytest.fixture
def ds(tmp_path):
    source = tmp_path / "synthetic.jsonl"
    rows = [dict(conversation_id=f"demo-{i}", bot_version=str(i%2), end_reason="user_left",
                 messages=[dict(role="user", content="Example", ts="12:00")]) for i in range(52)]
    source.write_text("".join(json.dumps(row)+"\n" for row in rows))
    return Dataset(source, tmp_path / "labels", True)


def reopen(ds):
    return Dataset(ds.root.parent / "synthetic.jsonl", ds.root)


FAIL = dict(verdict="FAIL", severity="HIGH", evidence=[0], rationale="Synthetic test")
ANSWER = dict(verdict="INDETERMINATE")


def test_sampling(ds):
    a = sample(ds.records)
    assert a == sample(dict(reversed(list(ds.records.items()))))
    assert len(set(a["development"])) == 10 and len(set(a["heldout"])) == 30
    assert set(a["development"]).isdisjoint(a["heldout"])


def test_edit_resume(ds):
    cid = ds.ids[0]
    old = ds.version
    ds.save(cid, {"E01": FAIL}, old)
    fresh = reopen(ds)
    assert fresh.labels[cid, "E01"].evidence == [0]
    with pytest.raises(ValueError):
        fresh.save(cid, {"E01": ANSWER}, old)
    fresh.save(cid, {"E01": ANSWER}, fresh.version)
    assert len(reopen(fresh).labels) == 1
    fresh.save(cid, {"E01": None}, fresh.version)
    assert not reopen(fresh).labels


@pytest.mark.parametrize("change", [dict(evidence=[1]), dict(evidence=[-1]), dict(evidence=[True]),
    dict(evidence=[0, 0]), dict(evidence=[]), dict(severity=None), dict(rationale=" "),
    dict(verdict="UNKNOWN"), dict(verdict="PASS")])
def test_invalid_batch(ds, change):
    with pytest.raises(ValueError):
        ds.save(ds.ids[0], {"E01": ANSWER, "E02": FAIL | change}, ds.version)
    assert not ds.file.read_bytes()


@pytest.mark.parametrize("change", [None, dict(split="heldout"), dict(evaluator_id="E11"),
                                     dict(conversation_id="outside")])
def test_reject_corruption(ds, change):
    ds.save(ds.ids[0], {"E01": FAIL}, ds.version)
    line = ds.file.read_bytes()
    ds.file.write_bytes(line*2 if change is None else json.dumps(json.loads(line)|change).encode())
    with pytest.raises(ValueError):
        reopen(ds)


def test_incomplete_and_explicit_reduction(ds):
    ds.save(ds.ids[0], dict.fromkeys(QUESTIONS, ANSWER), ds.version)
    ds.save(ds.ids[1], {"E01": ANSWER}, ds.version)
    assert ds.progress()["unanswered"] == 389
    with pytest.raises(ValueError):
        ds.finalize()
    assert not ds.lock.exists()
    assert ds.finalize("Synthetic reduced sample test")["final_labels"] == 10
    assert not (ds.root / "heldout_labels.jsonl").read_bytes()


def test_full_freeze(ds):
    for k in ds.ids:
        ds.save(k, dict.fromkeys(QUESTIONS, ANSWER), ds.version)
    assert ds.progress()["completed"] == 40
    result = ds.finalize()
    assert result["final_labels"] == 400
    for split, count in [("development", 100), ("heldout", 300)]:
        rows = (ds.root / (split+"_labels.jsonl")).read_bytes().splitlines()
        assert len(rows) == count and all(json.loads(r)["split"] == split for r in rows)
    with pytest.raises(ValueError):
        reopen(ds).save(ds.ids[0], {"E01": FAIL}, ds.version)
    ds.file.write_bytes(b"")
    with pytest.raises(ValueError):
        reopen(ds)


def test_source_unchanged(ds):
    source = ds.root.parent / "synthetic.jsonl"
    before = digest(source.read_bytes())
    ds.save(ds.ids[0], {"E01": FAIL}, ds.version)
    assert digest(source.read_bytes()) == before
    source.write_bytes(source.read_bytes()+b"\n")
    with pytest.raises(ValueError):
        reopen(ds)

def synthetic_import(ds, **override):
    path = ds.root.parent / "external.jsonl"
    payload = dict(conversation_id=ds.ids[0], evaluator_id="E01", split="development",
                   policy_version="3.2", guideline_version="1.0",
                   provenance="ai_assisted_reference", **ANSWER)
    path.write_text(json.dumps(payload | override)+"\n")
    return path


def test_reference_approval_and_edit(ds):
    path = synthetic_import(ds)
    assert ds.import_references(path)["pending_review"] == 1
    assert not ds.file.read_bytes()
    ds = reopen(ds)
    cid = ds.ids[0]
    with pytest.raises(ValueError):
        ds.save(cid, {"E01": ANSWER}, ds.version)
    ds.save(cid, {"E01": FAIL | dict(approve_reference=True), "E02": ANSWER}, ds.version)
    ds = reopen(ds)
    assert ds.labels[cid, "E01"].provenance == "human_reviewed"
    assert ds.labels[cid, "E02"].provenance == "independent_human"
    assert ds.references[cid, "E01"].verdict != ds.labels[cid, "E01"].verdict
    assert ds.progress()["pending_review"] == 0
    ds.save(cid, {"E01": None}, ds.version)
    assert ds.progress()["pending_review"] == 1
    with pytest.raises(ValueError):
        ds.import_references(path)


@pytest.mark.parametrize("bad", [dict(provenance="human_reviewed"), dict(split="heldout"),
    dict(policy_version="2"), dict(evidence=[5]), dict(provenance="independent_human")])
def test_bad_import(ds, bad):
    with pytest.raises(ValueError):
        ds.import_references(synthetic_import(ds, **bad))
    assert not ds.reference_file.exists()


def test_duplicate_and_existing_import(ds):
    path = synthetic_import(ds)
    path.write_bytes(path.read_bytes()*2)
    with pytest.raises(ValueError):
        ds.import_references(path)
    ds.save(ds.ids[0], {"E01": ANSWER}, ds.version)
    with pytest.raises(ValueError):
        ds.import_references(synthetic_import(ds))


def test_review_packet(ds):
    packet = json.loads(ds.packet().read_bytes())
    assert len(packet["conversations"]) == 40
    for c in packet["conversations"]:
        assert c.pop("split") == ds.members[c["conversation_id"]]
        for i, m in enumerate(c["messages"]):
            assert m.pop("message_index") == i
        assert c == ds.records[c["conversation_id"]]


def external_fixture(ds):
    records = [dict(conversation_id=cid, evaluator_id=eid, split=ds.members[cid],
                    policy_version="3.2", guideline_version="1.0",
                    provenance="ai_assisted_reference", **ANSWER)
               for cid in ds.ids for eid in QUESTIONS]
    path = ds.root / "supervisor.jsonl"
    path.write_bytes(b"".join(json.dumps(r).encode()+b"\n" for r in records))
    return path


def test_external_confirmation_required(ds):
    path = external_fixture(ds)
    original = digest(path.read_bytes())
    for value, confirmation in [(original, ""), (None, "Confirmed"), ("wrong", "Confirmed")]:
        with pytest.raises(ValueError):
            ds.confirm_external(value, confirmation)
    path.write_bytes(path.read_bytes().replace(b"INDETERMINATE", b"PASS", 1))
    with pytest.raises(ValueError):
        ds.confirm_external(original, "Confirmed")
    path.write_bytes(path.read_bytes().splitlines()[0])
    with pytest.raises(ValueError):
        ds.confirm_external(digest(path.read_bytes()), "Confirmed")
    assert not ds.file.read_bytes() and not ds.reference_file.exists()


def test_confirm_external_freeze(ds):
    path = external_fixture(ds)
    raw = path.read_bytes()
    result = ds.confirm_external(digest(raw), "Synthetic confirmation")
    assert result["final_labels"] == 400 and ds.reference_file.read_bytes() == raw
    assert json.loads((ds.root / "manual_review_confirmation.json").read_bytes())["reviewed_at"] is None
    frozen = reopen(ds)
    assert frozen.progress()["provenance"] == {"human_reviewed": 400}
    for key, row in frozen.labels.items():
        assert row.source_provenance == "ai_assisted_reference"
        assert row.timestamp_kind == "imported_at"
        assert row.reference_sha256 == ds.ref_hash(ds.references[key])
    with pytest.raises(ValueError):
        frozen.confirm_external(digest(raw), "Synthetic confirmation")
    path.write_bytes(raw+b" ")
    with pytest.raises(ValueError):
        reopen(ds)


def test_external_preserves_existing_labels(ds):
    path = external_fixture(ds)
    ds.save(ds.ids[0], {"E01": ANSWER}, ds.version)
    before = ds.file.read_bytes()
    with pytest.raises(ValueError):
        ds.confirm_external(digest(path.read_bytes()), "Synthetic confirmation")
    assert ds.file.read_bytes() == before

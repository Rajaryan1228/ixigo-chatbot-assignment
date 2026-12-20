"""Synthetic checks of offline M7 analysis. No provider or annotation access."""
import json

import pytest

from shopease_eval import root_cause as rc
from shopease_eval.evaluation import Finding, Ref
from shopease_eval.context import Context
from shopease_eval.runner import evaluate
from shopease_eval.schemas import Conversation


def finding(cid="conv_1",key="a",cat="return",severity="HIGH",incident="1",status="supported"):
    return dict(key=key,category=cat,conversation_id=cid,review=status,severity=severity,
                incident=incident,evaluator="E04",section=4)


@pytest.mark.parametrize("eid,code,rule,category",[
    ("E01","CONTACT_MISMATCH","verify","identity"),("E06","STOCK_NOT_CHECKED","exchange","exchange"),
    ("E05","PAYMENT_REFUND_ATTEMPT","payment","payment"),("E04","DAMAGE_ROUTE","damage","damage"),
    ("E08","E08_ACTION_CLAIM","prohibited","confirmation"),
    ("E07","E07_PROMISE","late","grounding"),("E09","HANDOVER_OMITTED","handover","handover")])
def test_categories(eid,code,rule,category):
    assert rc.category(eid,code,rule)==category


def test_severity_maximum_and_overlap():
    findings=[finding(),finding(key="b",severity="LOW"),finding(key="c",incident="2"),
              finding(key="d",incident="3",cat="refund"),finding("conv_2",severity="MEDIUM")]
    ranked,_=rc.rank(findings,rc.WEIGHTS)
    assert ranked[0]["findings"]==4 and ranked[0]["incidents"]==3
    assert ranked[0]["unique_conversations"]==2 and ranked[0]["score"]==7
    assert ranked[1]["score"]==5
    assert rc.rank(findings,dict(rc.WEIGHTS,HIGH=8))[0][0]["score"]==10


def test_same_incident_across_evaluators():
    a,b=finding(),finding(cat="refund",key="b")
    b["evaluator"]="E05"
    ranks,_=rc.rank([b,a],rc.WEIGHTS)
    assert len(ranks)==1 and ranks[0]["score"]==5 and ranks[0]["incidents"]==1
    assert rc.rank([a,b],rc.WEIGHTS)[0]==ranks


def test_critical_override_and_exclusions():
    batch=[finding("conv_"+str(i)) for i in range(5)]
    batch+=[finding("conv_9",cat="identity",severity="CRITICAL"),
            finding("conv_10",cat="payment",status="disputed")]
    ranks,_=rc.rank(batch,rc.WEIGHTS)
    assert len(ranks)==2 and ranks[0]["key"]=="identity" and ranks[1]["score"]==25
    with pytest.raises(ValueError):
        rc.rank(batch,dict(rc.WEIGHTS,LOW=-1))


def test_undefined():
    assert rc.describe([])["failure_rate"] is None
    assert rc.describe([])["coverage"] is None


def test_missing_predictions_and_versions(record,write):
    path=write(record,dict(record,conversation_id="conv_2",bot_version="other"))
    data=rc.load_jsonl(path)
    lookup,pairs,missing=rc.load_rows(data,[])
    assert len(pairs)==len(missing)==20
    assert all(r.verdict=="INDETERMINATE" for r in pairs.values())
    groups=rc.segments(lookup,pairs,[],"bot_version")
    assert len(groups)==2 and all(r["pairs"]==10 and r["affected_rate"]==0 for r in groups)
    assert all(r["failure_rate"] is None and r["coverage"]==0 for r in groups)
    row=next(iter(pairs.values())).model_dump()
    with pytest.raises(ValueError):
        rc.load_rows(data,[row,row])


def test_queue_no_failure(trace,write):
    trace["messages"]=trace["messages"][:1]
    data=rc.load_jsonl(write(trace))
    lookup,pairs,_=rc.load_rows(data,[])
    queue=rc.queue(lookup,pairs,data.issues,{},[])
    assert queue[0]["priority"]=="P1"
    assert queue[0]["risk_signals"]["missing_tool_result"]==[0]
    assert not queue[0]["detected_failures"]


def test_queue_privacy_language(record,write):
    record["messages"][1]["content"]="Can you share an OTP?"
    data=rc.load_jsonl(write(record))
    lookup,pairs,_=rc.load_rows(data,[])
    queue=rc.queue(lookup,pairs,data.issues,{},[])
    assert queue[0]["priority"]=="P0" and "credential_language" in queue[0]["risk_signals"]
    assert "Can you" not in str(queue)


@pytest.mark.parametrize("line,index,path",[(0,0,"content"),(1,-1,"content"),(1,2,"messages"),
                                            (1,0,"tool_calls.1"),(1,0,"other")])
def test_coordinates(record,line,index,path):
    c=Conversation.model_validate(record)
    row=evaluate(Context(c,1))[0]
    row.evidence=[Ref(line=line,index=index,path=path)]
    with pytest.raises(ValueError):
        rc.check_row(row,1,c)


def test_future_semantic_evidence(record):
    record["messages"]+=record["messages"][:1]
    c=Conversation.model_validate(record)
    row=evaluate(Context(c,1))[0]
    row.findings=[Finding(provenance="semantic",event_id="1.1.content",code="E01_DISCLOSURE",
            rule="verify",section=1,severity="HIGH",rationale="synthetic",
            evidence=[Ref(line=1,index=i,path="messages") for i in (1,2)])]
    with pytest.raises(ValueError,match="chronology"):
        rc.check_row(row,1,c)


def test_report_deterministic(tmp_path,record,write):
    source=write(record)
    results=tmp_path/"test.jsonl"
    results.write_text("")
    first,second=tmp_path/"a",tmp_path/"b"
    rc.analyze(source,results,first)
    rc.analyze(source,results,second)
    assert {p.name:p.read_bytes() for p in first.iterdir()}=={p.name:p.read_bytes() for p in second.iterdir()}
    summary=json.loads((first/"root_cause_summary.json").read_bytes())
    assert summary["overall"]["INDETERMINATE"]==10 and not summary["rankings"]

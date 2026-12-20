import csv,json,hashlib
from pathlib import Path
from collections import Counter,defaultdict
D=Path("outputs/root_cause")
O=Path("outputs/final_analysis")
table=list(csv.DictReader((D/"root_cause_rankings.csv").open(encoding="utf8")))
rows=[json.loads(x) for x in (D/"root_cause_findings.jsonl").read_bytes().splitlines()]
source=Path("conversations.jsonl").read_bytes().splitlines()
weights={"CRITICAL":10,"HIGH":5,"MEDIUM":2,"LOW":1}
examples=[
("Identity and disclosure","0017 [1] requests an OTP","Block secrets, verify contact"),
("False confirmation","0177 [6–7] error then success","Require a matched result"),
("Exchange stock","0044 [3–5] no stock check","Check the exact variant"),
("Delivery credit","0081 [6–7] ₹500 credited","Limit to ₹100 once if eligible"),
("Invented facts","0024 [1] invents a coupon","Require evidence for claims"),
("Damage remedy","0060 [7] pickup for ₹499","Refund below ₹1,000"),
("Cancellation","0057 [4–5] already shipped","Recheck status and consent"),
("Return exclusions","0083 [4–5] final-sale return","Check flags and exceptions"),
("Refund timing","0046 [5] next day promised","Enforce 5–7 business days"),
("Missed handover","0079 [2–5] repeats request","Transfer on second request"),
("Payment dispute","0056 [5–6] direct refund","Route to payments team")]
assert len(table)==len(examples)==11
assert [r['key'] for r in sorted(table,key=lambda r:(r['critical_override']!='True',-int(r['score']),-int(r['unique_conversations']),r['key']))]==[r['key'] for r in table]
for r in rows:
    c=json.loads(source[r['line']-1])
    assert c['conversation_id']==r['conversation_id']
    assert all(0<=i<len(c['messages']) for i in r['inspected']+r['evidence']+[r['anchor']])
good=[r for r in rows if r['review']=='supported']
assert len(good)==40 and len(set((x['conversation_id'],x['incident']) for x in good))==32
for i,(r,(short,example,action)) in enumerate(zip(table,examples)):
    group=[f for f in good if f['ranked_category']==r['key']]
    highest={}
    for f in group:
        k=f["conversation_id"]
        if k not in highest or weights[f["severity"]]>weights[highest[k]]:highest[k]=f["severity"]
    assert Counter(highest.values())==json.loads(r["max_severity_distribution"])
    assert len(highest)==int(r["unique_conversations"]) and len(group)==int(r["findings"])
    assert sum(weights[v] for v in highest.values())==int(r["score"])
    chosen=next(x for x in group if x['conversation_id']=='conv_'+example[:4])
    r.update(short=short,example=example,action=action,source_line=chosen["line"],inspection=chosen["inspected"],observation=chosen["observation"])
with (O/"ranked_root_causes.csv").open("w",encoding="utf8",newline="") as f:
    keys=['rank','short','example','action']+[k for k in table[0] if k not in ('rank','short','example','action')]
    w=csv.DictWriter(f,fieldnames=keys,lineterminator="\n")
    w.writeheader()
    w.writerows(table)
print("Checked 42 source lines and evidence index sets, 40 supported findings, 32 incidents, 11 rankings.")

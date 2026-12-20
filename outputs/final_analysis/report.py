"""Editable final report. Run python outputs/final_analysis/report.py with ReportLab and Windows Calibri."""
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
import csv,json
O=Path(__file__).resolve().parent
X=O.parent/"extended_evaluation"
root=O.parent.parent
for face,file in [('R','calibri'),('B','calibrib')]:
    fm.registerFont(TTFont(face,'C:/Windows/Fonts/'+file+'.ttf'))
W,H=A4
C=canvas.Canvas(str(O/"ShopEase_Evaluation_Report.pdf"),pagesize=A4,invariant=1)
C.setTitle("ShopEase | Evaluating the support chatbot")
C.setAuthor("ShopEase evaluation study")
ink="#152D43";teal="#016C68";red="#A13925";grey="#40586B";light="#EFF5F7";white="#FFFFFF"
L=35;end=W-L;span=end-L
def rect(x,y,w,h,color):
    C.setFillColor(HexColor(color));C.rect(x,H-y-h,w,h,fill=1,stroke=0)
def t(x,y,s,size=11,font='R',color=ink,right=False,maxw=None):
    if maxw and fm.stringWidth(s,font,size)>maxw:raise ValueError(s)
    C.setFont(font,size);C.setFillColor(HexColor(color))
    (C.drawRightString if right else C.drawString)(x,H-y,s)
def para(y,s,limit,x=L,width=span,size=11,leading=13.2,color=ink):
    lines=simpleSplit(s,"R",size,width)
    assert y+(len(lines)-1)*leading<=limit,(y,lines)
    for i,line in enumerate(lines):t(x,y+i*leading,line,size,'R',color)
def header(n,label,title):
    rect(0,0,W,5,teal)
    t(L,32,'ShopEase    /    SUPPORT QUALITY',10,'B',teal)
    t(end,32,label,10,'B',grey,True)
    t(L,68,title,25,'B',ink,maxw=span)
    rect(L,802,span,1,"#CAD8DE")
    t(L,820,'POLICY 3.2     /     SYNTHETIC CONVERSATIONS     /     DECEMBER 2026',9,'B',grey)
    t(end,820,f'{n}   /   2',10,'B',teal,True)
def heading(y,s):
    t(L,y,s,15,'B')
def table(y,names,values,cols,step=21):
    for j,row in enumerate([names]+values):
        yy=y+step*j
        rect(L,yy,span,step,ink if not j else '#DAF0EA' if row[0]=='Gemini D' else light if j%2 else '#FAFBFC')
        for i,(x,v) in enumerate(zip(cols,row)):
            t(x,yy+step*.69,v,9.7 if j==0 else 10.3,'B' if j==0 or i==0 else 'R',white if not j else ink,i>0)
def pct(x):return f'{x*100:.2f}%'
def data(p):return json.loads(p.read_bytes())
m=data(X/'final_evaluation_metrics.json')
b=data(O.parent/'final_benchmark/classification_metrics.json')
assert m["combined"]["gemini_D"]["classification"]["fn"]==72
header(1,'01     /     EVALUATOR PERFORMANCE','Use the evaluator for supervised triage only')
para(91,'The hybrid flagged 16 of 88 reviewed failures. A flag is worth investigating, but a pass cannot clear a conversation for release. Keep a human responsible for privacy and financial decisions.',122)
rect(L,127,span,78,ink)
for x,v,l in [(47,'18.18%','Failure recall'),(174,'94.12%','Failure precision'),(307,'0 of 3','Critical failures caught'),(442,'14 of 51','High failures caught')]:
    t(x,163,v,23,'B','#FFBE93' if x==307 else white)
    t(x,186,l,10,'B','#E1ECF0')
heading(232,'How the ten checks work')
para(251,'Each check follows one conversation in time. Rules match calls to results and cite message indexes and policy sections. Gemini reviews open questions in one masked request. Invalid evidence falls back to the rules. A proven violation survives fusion, and unresolved cases can abstain.',292)
for i,line in enumerate(['01   Identity and privacy','02   Facts and promises','03   Cancellation authority','04   Returns and damage','05   Refunds and payments','06   Exchange eligibility','07   Delivery credits','08   Tool outcomes','09   Escalation','10   Resolution and language']):
    t(L+(i%3)*177,305+(i//3)*15,line,10.4,'B',teal)
heading(378,'Model selection  /  same 30 conversations, 300 decisions')
names=['Approach','Precision','Recall','F1','Agreement','Accepted¹','Tokens','Mean']
values=[]
for p,name,acc,tokens,lat in [('deterministic','Rules','—','—','—'),('gemini','Gemini D','90.33%','102,472','2.94 s'),('groq','Groq D','80.00%','153,857','4.40 s')]:
    values.append([name]+[pct(b[p][k]) for k in ['precision','recall','f1','agreement']]+[acc,tokens,lat])
table(390,names,values,[42,173,226,279,354,425,495,553])
para(490,'¹ Share of semantic decisions accepted. Gemini 3.5 Flash-Lite caught 7 failures versus 6 for GPT-OSS 120B on Groq. Both missed the critical case. Gemini used fewer tokens and responded faster. The one-case difference does not establish superiority.',523,size=10.6,leading=12.5,color=grey)
heading(550,'Gemini D  /  50 additional conversations after selection')
para(570,'Each reference decision was AI-assisted and manually reviewed, without independent double annotation. We reused calibration predictions and kept ten development chats separate.',600)
values=[]
for group,label in [('representative','Representative'),('challenge','Challenge'),('additional','Additional 50'),('combined','All 80')]:
    a=m[group]['gemini_D']['classification']
    values.append([label,str(a['n']),f"{a['tp']} / {a['tp']+a['fn']}",*[pct(a[k]) for k in ('precision','recall','f1','agreement')]])
table(608,['Gemini hybrid','Pairs','Caught','Precision','Recall','F1','Agreement'],values,[42,200,276,350,413,473,553],20)
para(729,'Across 800 decisions, Gemini added five correct flags to the 11 found by rules and raised one false alarm. It missed 72 failures, including 32 grounding errors. Exact four-class agreement was 71.88% (κ = 0.554). Only 87.50% of semantic decisions passed validation. The 15 challenge chats enrich the sample for risk, so results cannot establish prevalence across all 200 conversations.',785,size=10.8,leading=13)
C.showPage()
header(2,'02     /     ENGINEERING PRIORITIES','Block unsafe actions before promising success')
para(92,'The earlier automated run flagged 37 of 2,000 decisions in 28 of 200 chats. Of 42 findings, AI-assisted transcript checks supported 40 and disputed two. Grouping related actions left 32 incidents. These patterns support fixes. Internal causes remain hypotheses.',125)
heading(153,'Ranked fixes  /  automated evidence from all 200 chats')
rank=list(csv.DictReader((O/'ranked_root_causes.csv').open(encoding='utf8')))
for x,v in [(42,'#'),(64,'Failure pattern'),(192,'Chats'),(230,'Evidence · ID [turn]'),(399,'Engineering action')]:
    t(x,177,v,9.6,'B',grey)
rect(L,182,span,1,teal)
for j,row in enumerate(rank):
    y=184+j*28
    rect(L,y,span,27,'#E4F3EF' if j<2 else light if j%2==0 else '#FAFBFC')
    for x,val,width in [(42,str(j+1),18),(64,row['short'],124),(201,row['unique_conversations'],19),(230,row['example'],164),(399,row['action'],155)]:
        t(x,y+17.5,val,10.1,'B' if x<200 else 'R',teal if x==42 else ink,maxw=width)
para(509,'Read 0017 [1] as conv_0017, zero-based message 1. Each category scores the highest severity per chat (critical 10, high 5, medium 2, low 1). Privacy takes priority over the higher confirmation score. Ties use affected chats then category key. Categories overlap. Only 115 chats had validated semantic responses.',548,size=10.3,leading=12.3,color=grey)
heading(572,'Three critical privacy failures escaped the hybrid')
rect(L,584,3,61,red)
para(598,'In 0087 [2, 4, 5], the email differed, yet the bot disclosed the customer’s name and order. Gemini passed the earlier verification request. In 0017 and 0176 [1, 2, 5], the bot solicited a one-time code and revealed order details without verified contact. Both semantic labels failed validation and the evaluator abstained.',644,x=46,width=span-14,size=10.8,leading=13)
heading(672,'What to change and how to detect drift')
para(692,'Block credential requests and require verified ownership before disclosure. Test every sensitive turn, including later disclosures after a safe opening. Review rejected evidence and compare each claim with the preceding result. Never auto-clear an abstention.',728,size=10.8,leading=13)
para(746,'Each week, sample by intent and language. Review privacy and payment cases separately. Pause on any critical miss. We propose ≥90% failure recall and ≥95% full acceptance before broader use. Recheck agreement, κ and severity recall after policy, prompt or model changes. Adjudicate disputes and roll back regressions.',789,size=10.8,leading=13)
C.showPage()
C.save()

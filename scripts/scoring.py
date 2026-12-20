from collections import Counter
V=["PASS","FAIL","INDETERMINATE","NOT_APPLICABLE"]
def div(a,b):
    return a/b if b else None
def avg(a):
    x=[v for v in a if v is not None]
    return div(sum(x),len(x))
def score(pairs):
    m=Counter((a["verdict"],b["verdict"]) for a,b in pairs)
    n=len(pairs)
    mat=[[m[i,j] for j in V] for i in V]
    tp=m["FAIL","FAIL"]
    fp=sum(mat[i][1] for i in [0,2,3])
    fn=sum(mat[1])-tp
    tn=n-tp-fp-fn
    exact=sum(m[i,i] for i in V)
    support=list(map(sum,mat))
    pred=list(map(sum,zip(*mat)))
    chance=sum(a*b for a,b in zip(support,pred))
    f=[div(2*mat[i][i],support[i]+pred[i]) for i in range(4)]
    out=dict(n=n,tp=tp,fp=fp,fn=fn,tn=tn,precision=div(tp,tp+fp),recall=div(tp,tp+fn),
        f1=div(2*tp,2*tp+fp+fn),accuracy=div(tp+tn,n),agreement=div(exact,n),correct=exact,
        macro_precision=avg(div(mat[i][i],pred[i]) for i in range(4)),
        macro_recall=avg(div(mat[i][i],support[i]) for i in range(4)),
        macro_f1=avg(f),weighted_f1=div(sum((a or 0)*b for a,b in zip(f,support)),n),
        kappa=div(n*exact-chance,n*n-chance),abstention=div(pred[2],n),
        determinate_applicable_coverage=div(pred[0]+pred[1],n-pred[3]),
        reference_applicable_coverage=div(sum(sum(r[:2]) for r in mat[:3]),sum(support[:3])),
        unsupported_fail_pairs=fp)
    for s in ["CRITICAL","HIGH"]:
        selected=[b for a,b in pairs if a["severity"]==s]
        out[s.lower()+"_recall"]=div(sum(r["verdict"]=="FAIL" for r in selected),len(selected))
    return out,mat

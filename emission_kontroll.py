import pandas as pd,numpy as np, emission_test as e
A=pd.read_csv('/tmp/A.csv',parse_dates=['p']); nT=dict(list(e.n.groupby('T')))
def sak(r):
    g=nT[r.t]; g=g[(g.P>r.p)&(g.P<r.p+pd.Timedelta(days=130))]; return bool(e.START.reindex(g.index).any())
A['sak']=[sak(r) for r in A.itertuples()]; I=lambda v:None if pd.isna(v) else int(v)
rr={t:(e.K[t].pct_change(fill_method=None)-e.IR).to_numpy() for t in A.t.unique()}
print('säker start',A.sak.sum())
S=A[A.sak]
print('dag rel. teckningsstart: snitt, median, andel>|25%|')
for o in range(-9,4):
    v=np.array([rr[r.t][int(r.a)+o] for r in S.itertuples() if 0<int(r.a)+o<len(e.D)]); v=v[np.isfinite(v)]; print(o,round(v.mean()*100,1),round(np.median(v)*100,1),round((abs(v)>.25).mean()*100),'fall>25%:',(v<-.25).sum(),'upp:',(v>.25).sum())
for nm,X in[('säker',S),('uppskattad',A[~A.sak&A.a.notna()])]:
    print(nm)
    for d in(5,20,60): e.sam([e.kort(r.t,r.i+1,r.i+1+d,I(r.x)) for r in X.itertuples()],f'dag 1-{d}',X.t.reset_index(drop=True))
    e.sam([e.kort(r.t,r.i+1,int(r.x)-1) if not pd.isna(r.x) else np.nan for r in X.itertuples()],'till före avskilj',X.t.reset_index(drop=True))
    e.sam([e.kort(r.t,int(r.x),r.i+61) if not pd.isna(r.x) else np.nan for r in X.itertuples()],'från avskilj till dag 60',X.t.reset_index(drop=True))
def grov(Y,d):  # neutralisera ALLA dagar > |25| % i fönstret a-7..a+2: strängaste kontrollen
    ut=[]
    for r in Y.itertuples():
        if pd.isna(r.a): ut.append(np.nan); continue
        s=e.K[r.t]; i0,i1=r.i+1,r.i+1+d
        if i1>=len(e.D): ut.append(np.nan); continue
        q=e.IR.to_numpy()[i0+1:i1+1]; x=s.pct_change(fill_method=None).to_numpy()[i0+1:i1+1].copy(); j=np.arange(i0+1,i1+1)
        m=((j>=r.a-7)&(j<=r.a+2)&(abs(x-q)>.2))|(x>4)|(x<-.95)|(j==(r.x if not pd.isna(r.x) else -1)); x=np.where(m,q,x)
        ut.append(-(np.prod(1+x)-np.prod(1+q))-.007-.1*(e.D[i1]-e.D[i0]).days/365)
    return ut
for d in(20,60): e.sam(grov(A,d),f'sträng dag 1-{d}',A.t)
rng=np.random.default_rng(1)
for d in(5,20,60):
    v,b=[],[]
    for t,g in A.groupby('t'):
        ok=np.ones(len(e.D),bool); ok[:30]=False; ok[-d-2:]=False
        for i in g.i: ok[max(0,i-20-d):i+130]=False
        s=e.K[t].notna().to_numpy(); c=np.where(ok&s)[0]
        if len(c): 
            for i in rng.choice(c,min(12,len(c)),replace=False): v.append(e.kort(t,i,i+d)); b.append(t)
    e.sam(v,f'SLUMPDATUM samma bolag {d}',b)
# per år dag1-60
A['k60']=grov(A,60); print(A.groupby(A.p.dt.year).k60.agg(['count','mean','median']).round(3))
A['stor']=A.r0<-.2; print(A.groupby('stor').k60.agg(['count','mean','median']).round(3)); print(A.groupby('main').k60.agg(['count','mean','median']).round(3))
# maximal motgång under vägen (stängning) 60 d
mm=[]
for r in A.itertuples():
    if pd.isna(r.a) or r.i+61>=len(e.D): continue
    x=e.K[r.t].pct_change(fill_method=None).to_numpy()[r.i+2:r.i+62].copy(); q=e.IR.to_numpy()[r.i+2:r.i+62]
    j=np.arange(r.i+2,r.i+62); x=np.where((x>4)|(j==(r.x if not pd.isna(r.x) else -1))|((j>=r.a-7)&(j<=r.a+2)&(abs(x-q)>.2)),q,x); mm.append(np.nanmax(np.cumprod(1+x)-1))
mm=np.array(mm); print('mot sig under vägen: >30 %',round((mm>.3).mean(),2),'>50 %',round((mm>.5).mean(),2),'>100 %',round((mm>1).mean(),2),len(mm))

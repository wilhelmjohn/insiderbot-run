"""Kontroll till trapp_trendtest.py: samma regler på volscreen_ohlc.csv (38 Trappscreen-aktier 2024–2026) med stängningskurser
respektive intradag (köp när lägsta når nivån, sälj när högsta når målet). Intradag är optimistiskt (ordningen inom dagen är okänd),
men en såld nivå köps tillbaka tidigast nästa dag (rättat 2026-12-27)."""
import numpy as np, pandas as pd
o=pd.read_csv('volscreen_ohlc.csv',parse_dates=['Datum']); S=0.03; FEE=0.0015
def run(g,intra,var,MA):
    O,H,L,Cc=g.Open.values,g.High.values,g.Low.values,g.Close.values; ma=MA
    pos=None; cash=0.0
    for i in range(len(Cc)):
        p=Cc[i]; tr=np.isfinite(ma[i]) and p>=ma[i]
        hi=H[i] if intra else p; lo=L[i] if intra else p
        if pos is None:
            if var=='A' or tr: pos=dict(ur=p,u=1.0,lots=[],top=p,s2=0,s3=0,fri=[1,1,1]); cash-=FEE
            continue
        ur=pos['ur']
        if p<=ur*0.65:
            cash+=pos['u']*(p/ur-1)+sum(p/b-1 for b,_ in pos['lots']); pos=None; continue
        k=[]; salda=[]
        for b,l in pos['lots']:
            t=b*(1+S)
            if hi>=t: cash+=(max(t,O[i]) if intra else t)/b-1-2*FEE; salda.append(l)
            else: k.append((b,l))
        pos['lots']=k
        if var=='A' or tr:
            for l in range(3):
                nv=ur*(1-S)**(l+1)
                if pos['fri'][l] and lo<=nv: pos['lots'].append(((min(nv,O[i]) if intra else nv),l)); pos['fri'][l]=0
        for l in salda: pos['fri'][l]=1
        pos['top']=max(pos['top'],hi)
        if not pos['s2'] and hi>=ur*(1+2*S): cash+=0.4*2*S-FEE; pos['u']-=.4; pos['s2']=1
        if pos['s2'] and not pos['s3'] and hi>=ur*(1+3*S): cash+=0.4*3*S-FEE; pos['u']-=.4; pos['s3']=1
        if pos['s3'] and p<=pos['top']*(1-2*S): cash+=pos['u']*(p/ur-1)-FEE; pos['u']=0
        if pos['u']<=1e-9 and not pos['lots']:
            pos=dict(ur=p,u=1.0,lots=[],top=p,s2=0,s3=0,fri=[1,1,1]) if (var=='A' or tr) else None; cash-=FEE if pos else 0
    if pos: cash+=pos['u']*(Cc[-1]/pos['ur']-1)+sum(Cc[-1]/b-1 for b,_ in pos['lots'])
    return cash
k=pd.read_csv('kurser.csv',parse_dates=['Datum']); KC=k.pivot_table(index='Datum',columns='Ticker',values='Stang',aggfunc='last')
out={}
for t,g in o.groupby('Ticker'):
    g=g.sort_values('Datum').dropna(); g=g[g.Datum>='2024-01-01']
    ma=KC[t].rolling(200,min_periods=180).mean().reindex(g.Datum).values if t in KC else np.full(len(g),np.nan)
    out[t]=[run(g,False,'A',ma),run(g,True,'A',ma),run(g,True,'B',ma)]
r=pd.DataFrame(out,index=['A stängning','A intradag','B intradag']).T
yrs=3
print(len(r),'aktier 2024–2026'); print((r.sum()/(4*len(r))/yrs*100).round(1).astype(str)+' %/år')
ix=KC['^OMXSPI'].dropna(); ix=ix[ix.index>='2024-01-01']; print('OMXSPI', f"{((ix.iloc[-1]/ix.iloc[0])**(1/3)-1)*100:+.1f} %/år")

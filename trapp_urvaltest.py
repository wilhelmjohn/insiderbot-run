"""Vilka aktier passar Trappan? Test 2026-12-23. Kör trappan (variant B: paus under 200-dagarssnittet) per aktie och år
2017–2026 och jämför årets resultat med egenskaper som var kända vid årets början (föregående 250 dagar).
  python trapp_urvaltest.py [datamapp]
Egenskaper: dagsrörlighet, effektivitet (|nettorörelse| / summan av |dagsrörelser|; lågt = hackig sidledes kurs),
trend (kurs mot 200-dagarssnittet), 1-årsavkastning, avstånd från årshögsta, omsättning, antal dagar med fall > 5 %.
Resultat i poster per aktie och år (4 poster avsatta per aktie; 0,04 = 1 % av avsatt kapital)."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
src = (Path(__file__).resolve().parent / "trapp_trendtest.py").read_text(encoding="utf-8")
src = src.split("res = {}")[0].replace('start = pd.Timestamp("2016-01-01")', 'start = pd.Timestamp("2016-01-01")')
src = src.replace("(oms >= 20e6) & (rv >= 0.008) & (rv <= 0.025)", "(oms >= 5e6) & (rv >= 0.005) & (rv <= 0.04)")
exec(src)
rows = []
R = C.pct_change()
for t in univ:
    s, _, _ = kor(t, "B")
    yr = s.resample("YE").last(); pnl = yr.diff(); pnl.iloc[0] = yr.iloc[0]
    for y, v in pnl.items():
        if y.year < 2017: continue
        d0 = C.index[C.index.searchsorted(pd.Timestamp(f"{y.year}-01-01")) - 1]
        h = C.loc[:d0, t].dropna().tail(250); r = R.loc[:d0, t].dropna().tail(250)
        if len(h) < 200: continue
        rows.append(dict(t=t, ar=y.year, pnl=v,
            vol=r.abs().median(), eff=abs(h.iloc[-1] / h.iloc[0] - 1) / r.abs().sum(),
            trend=h.iloc[-1] / h.tail(200).mean() - 1, r1=h.iloc[-1] / h.iloc[0] - 1,
            fran_topp=h.iloc[-1] / h.max() - 1, oms=float(oms.loc[d0, t]), krasch=int((r < -0.05).sum())))
D = pd.DataFrame(rows).dropna()
print(f"aktieår: {len(D)}, aktier: {D.t.nunique()}, snitt {D.pnl.mean():+.3f} poster/år ({D.pnl.mean()/4*100:+.1f} % av avsatt)")
namn = dict(vol="dagsrörlighet (median |dagsrörelse|)", eff="effektivitet (låg = hackig sidledes)", trend="kurs mot 200-dagarssnitt",
            r1="avkastning senaste året", fran_topp="avstånd från årshögsta", oms="omsättning", krasch="dagar med fall > 5 % senaste året")
for c in namn:
    D["g"] = pd.qcut(D[c].rank(method="first"), 5, labels=["Q1 lägst", "Q2", "Q3", "Q4", "Q5 högst"])
    g = D.groupby("g", observed=True).agg(n=("pnl", "size"), snitt=("pnl", "mean"), andel=("pnl", lambda v: (v > 0).mean()), lo=(c, "min"), hi=(c, "max"))
    print(f"\n{namn[c]}")
    for k, r in g.iterrows():
        print(f"  {k:9s} {r.lo:9.3g} – {r.hi:9.3g}  n={int(r.n):4d}  {r.snitt/4*100:+6.1f} % av avsatt/år  andel plus {r.andel*100:3.0f} %")
    # stabilitet: Q5-Q1 per år
    dif = D.groupby("ar").apply(lambda x: x[x.g == "Q5 högst"].pnl.mean() - x[x.g == "Q1 lägst"].pnl.mean())
    print(f"  Q5 − Q1 per år (p.e.): " + " ".join(f"{y % 100:02d}:{v/4*100:+.0f}" for y, v in dif.items()))
D.to_csv("/tmp/trapp_urval.csv", index=False)

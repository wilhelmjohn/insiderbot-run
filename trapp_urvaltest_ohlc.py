"""Trappans urvalstest med intradagsfyllnad (ohlc10.csv.gz, Yahoo 2015–2026). Test 2026-12-23.
  python trapp_urvaltest_ohlc.py [datamapp]
Regler som på demokontot: ursprungspost + 3 trapposter på fasta nivåer ursprung × (1 − s)^i, s = 3 %; trappost säljs vid
köpkurs × (1 + s); ursprung 40 % vid 2R, 40 % vid 3R, resten följande stopp topp × (1 − 2s), sedan ny ursprungspost;
katastrofstopp vid 65 % av ursprungskursen. Variant B: inga nya köp när gårdagens stängning ligger under 200-dagarssnittet.
Fyllnad (försiktig): köp när dagens lägsta når nivån med 0,2 % marginal (pris = nivån, eller öppningen om den är lägre);
säljmål när dagens högsta når målet med 0,2 % marginal (pris = målet, eller öppningen om den är högre); en post som köpts
under dagen säljs tidigast nästa dag, och en såld nivå köps tillbaka tidigast nästa dag (rättat 2026-12-27); når samma dag
både en köpnivå och ett säljmål räknas alltså båda bara om de gäller olika poster. Katastrof- och följande stopp på
stängningen. Courtage + halv spread 0,15 % per affär.
Resultat per aktie och år jämförs med egenskaper kända vid årets början (föregående 250 dagar). Resultat i % av avsatt
kapital (4 poster per aktie) per år.
"""
import json, glob, sys
from pathlib import Path
import numpy as np, pandas as pd

MAPP = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
S, FEE, MARG = 0.03, 0.0015, 0.002
O = pd.read_csv(MAPP / "ohlc10.csv.gz", parse_dates=["Datum"])
O = O[O.Ticker.str.endswith(".ST")].sort_values(["Ticker", "Datum"])

def kor(g, var):
    o, h, l, c = (g[x].values for x in ("Open", "High", "Low", "Close"))
    ma = pd.Series(c).rolling(200, min_periods=180).mean().values
    n = len(c); pos = None; cash = 0.0; mtm = np.zeros(n)
    for i in range(1, n):
        trend_ok = var == "A" or (np.isfinite(ma[i - 1]) and c[i - 1] >= ma[i - 1])
        if pos is None:
            if trend_ok and np.isfinite(ma[i - 1]):
                pos = dict(ur=o[i], u=1.0, lots=[], top=o[i], s2=False, s3=False, fri=[True] * 3); cash -= FEE
        if pos is not None:
            ur = pos["ur"]
            # säljmål för trapposter köpta tidigare dagar
            kvar, salda = [], []
            for b, lv, d in pos["lots"]:
                t = b * (1 + S)
                if d < i and h[i] >= t * (1 + MARG):
                    cash += max(t, o[i]) / b - 1 - 2 * FEE; salda.append(lv)
                else: kvar.append((b, lv, d))
            pos["lots"] = kvar
            # köp på lediga nivåer
            if trend_ok:
                for lv in range(3):
                    niv = ur * (1 - S) ** (lv + 1)
                    if pos["fri"][lv] and l[i] <= niv * (1 - MARG):
                        pos["lots"].append((min(niv, o[i]), lv, i)); pos["fri"][lv] = False
            for lv in salda: pos["fri"][lv] = True   # en såld nivå kan köpas tillbaka tidigast nästa dag
            # ursprung 2R / 3R / stopp
            pos["top"] = max(pos["top"], h[i])
            if not pos["s2"] and h[i] >= ur * (1 + 2 * S) * (1 + MARG): cash += 0.4 * (max(ur * (1 + 2 * S), o[i]) / ur - 1) - FEE; pos["u"] -= 0.4; pos["s2"] = True
            if pos["s2"] and not pos["s3"] and h[i] >= ur * (1 + 3 * S) * (1 + MARG): cash += 0.4 * (max(ur * (1 + 3 * S), o[i]) / ur - 1) - FEE; pos["u"] -= 0.4; pos["s3"] = True
            if pos["s3"] and pos["u"] > 1e-9 and c[i] <= pos["top"] * (1 - 2 * S): cash += pos["u"] * (c[i] / ur - 1) - FEE; pos["u"] = 0.0
            if c[i] <= ur * 0.65:
                cash += pos["u"] * (c[i] / ur - 1) + sum(c[i] / b - 1 for b, _, _ in pos["lots"]) - FEE * (1 + len(pos["lots"]))
                pos = None
            elif pos["u"] <= 1e-9 and not pos["lots"]:
                pos = None
        u = 0.0 if pos is None else pos["u"] * (c[i] / pos["ur"] - 1) + sum(c[i] / b - 1 for b, _, _ in pos["lots"])
        mtm[i] = cash + u
    return pd.Series(mtm, index=g.Datum.values)

# blankning vid årets början (BörsAPI, 2020–)
tm = pd.read_csv(MAPP / "ticker_map.csv").dropna(subset=["ISIN"]).drop_duplicates("Ticker").set_index("Ticker").ISIN
B = [x for f in glob.glob(str(MAPP / "borsapi/blankning/*.json")) for x in json.load(open(f))["data"]]
B = pd.DataFrame(B); B["d"] = pd.to_datetime(B.position_date) if len(B) else None
bl_isin = {Path(f).stem for f in glob.glob(str(MAPP / "borsapi/blankning/*.json"))}
def blank(t, d0):
    isin = tm.get(t)
    if isin not in bl_isin: return np.nan
    b = B[(B["isin"] == isin) & (B.d <= d0) & (B.d >= d0 - pd.Timedelta(days=730))].sort_values("d").drop_duplicates("holder_name", keep="last")
    return b.loc[b.percentage > 0.5, "percentage"].sum()   # exakt 0,50 = avslutad (BörsAPI sparar "<0,5" så)

rows, tot = [], {"A": [], "B": []}
for t, g in O.groupby("Ticker"):
    g = g.dropna(subset=["Open", "High", "Low", "Close"]).reset_index(drop=True)
    g = g[(g.Open > 0) & (g.High >= g.Low)].reset_index(drop=True)
    if len(g) < 450: continue
    res = {v: kor(g, v) for v in "AB"}
    for v in "AB": tot[v].append(res[v].rename(t))
    s = res["B"]; yr = s.groupby(pd.DatetimeIndex(s.index).year).last(); pnl = yr.diff()
    cc = g.set_index("Datum").Close; rr = cc.pct_change()
    rng = ((g.High - g.Low) / g.Close.shift()).set_axis(g.Datum)
    oms = (g.Close * g.Volume).set_axis(g.Datum)
    for y, v in pnl.items():
        if y < 2017 or not np.isfinite(v): continue
        d0 = pd.Timestamp(f"{y}-01-01")
        h = cc[cc.index < d0].tail(250); r = rr[rr.index < d0].tail(250)
        if len(h) < 200: continue
        rows.append(dict(t=t, ar=y, pnl=v / 4, vol=r.abs().median(), spann=rng[rng.index < d0].tail(250).median(),
                         eff=abs(h.iloc[-1] / h.iloc[0] - 1) / r.abs().sum(), trend=h.iloc[-1] / h.tail(200).mean() - 1,
                         r1=h.iloc[-1] / h.iloc[0] - 1, oms=oms[oms.index < d0].tail(60).median(), krasch=int((r < -0.05).sum()),
                         blank=blank(t, d0) if y >= 2021 else np.nan))
D = pd.DataFrame(rows)
print(f"aktier {D.t.nunique()}, aktieår {len(D)}, snitt {D.pnl.mean()*100:+.1f} % av avsatt per år, andel plus {(D.pnl>0).mean()*100:.0f} %")
for v in "AB":
    E = pd.concat(tot[v], axis=1).sort_index().ffill().fillna(0)
    E = E[E.index >= "2016-01-01"]; E = E - E.iloc[0]
    eq = 1 + E.sum(axis=1) / (4 * E.shape[1]); yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    print(f"  variant {v}: {(eq.iloc[-1] ** (1 / yrs) - 1)*100:+.1f} %/år, största fall {(eq / eq.cummax() - 1).min()*100:.0f} %")
namn = dict(vol="dagsrörlighet (median |stängning till stängning|)", spann="dagsspann (median högsta−lägsta)",
            eff="effektivitet (låg = hackig sidledes)", trend="kurs mot 200-dagarssnitt", r1="avkastning senaste året",
            oms="omsättning (kr/dag)", krasch="dagar med fall > 5 % senaste året", blank="blankning vid årets början (2021–)")
for c, nm in namn.items():
    d = D.dropna(subset=[c]).copy()
    if c == "blank":
        d["g"] = pd.cut(d[c], [-1, 0.001, 2, 100], labels=["ingen", "0,5–2 %", "> 2 %"])
    else:
        d["g"] = pd.qcut(d[c].rank(method="first"), 5, labels=["Q1 lägst", "Q2", "Q3", "Q4", "Q5 högst"])
    print(f"\n{nm}")
    for k, x in d.groupby("g", observed=True):
        print(f"  {str(k):9s} {x[c].min():10.3g} – {x[c].max():10.3g}  n={len(x):4d}  {x.pnl.mean()*100:+6.1f} %/år  median {x.pnl.median()*100:+5.1f} %  andel plus {(x.pnl>0).mean()*100:3.0f} %")
    lo, hi = d.g.cat.categories[0], d.g.cat.categories[-1]
    dif = d.groupby("ar").apply(lambda x: x[x.g == hi].pnl.mean() - x[x.g == lo].pnl.mean())
    print(f"  {hi} − {lo} per år (p.e.): " + " ".join(f"{y % 100:02d}:{v*100:+.0f}" for y, v in dif.items() if np.isfinite(v)))
D.to_csv("/tmp/trapp_urval_ohlc.csv", index=False)

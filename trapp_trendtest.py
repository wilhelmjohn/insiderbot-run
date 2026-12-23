"""Trappan med och utan trendregel (200-dagarssnitt), Stockholmsaktier 2016–2026. Test 2026-12-23.

  python trapp_trendtest.py [datamapp]     (läser kurser.csv: stängningskurser och volym)

Regler som på demokontot: ursprungspost + upp till 3 trapposter på fasta nivåer ursprung × (1 − s)^i,
varje trappost säljs på köpkurs × (1 + s); ursprungsposten säljs 40 % vid 2R, 40 % vid 3R, resten på följande
stopp (topp × (1 − 2s)), sedan ny ursprungspost. Katastrofstopp: stängning ≤ 65 % av ursprungskursen säljer allt.
Bara stängningskurser finns för hela perioden, så köp sker när stängningen når nivån (till nivån) och sälj när
stängningen når målet (till målet). Det missar säljmål som bara nås under dagen, alltså något försiktigt.
Varianter:
  A  dagens regler
  B  inga nya trapposter eller ursprungsposter när kursen är under 200-dagarssnittet
  C  B + säljer allt efter 20 handelsdagar i rad under snittet
  D  säljer allt direkt när kursen stänger 3 % under snittet
Efter en försäljning av allt väntar aktien 20 dagar (A) eller tills kursen är över snittet (B–D) innan ny ursprungspost.
Resultat i enheter av en post: avkastning på avsatt kapital (4 poster per aktie), största fall, byten.
"""
import sys
from pathlib import Path
import numpy as np, pandas as pd

MAPP = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
FEE = 0.0015          # courtage + halva spreaden per affär
S = 0.03

d = pd.read_csv(MAPP / "kurser.csv", parse_dates=["Datum"])
d = d[d.Ticker.str.endswith(".ST")]
C = d.pivot_table(index="Datum", columns="Ticker", values="Stang", aggfunc="last").sort_index()
V = d.pivot_table(index="Datum", columns="Ticker", values="Volym", aggfunc="last").reindex_like(C)
C = C[C.index >= "2015-01-01"]; V = V.reindex_like(C)
oms = (C * V).rolling(60, min_periods=40).median()
rv = C.pct_change().abs().rolling(60, min_periods=40).median()
MA = C.rolling(200, min_periods=180).mean()
# urval: likvida och lagom rörliga aktier (som Trappscreen): median omsättning ≥ 20 Mkr/dag och median dagsrörelse 0,8–2,5 %
ok_dag = (oms >= 20e6) & (rv >= 0.008) & (rv <= 0.025)
start = pd.Timestamp("2016-01-01")
univ = [t for t in C.columns if ok_dag.loc[start:, t].mean() > 0.5 and C.loc[start:, t].notna().mean() > 0.6]
print(f"aktier i urvalet: {len(univ)}")

def kor(t, var):
    c = C[t].values; ma = MA[t].values; okd = ok_dag[t].values; dates = C.index
    n = len(c); i0 = dates.searchsorted(start)
    pos = None            # dict: ur, urU (andel kvar av 1 post), lots [(pris)], top, steg2, steg3
    cash = 0.0; mtm = np.zeros(n); vant = 0; under = 0; byten = 0; kat = 0
    for i in range(i0, n):
        p = c[i]
        if not np.isfinite(p):
            mtm[i] = mtm[i - 1]; continue
        trend_ok = np.isfinite(ma[i]) and p >= ma[i]
        under = under + 1 if (np.isfinite(ma[i]) and p < ma[i]) else 0
        if pos is None:
            if vant > 0: vant -= 1
            elif okd[i] and (var == "A" or trend_ok):
                pos = dict(ur=p, urU=1.0, lots=[], top=p, s2=False, s3=False, fri=[True, True, True]); cash -= FEE
        else:
            ur = pos["ur"]
            # sälj allt: katastrof eller trendregel
            sell_all = p <= ur * 0.65
            if sell_all: kat += 1
            if var == "C" and under >= 20: sell_all = True
            if var == "D" and np.isfinite(ma[i]) and p < ma[i] * 0.97: sell_all = True
            if sell_all:
                cash += pos["urU"] * (p / ur - 1) + sum(p / b - 1 for b, _ in pos["lots"]) - FEE * (1 + len(pos["lots"]))
                pos = None; byten += 1; vant = 20 if var == "A" else 0
                mtm[i] = cash; continue
            # trapposter: sälj på mål
            kvar = []
            for b, lvl in pos["lots"]:
                if p >= b * (1 + S): cash += S - 2 * FEE; pos["fri"][lvl] = True
                else: kvar.append((b, lvl))
            pos["lots"] = kvar
            # trapposter: köp på lediga nivåer
            if var == "A" or trend_ok:
                for lvl in range(3):
                    niva = ur * (1 - S) ** (lvl + 1)
                    if pos["fri"][lvl] and p <= niva:
                        pos["lots"].append((niva, lvl)); pos["fri"][lvl] = False
            # ursprung: 2R, 3R, följande stopp
            pos["top"] = max(pos["top"], p)
            if not pos["s2"] and p >= ur * (1 + 2 * S): cash += 0.4 * 2 * S - FEE; pos["urU"] -= 0.4; pos["s2"] = True
            if pos["s2"] and not pos["s3"] and p >= ur * (1 + 3 * S): cash += 0.4 * 3 * S - FEE; pos["urU"] -= 0.4; pos["s3"] = True
            if pos["s3"] and p <= pos["top"] * (1 - 2 * S):
                cash += pos["urU"] * (p / ur - 1) - FEE; pos["urU"] = 0.0
            if pos["urU"] <= 1e-9 and not pos["lots"]:
                # ursprung helt sålt: ny ursprungspost på dagens kurs (om trenden tillåter)
                pos = None
                if var == "A" or trend_ok:
                    pos = dict(ur=p, urU=1.0, lots=[], top=p, s2=False, s3=False, fri=[True, True, True]); cash -= FEE
        u = 0.0
        if pos is not None:
            u = pos["urU"] * (p / pos["ur"] - 1) + sum(p / b - 1 for b, _ in pos["lots"])
        mtm[i] = cash + u
    s = pd.Series(mtm, index=dates).loc[start:]
    return s, byten, kat

res = {}
for var in "ABCD":
    eq = []; by = kt = 0
    for t in univ:
        s, b, k = kor(t, var); eq.append(s); by += b; kt += k
    E = pd.concat(eq, axis=1).ffill().fillna(0)
    kap = 4 * len(univ)                              # avsatt: 4 poster per aktie
    tot = 1 + E.sum(axis=1) / kap
    yrs = (tot.index[-1] - tot.index[0]).days / 365.25
    cagr = tot.iloc[-1] ** (1 / yrs) - 1; dd = (tot / tot.cummax() - 1).min()
    per_ar = tot.resample("YE").last().pct_change().fillna(tot.resample("YE").last().iloc[0] - 1)
    res[var] = (cagr, dd, by / len(univ) / yrs, kt, per_ar, tot)
ix = C.get("^OMXSPI")
namn = {"A": "dagens regler (katastrofstopp −35 %)", "B": "paus under 200-dagarssnittet",
        "C": "paus + sälj allt efter 20 dagar under", "D": "sälj allt 3 % under snittet"}
print(f"\n{'variant':42s} {'per år':>7} {'största fall':>12} {'byten/aktie/år':>15} {'katastrofstopp':>15}")
for v, (cg, dd, by, kt, _, _) in res.items():
    print(f"{v} {namn[v]:40s} {cg*100:+6.1f}% {dd*100:11.0f}% {by:15.2f} {kt:15d}")
print("\nPer år (avkastning på avsatt kapital):")
yrs_ = res["A"][4].index.year
print("  år    " + "".join(f"{v:>8s}" for v in "ABCD"))
for j, y in enumerate(yrs_):
    print(f"  {y}  " + "".join(f"{res[v][4].iloc[j]*100:+7.1f}%" for v in "ABCD"))
# sämsta enskilda aktie per variant
print("\nSämsta aktier i A (resultat i poster) och hur B–D gick där:")
fin = {v: {} for v in "ABCD"}
for v in "ABCD":
    for t in univ:
        s, _, _ = kor(t, v); fin[v][t] = s.iloc[-1]
w = sorted(univ, key=lambda t: fin["A"][t])[:8]
for t in w:
    print(f"  {t:12s} " + "  ".join(f"{v} {fin[v][t]:+5.2f}" for v in "ABCD"))

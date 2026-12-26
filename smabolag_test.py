"""Backtest: felprisade småbolag (värde + kvalitet + fällfilter) på BörsAPI:s rapporter.

Körs i datarepot. Läser borsapi/rapporter/*.json, borsapi/blankning/*.json, kurser.csv, kurser_extra.csv,
bolagsinfo.csv, ticker_map.csv, insiderkop.csv och splits.csv (Datum,Ticker,Faktor från Yahoo).

Månadsvis ombalansering från jan 2023. Bara siffror som var publicerade vid varje månadsskifte (publiceringsdatum,
annars periodslut + 60 dagar). Börsvärde = justerad kurs x antal aktier i rapporten x splitar efter rapporten.
"""
import glob, json, sys
from pathlib import Path
import numpy as np
import pandas as pd

KOSTNAD = 0.005          # per bytt position (spread + courtage i småbolag)
TOPP = 10

# ---------- rapporter ----------
rows = []
for f in glob.glob("borsapi/rapporter/*.json"):
    for r in json.load(open(f))["data"]:
        r["isin"] = Path(f).stem; rows.append(r)
R = pd.DataFrame(rows)
R = R[(R.currency == "SEK") & (R.period_months == 3) & R.period.str.match(r"^\d{4}-Q[1-4]$")].copy()
R["ar"] = R.period.str[:4].astype(int); R["q"] = R.period.str[-1].astype(int)
R["pslut"] = pd.to_datetime(R.ar.astype(str) + "-" + (R.q * 3).astype(str) + "-01") + pd.offsets.MonthEnd(0)
pub = pd.to_datetime(R.published_at, errors="coerce")
rd = pd.to_datetime(R.report_date, errors="coerce")
kand = R.pslut + pd.Timedelta(days=60)
ok_rd = (rd > R.pslut) & (rd < R.pslut + pd.Timedelta(days=120))
kand = kand.where(~ok_rd, rd)
ok_pub = (pub > R.pslut) & (pub < R.pslut + pd.Timedelta(days=120))
R["kand"] = kand.where(~ok_pub, pub)
R["qn"] = R.ar * 4 + R.q
for c in ["revenue", "operating_income", "free_cash_flow", "cash_and_equivalents", "short_term_debt",
          "long_term_debt", "shares_outstanding"]:
    R[c] = pd.to_numeric(R[c], errors="coerce")
R = R.sort_values(["isin", "qn"]).drop_duplicates(["isin", "qn"], keep="last")

# ---------- kopplingar ----------
tm = pd.read_csv("ticker_map.csv")
tm = tm[tm.Status.isin(["ok", "manuell"]) & tm.Ticker.astype(str).str.endswith(".ST")].drop_duplicates("ISIN")
isin2t = dict(zip(tm.ISIN, tm.Ticker))
bi = pd.read_csv("bolagsinfo.csv")
sektor = dict(zip(bi.ticker, bi.sektor))

k = pd.concat([pd.read_csv("kurser.csv"), pd.read_csv("kurser_extra.csv")]).drop_duplicates(["Datum", "Ticker"])
k["Datum"] = pd.to_datetime(k.Datum)
P = k.pivot(index="Datum", columns="Ticker", values="Stang").sort_index()
V = (k.assign(o=k.Stang * k.Volym).pivot(index="Datum", columns="Ticker", values="o").reindex(P.index))
idx = P["^OMXSPI"].dropna() if "^OMXSPI" in P else None
oms60 = V.rolling(60, min_periods=30).median()
ma200 = P.rolling(200, min_periods=150).mean()

sp = pd.read_csv("splits.csv", parse_dates=["Datum"]) if Path("splits.csv").exists() else pd.DataFrame(columns=["Datum", "Ticker", "Faktor"])
def splitfaktor(t, efter):
    s = sp[(sp.Ticker == t) & (sp.Datum > efter)]
    return float(np.prod(s.Faktor)) if len(s) else 1.0

# blankning: senaste position per innehavare
B = []
for f in glob.glob("borsapi/blankning/*.json"):
    for r in json.load(open(f)).get("data", []):
        B.append((Path(f).stem, r.get("holder_name"), r.get("position_date"), float(r.get("percentage") or 0)))
B = pd.DataFrame(B, columns=["isin", "holder", "datum", "pct"])
B["datum"] = pd.to_datetime(B.datum, errors="coerce")
B = B.dropna().sort_values("datum")
BG = {i: g for i, g in B.groupby("isin")}
def blankat(isin, t):
    b = BG.get(isin)
    if b is None: return 0.0
    b = b[b.datum <= t]
    if b.empty: return 0.0
    s = b.groupby("holder").pct.last()
    return float(s[s > 0.5].sum())   # exakt 0,50 = avslutad (BörsAPI sparar "<0,5" så)

ik = pd.read_csv("insiderkop.csv", parse_dates=["Publiceringsdatum"], low_memory=False)
ik = ik[(ik.Belopp >= 50_000) & (ik.Belopp < 1e9) & ~ik["Intern_overforing"].fillna(False).astype(bool)]
IK = {i: np.sort(g.Publiceringsdatum.values) for i, g in ik.groupby("ISIN")}

# ---------- månadsdatum ----------
me = P.index.to_series().groupby(P.index.to_period("M")).max()
datum = [d for d in me if pd.Timestamp("2023-01-01") <= d <= P.index.max()]

RG = {i: g for i, g in R.groupby("isin")}
def RG_kand(t):
    for i, g in RG.items():
        g2 = g[g.kand <= t]
        if len(g2): yield i, g2
obs = []
for t in datum:
    for isin, g in RG_kand(t):
        tk = isin2t.get(isin)
        if tk is None or tk not in P or pd.isna(P.at[t, tk]): continue
        if sektor.get(tk) in ("Financial Services", "Real Estate"): continue
        g = g.tail(8)
        s4 = g[g.qn > g.qn.iloc[-1] - 4]           # de fyra senaste kvartalsplatserna, högst ett saknat
        if len(s4) < 3: continue
        skala = 4 / len(s4)
        if (t - s4.pslut.iloc[-1]).days > 200: continue
        sist = s4.iloc[-1]
        sh = sist.shares_outstanding
        if not sh or sh <= 0: continue
        pris = P.at[t, tk]
        mcap = pris * sh * splitfaktor(tk, sist.pslut)
        oms = oms60.at[t, tk]
        ebit = s4.operating_income.sum() * skala; oms_ttm = s4.revenue.sum() * skala; fcf = s4.free_cash_flow.sum() * skala
        nd = (s4.short_term_debt.iloc[-1] or 0) + (s4.long_term_debt.iloc[-1] or 0) - (s4.cash_and_equivalents.iloc[-1] or 0)
        if pd.isna(nd): nd = 0
        ev = mcap + nd
        # samma kvartal året innan
        fg = g[g.qn == sist.qn - 4]
        sue = growth = np.nan
        if len(fg) and sist.revenue:
            sue = (sist.operating_income - fg.operating_income.iloc[0]) / sist.revenue
            growth = sist.revenue / fg.revenue.iloc[0] - 1 if fg.revenue.iloc[0] else np.nan
        prev2 = g[g.qn == sist.qn - 5]; s2 = g[g.qn == sist.qn - 1]
        forbattr = (len(fg) and len(prev2) and len(s2) and sist.operating_income > fg.operating_income.iloc[0]
                    and s2.operating_income.iloc[0] > prev2.operating_income.iloc[0])
        dd_ = IK.get(isin)
        insider = dd_ is not None and ((dd_ <= np.datetime64(t)) & (dd_ > np.datetime64(t - pd.Timedelta(days=180)))).any()
        obs.append(dict(t=t, isin=isin, tk=tk, mcap=mcap, oms=oms, ebit=ebit, rev=oms_ttm, fcf=fcf, nd=nd, ev=ev,
                        allpos=(s4.operating_income > 0).all(), sue=sue, growth=growth, forbattr=bool(forbattr),
                        insider=bool(insider), pris=pris, ma200=ma200.at[t, tk]))
    print(t.date(), len(obs), file=sys.stderr)

O = pd.DataFrame(obs)
O.to_pickle("/tmp/smabolag_obs_raw.pkl")
O["blank"] = [blankat(i, t) for i, t in zip(O["isin"], O.t)]
# framtida månadsavkastning (avnoterade: sista kurs)
nxt = {d: datum[i + 1] if i + 1 < len(datum) else None for i, d in enumerate(datum)}
def framat(tk, t, t2):
    if t2 is None: return np.nan
    s = P[tk].loc[t:t2].dropna()
    return s.iloc[-1] / s.iloc[0] - 1 if len(s) > 1 else 0.0
O["r1"] = [framat(tk, t, nxt[t]) for tk, t in zip(O.tk, O.t)]
O = O[O.r1.notna()].sort_values("oms", ascending=False).drop_duplicates(["t", "tk"])
O.to_pickle("/tmp/smabolag_obs.pkl")

# ---------- urval ----------
MINOMS = float(sys.argv[1]) if len(sys.argv) > 1 else 1e6
O = pd.read_pickle("/tmp/smabolag_obs.pkl") if "--cache" in sys.argv else O
U = O[(O.mcap.between(3e8, 5e9)) & (O.oms >= MINOMS) & (O.rev >= 5e7)].copy()
U["ev_ebit"] = np.where(U.ebit > 0, U.ev / U.ebit, np.nan)
U["fcf_ev"] = np.where(U.ev > 0, U.fcf / U.ev, np.nan)
U["vrank"] = U.groupby("t").ev_ebit.rank(pct=True) + U.groupby("t").fcf_ev.rank(pct=True, ascending=False)
U["kval"] = U.allpos & (U.nd / U.mcap <= 0.3)
U["svag"] = (U.sue <= -0.0435) & (U.growth <= 0.027)
U["kniv"] = U.pris < 0.85 * U.ma200
U["falla"] = (U.blank >= 2) | U.svag | U.kniv

def portfolj(mask, namn, n=TOPP):
    res, prev = [], set()
    for t, g in U[mask].groupby("t"):
        g = g.dropna(subset=["vrank"]).nsmallest(n, "vrank")
        if len(g) < 3: continue
        hold = set(g["isin"]); byten = len(hold - prev) / max(len(hold), 1)
        res.append((t, g.r1.mean() - KOSTNAD * byten, len(g))); prev = hold
    return pd.DataFrame(res, columns=["t", namn, "n_" + namn]).set_index("t")

alla = U.groupby("t").r1.mean().rename("Alla småbolag")
v = U.ev_ebit.notna()
P1 = portfolj(v, "Billigast")
P2 = portfolj(v & U.kval, "Billig+kvalitet")
P3 = portfolj(v & U.kval & ~U.falla, "Billig+kvalitet+fällfilter")
P3b = portfolj(v & U.kval & ~((U.blank >= 2) | U.svag), "Billig+kvalitet, utan blankade/svaga")
P4 = portfolj(v & U.kval & ~((U.blank >= 2) | U.svag) & U.forbattr, "…+förbättrat resultat", n=TOPP)
P5 = portfolj(v & U.kval & ~((U.blank >= 2) | U.svag) & U.insider, "…+insynsköp", n=TOPP)
ix = pd.Series({t: (idx.loc[t:nxt[t]].iloc[-1] / idx.loc[t:nxt[t]].iloc[0] - 1) for t in datum if nxt[t] is not None and idx is not None}).rename("OMXSPI")
T = pd.concat([alla, P1, P2, P3, P3b, P4, P5, ix], axis=1, sort=True).dropna(subset=["Alla småbolag"])
strat = ["Alla småbolag", "Billigast", "Billig+kvalitet", "Billig+kvalitet+fällfilter", "Billig+kvalitet, utan blankade/svaga", "…+förbättrat resultat", "…+insynsköp", "OMXSPI"]

def stat(s, bas):
    s = s.dropna(); b = bas.reindex(s.index)
    ar = (1 + s).prod() ** (12 / len(s)) - 1
    cum = (1 + s).cumprod(); dd = (cum / cum.cummax() - 1).min()
    ex = s - b; tv = ex.mean() / ex.std() * np.sqrt(len(ex)) if ex.std() > 0 else np.nan
    return ar, dd, ex.mean() * 12, tv, len(s)

print(f"\nMånader {T.index.min().date()} – {T.index.max().date()}, urval i snitt {U.groupby('t').size().mean():.0f} bolag/månad, "
      f"kvalitet {U[U.kval].groupby('t').size().mean():.0f}, efter fällfilter {U[U.kval & ~U.falla].groupby('t').size().mean():.0f}")
print(f"{'':36s}{'år':>8s}{'maxfall':>9s}{'mot alla/år':>12s}{'t':>6s}{'mån':>5s}  snitt antal")
for c in strat:
    if c not in T: continue
    ar, dd, ex, tv, n = stat(T[c], T["Alla småbolag"])
    na = T.get("n_" + c, pd.Series(dtype=float)).mean()
    print(f"{c[:36]:36s}{ar*100:7.1f}%{dd*100:8.1f}%{ex*100:11.1f}%{tv:6.1f}{n:5d}  {'' if pd.isna(na) else f'{na:.1f}'}")
print("\nPer år (avkastning):")
Y = T[strat].groupby(T.index.year).apply(lambda x: (1 + x).prod() - 1)
print((Y * 100).round(1).to_string())
# robusthet: kvintil i stället för topp 10
q = U[v & U.kval].copy()
q["kv"] = q.groupby("t").vrank.transform(lambda x: pd.qcut(x.rank(method="first"), 5, labels=False) if len(x) >= 10 else np.nan)
Q = q.groupby(["t", "kv"]).r1.mean().unstack()
print("\nKvalitet (utan fällfilter), femtedelar efter billighet (1 = billigast), årsavkastning:")
for c in Q.columns:
    s = Q[c].dropna(); print(f"  {int(c)+1}: {((1+s).prod()**(12/len(s))-1)*100:5.1f}%  ({len(s)} mån)")
# dagens topplista
sist = U.t.max()
top = U[(U.t == sist) & v & U.kval & ~((U.blank >= 2) | U.svag)].nsmallest(15, "vrank")
print(f"\nTopplista {sist.date()}:")
print(top[["tk", "mcap", "ev_ebit", "fcf_ev", "blank", "forbattr", "insider"]].assign(mcap=lambda d: (d.mcap / 1e9).round(2),
      ev_ebit=lambda d: d.ev_ebit.round(1), fcf_ev=lambda d: (d.fcf_ev * 100).round(1)).to_string(index=False))
T.to_csv("smabolag_test_resultat.csv")
top.to_csv("smabolag_topplista.csv", index=False)

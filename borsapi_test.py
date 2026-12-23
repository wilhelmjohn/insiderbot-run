"""BörsAPI-tester 2026-12-23: rapportdrift med rapporterade siffror, kassans räckvidd och blankares träffsäkerhet.
Körs i datarepot: python borsapi_test.py (läser borsapi/, kurser.csv, ticker_map.csv). Resultat i projektdokumentet claude/borsapi-test.md."""
import json, glob, numpy as np, pandas as pd, backtest as bt
K = bt.las_kurser("kurser.csv"); IX = K[bt.INDEX]
tm = pd.read_csv("ticker_map.csv").dropna(subset=["ISIN"])
tm = tm[tm.Status == "ok"].drop_duplicates("ISIN").set_index("ISIN").Ticker
dag = K.index

def ar(tk, d0, h):
    """överavkastning mot OMXSPI från stängning första handelsdag >= d0 till h dagar senare"""
    if tk not in K: return np.nan
    i = dag.searchsorted(d0)
    if i + h >= len(dag): return np.nan
    p = K[tk]; a, b = p.iloc[i], p.iloc[i + h]
    if not (a > 0 and b > 0): return np.nan
    return (b / a - 1) - (IX.iloc[i + h] / IX.iloc[i] - 1)

def reakt(tk, d0):
    if tk not in K: return np.nan
    i = dag.searchsorted(d0)
    if i < 1 or i >= len(dag): return np.nan
    p = K[tk]; return (p.iloc[i] / p.iloc[i - 1] - 1) - (IX.iloc[i] / IX.iloc[i - 1] - 1)

def grupp(d, col, q, ys, namn, labels=None):
    d = d[d[col].notna()].copy()
    d["g"] = pd.qcut(d[col], q, labels=labels or [f"Q{i+1}" for i in range(q)], duplicates="drop") if isinstance(q, int) else pd.cut(d[col], q, labels=labels)
    print(f"\n{namn} (n={len(d)})")
    print("  " + f"{'grupp':18s}{'n':>5}" + "".join(f"{y:>16s}" for y in ys))
    for g, x in d.groupby("g", observed=True):
        cells = []
        for y in ys:
            v = x[y].dropna(); t = v.mean() / (v.std() / np.sqrt(len(v))) if len(v) > 2 else np.nan
            cells.append(f"{v.mean()*100:+6.1f}% t{t:+4.1f}")
        print("  " + f"{str(g):18s}{len(x):5d}" + "".join(f"{c:>16s}" for c in cells) + f"   median AR60 {x['AR60'].median()*100:+.1f}%" if 'AR60' in x else "")

# ---------- rapporter
R = []
for f in glob.glob("borsapi/rapporter/*.json"):
    isin = f.split("/")[-1][:-5]
    for x in json.load(open(f))["data"]:
        x["isin"] = isin; R.append(x)
R = pd.DataFrame(R)
R = R[R["isin"].isin(tm.index)]
R["tk"] = R["isin"].map(tm); R["rd"] = pd.to_datetime(R.report_date)
R["ebit"] = R.adjusted_operating_income.fillna(R.operating_income)
R = R.sort_values(["isin", "period"]).drop_duplicates(["isin", "period"], keep="last")
R["q"] = R.period.str[-1]; R["ar_"] = R.period.str[:4].astype(int)

ev = []
for isin, g in R.groupby("isin"):
    g = g.set_index("period")
    for p, row in g.iterrows():
        prev = f"{row.ar_-1}-{p[5:]}" if "-" in p else f"{row.ar_-1}{p[4:]}"
        if prev not in g.index or pd.isna(row.rd): continue
        pr = g.loc[prev]
        rev = row.revenue; e = row.ebit
        d = {"isin": isin, "tk": row.tk, "rd": row.rd, "period": p}
        if rev and pr.revenue: d["tillv"] = rev / pr.revenue - 1
        if rev and pd.notna(e) and pd.notna(pr.ebit): d["sue"] = (e - pr.ebit) / abs(rev)
        # kassa
        ttm = g[(g.index <= p)].tail(4)
        if len(ttm) == 4 and ttm.free_cash_flow.notna().all():
            fcf = ttm.free_cash_flow.mean()
            cash = row.cash_and_equivalents
            if pd.notna(cash) and fcf < 0: d["runway"] = cash / -fcf
            elif pd.notna(cash): d["runway"] = 99
        # utspädning nästa 2 kvartal
        fut = g[(g.index > p)].head(2)
        if len(fut) and row.shares_outstanding and fut.shares_outstanding.notna().any():
            d["utsp"] = fut.shares_outstanding.max() / row.shares_outstanding - 1
        ev.append(d)
E = pd.DataFrame(ev)
E = E[E.rd <= pd.Timestamp("2026-12-22")]
E["reakt"] = [reakt(t, d) for t, d in zip(E.tk, E.rd)]
for h in (20, 60, 120):
    E[f"AR{h}"] = [ar(t, d + pd.Timedelta(days=1), h) for t, d in zip(E.tk, E.rd)]
for c in ["reakt", "AR20", "AR60", "AR120"]:
    lo, hi = E[c].quantile([.01, .99]); E[c] = E[c].clip(lo, hi)   # dämpar extremvärden (kursfel, uppköp)
print("rapporthändelser", len(E), E.rd.min().date(), E.rd.max().date(), "bolag", E["isin"].nunique())

print("\n=== 1. RAPPORTDRIFT (köp stängning dagen efter rapporten) ===")
grupp(E, "sue", 5, ["reakt", "AR20", "AR60"], "Rörelseresultatets förändring mot året innan, delat med omsättningen (Q1 = störst försämring)")
grupp(E, "tillv", 5, ["reakt", "AR20", "AR60"], "Omsättningstillväxt mot samma kvartal året innan")
E["båda"] = np.where((E.sue > E.sue.quantile(.8)) & (E.tillv > E.tillv.quantile(.6)), "stark rapport",
            np.where((E.sue < E.sue.quantile(.2)) & (E.tillv < E.tillv.quantile(.4)), "svag rapport", "övriga"))
for g, x in E.groupby("båda"):
    print(f"  {g:14s} n={len(x):4d} reakt {x.reakt.mean()*100:+.1f}%  AR20 {x.AR20.mean()*100:+.1f}%  AR60 {x.AR60.mean()*100:+.1f}%")
# stark rapport men svag reaktion (marknaden missade)
m = E[(E.sue > E.sue.quantile(.8)) & (E.reakt < 0)]
print(f"  stark siffra men kursen föll på rapportdagen: n={len(m)} AR20 {m.AR20.mean()*100:+.1f}% AR60 {m.AR60.mean()*100:+.1f}%")
for y, x in E.groupby(E.rd.dt.year):
    a = x[x.sue > E.sue.quantile(.8)].AR60.mean(); b = x[x.sue < E.sue.quantile(.2)].AR60.mean()
    print(f"  {y}: bästa femtedel AR60 {a*100:+.1f}%, sämsta {b*100:+.1f}%")

print("\n=== 2. KASSA (kvartal kassan räcker vid nuvarande fria kassaflöde, senaste 4 kvartal) ===")
for g in [(-1, 4), (4, 8), (8, 16), (16, 98), (98, 100)]:
    x = E[(E.runway > g[0]) & (E.runway <= g[1])]
    if len(x): print(f"  {str(g):10s} n={len(x):4d} AR60 {x.AR60.mean()*100:+.1f}% AR120 {x.AR120.mean()*100:+.1f}%  andel med >10 % fler aktier inom 2 kv: {(x.utsp>0.10).mean()*100:.0f}%")

# ---------- blankning
B = [x for f in glob.glob("borsapi/blankning/*.json") for x in json.load(open(f))["data"]]
B = pd.DataFrame(B); B["d"] = pd.to_datetime(B.position_date)
B = B[B["isin"].isin(tm.index)].sort_values(["isin", "holder_name", "d"])
B["tk"] = B["isin"].map(tm)
B["fore"] = B.groupby(["isin", "holder_name"]).percentage.shift().fillna(0)
B["andr"] = B.percentage - B.fore
B = B[(B.d >= "2020-06-01") & (B.andr.abs() >= 0.05)]
for h in (20, 60):
    B[f"AR{h}"] = [ar(t, d + pd.Timedelta(days=1), h) for t, d in zip(B.tk, B.d)]
    lo, hi = B[f"AR{h}"].quantile([.01, .99]); B[f"AR{h}"] = B[f"AR{h}"].clip(lo, hi)
print("\n=== 3. BLANKARE ===")
print("positionsändringar", len(B), "bolag", B["isin"].nunique(), "blankare", B.holder_name.nunique())
B["typ"] = np.where(B.fore == 0, "ny position", np.where(B.andr > 0, "ökar", np.where(B.percentage < 0.5, "under 0,5 % (stänger)", "minskar")))
for g, x in B.groupby("typ"):
    print(f"  {g:22s} n={len(x):5d} AR20 {x.AR20.mean()*100:+.1f}% AR60 {x.AR60.mean()*100:+.1f}% (andel aktien föll mot index 60 d: {(x.AR60<0).mean()*100:.0f}%)")
# per blankare: ökningar/nya
inc = B[B.andr > 0]
hb = inc.groupby("holder_name").agg(n=("AR60", "count"), bolag=("isin", "nunique"), ar60=("AR60", "mean"), traff=("AR60", lambda v: (v < 0).mean()))
hb = hb[(hb.n >= 30) & (hb.bolag >= 5)].sort_values("ar60")
print(f"\n  Blankare med minst 30 ökningar i minst 5 bolag ({len(hb)} st), aktiens överavkastning 60 dagar efter ökningen (negativt = blankaren fick rätt):")
for nm, r in hb.iterrows():
    print(f"   {nm[:38]:38s} n={int(r.n):4d} bolag={int(r.bolag):3d} AR60 {r.ar60*100:+6.1f}% rätt {r.traff*100:3.0f}%")
# stabilitet: första halvan mot andra halvan
mid = inc.d.quantile(.5)
a = inc[inc.d < mid].groupby("holder_name").AR60.mean(); b = inc[inc.d >= mid].groupby("holder_name").AR60.mean()
cnt = inc.groupby("holder_name").size(); keep = cnt[cnt >= 30].index
ab = pd.concat([a, b], axis=1, keys=["tidig", "sen"]).loc[lambda x: x.index.isin(keep)].dropna()
print(f"  Håller träffsäkerheten? korrelation tidig vs sen period över {len(ab)} blankare: {ab.corr().iloc[0,1]:+.2f}")
# summa blankning förändring per bolag (20 dagar)
E.to_csv("/tmp/rapport_events.csv", index=False); B.to_csv("/tmp/blank_events.csv", index=False)

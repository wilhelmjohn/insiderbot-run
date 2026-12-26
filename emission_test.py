"""Test: lönar det sig att blanka efter beskedet om en nyemission? (2026-12-26)
Körs i datarepot: python emission_test.py. Läser nyheter.csv (rubriker 2021-), kurser.csv, ticker_map.csv, marknad via ^OMXSPI i kurser.csv.
Kurserna är INTE justerade för teckningsrätter. Den dag rätten skiljs av (störst fall mot index 1-8 handelsdagar före teckningsstart) sätts till indexets rörelse."""
import re, sys
import numpy as np, pandas as pd
rng = np.random.default_rng(7)
n = pd.read_csv("nyheter.csv", low_memory=False).fillna(""); n["P"] = pd.to_datetime(n.Publicerat)
tm = pd.read_csv("ticker_map.csv"); tm = tm[tm.Status.isin(["ok", "manuell"]) & tm.Ticker.astype(str).str.endswith(".ST")]
n["T"] = n.Bolag_id.map(tm.drop_duplicates("Bolag_id").set_index("Bolag_id").Ticker); n = n[n["T"].notna()]
k = pd.read_csv("kurser.csv", parse_dates=["Datum"]); k = k[k.Datum >= "2020-06-01"]
K = k.pivot_table(index="Datum", columns="Ticker", values="Stang"); V = k.pivot_table(index="Datum", columns="Ticker", values="Volym")
ix = K["^OMXSPI"].dropna(); K = K.loc[ix.index].ffill(limit=5); V = V.reindex(ix.index); D = ix.index; IR = ix.pct_change()
R = n.Rubrik
F = R.str.contains(r"företrädesemission|rights issue|emission av units|emission of units|preferential rights", case=False)
BESL = R.str.contains(r"beslut|resolve|avser|intend|genomför en|föresl|propos|offentliggör en|offentliggör (?:fullt |delvis |till )|announces? (?:a |fully |partially )|carry out|planerar|villkor|säkrar|initier", case=False)
EJ = R.str.contains(r"utfall|outcome|tilldel|garant(?:er|en)\b(?! )|till garant|registrer|prospekt|memorandum|informationsdok|disclosure|teckningsperiod|subscription period|sista dag|last day|påminn|BTA|tilläg|supplement|har genomfört|kommuniké|bulletin|tecknar|åtagand|teckningsoption|avslutad|completed|avbryt|återkall|cancel|drar tillbaka|förläng|ändra|insyn|styrelseled|ledning|investerare möt|webcast|kallelse|notice", case=False)
RI = R.str.contains(r"riktad|directed", case=False)
START = F & R.str.contains(r"teckningsperiod\w* .*(?:inled|börja|start)|inleds .*teckningsperiod|subscription period .*(?:start|begin|commence)|idag inleds|i dag inleds", case=False)
UTF = F & R.str.contains(r"utfall|outcome", case=False)
def handelsdag(p):
    d = p.normalize(); i = D.searchsorted(d)
    if i < len(D) and D[i] == d and p.hour * 60 + p.minute >= 17 * 60 + 25: i += 1
    return i
def handelser(mask, gap):
    ut = []
    for t, g in n[mask].sort_values("P").groupby("T"):
        sist = None
        for r in g.itertuples():
            if sist is None or (r.P - sist).days > gap: ut.append((t, r.P, r.Rubrik))
            sist = r.P
    return ut
def bygg(ev, foretr):
    rader = []; nT = dict(list(n.groupby("T")))
    for t, p, rub in ev:
        if t not in K: continue
        i = handelsdag(p); s = K[t]
        if i < 21 or i + 2 >= len(D) or pd.isna(s.iloc[i - 1]) or pd.isna(s.iloc[i]): continue
        r = (s.pct_change(fill_method=None) - IR).to_numpy(); g = nT[t]; g = g[(g.P > p) & (g.P < p + pd.Timedelta(days=130))]
        st = g[START.reindex(g.index)]; uf = g[UTF.reindex(g.index)]
        a = handelsdag(st.P.iloc[0]) if len(st) else None; u = handelsdag(uf.P.iloc[0]) if len(uf) else None
        if a is None and u is not None: a = max(i + 1, u - 12)
        oms = float((s * V[t]).iloc[i - 20:i].median()); x = None
        if foretr and a is not None:
            lo, hi = max(i + 1, a - 8), a
            if hi > lo and np.isfinite(r[lo:hi]).any(): x = lo + int(np.nanargmin(r[lo:hi]))
        rader.append(dict(t=t, p=p, rub=rub, i=i, a=a, u=u, x=x, oms=oms, r0=r[i], kurs=s.iloc[i], mom=s.iloc[i-1]/s.iloc[i-21]-1))
    return pd.DataFrame(rader)
def kort(t, i0, i1, x=None, borr=0.10, kost=0.007):
    """Vinst i % för en blankad position, köp-och-håll från stängning i0 till i1, säkrad med lika stor position i index."""
    if i1 is None or i1 >= len(D) or i1 <= i0: return np.nan
    s = K[t].iloc[i0:i1 + 1].to_numpy(float); m = ix.iloc[i0:i1 + 1].to_numpy(float)
    if np.isnan(s).any() : return np.nan
    r = s[1:] / s[:-1] - 1; q = m[1:] / m[:-1] - 1
    if x is not None and i0 < x <= i1: r[x - i0 - 1] = q[x - i0 - 1]
    dagar = (D[i1] - D[i0]).days
    return -(np.prod(1 + r) - np.prod(1 + q)) - kost - borr * dagar / 365
def sam(v, namn, bolag=None):
    v = pd.Series(v).astype(float); ok = v.notna(); w = v[ok]
    if len(w) < 8: print(f"  {namn:46} n {len(w)}"); return
    b = pd.Series(bolag)[ok] if bolag is not None else pd.Series(range(len(w)))
    g = [x_.to_numpy() for _, x_ in w.reset_index(drop=True).groupby(b.reset_index(drop=True))]
    bs = [np.concatenate([g[j] for j in rng.integers(0, len(g), len(g))]).mean() for _ in range(2000)]
    print(f"  {namn:46} n {len(w):4} snitt {w.mean()*100:6.1f} %  [{np.percentile(bs,2.5)*100:5.1f}, {np.percentile(bs,97.5)*100:5.1f}]  median {w.median()*100:6.1f} %  vinst {(w>0).mean()*100:3.0f} %  sämst 5 % {w.quantile(.05)*100:5.0f} %  sämst {w.min()*100:5.0f} %")
if __name__ == "__main__":
    A = bygg(handelser(F & BESL & ~EJ & ~RI, 120), True); B = bygg(handelser(RI & ~F & ~EJ & R.str.contains("emission|issue", case=False) & ~R.str.contains("garant|förvärv|acqui|tranche|tranch|konvert", case=False), 60), False)
    A.to_csv("/tmp/A.csv"); B.to_csv("/tmp/B.csv")
    if "lista" in sys.argv:
        for r in A.sample(40, random_state=3).itertuples(): print(r.p, r.t, r.i, r.a, r.u, r.x, f"{r.r0:.0%}", r.rub[:110])
        sys.exit()
    for nm, X in [("FÖRETRÄDESEMISSIONER", A), ("RIKTADE EMISSIONER", B)]:
        for lab, m in [("alla", X.oms > 0), ("omsättning minst 1 MSEK/dag", X.oms >= 1e6), ("minst 5 MSEK/dag", X.oms >= 5e6)]:
            Y = X[m].reset_index(drop=True); print(f"\n{nm}, {lab}: {len(Y)} besked, {Y.t.nunique()} bolag; beskedsdagen mot index snitt {Y.r0.mean():.1%} median {Y.r0.median():.1%}")
            c = lambda f: [f(r) for r in Y.itertuples()]
            h = [("+1 till +5 dagar", 5), ("+1 till +10", 10), ("+1 till +20", 20), ("+1 till +60", 60)]
            for a_, d in h:
                sam(c(lambda r: kort(r.t, r.i + 1, r.i + 1 + d, None if pd.isna(r.x) else int(r.x))), a_, Y.t)
            if nm[0] == "F":
                sam(c(lambda r: kort(r.t, r.i + 1, r.i + 21)), "+1 till +20 OJUSTERAT (för bra)", Y.t)
                sam(c(lambda r: np.nan if pd.isna(r.x) else kort(r.t, r.i + 1, int(r.x) - 1)), "+1 till dagen före rätten skiljs av", Y.t)
                sam(c(lambda r: np.nan if pd.isna(r.u) else kort(r.t, r.i + 1, int(r.u), None if pd.isna(r.x) else int(r.x))), "+1 till utfallet", Y.t)
                sam(c(lambda r: np.nan if pd.isna(r.a) or pd.isna(r.u) else kort(r.t, int(r.a), int(r.u))), "teckningsstart till utfallet (rent)", Y.t)
                sam(c(lambda r: np.nan if pd.isna(r.u) else kort(r.t, int(r.u) + 1, int(r.u) + 21)), "utfallet +1 till +20 (rent)", Y.t)
                sam(c(lambda r: np.nan if pd.isna(r.u) else kort(r.t, int(r.u) + 1, int(r.u) + 61)), "utfallet +1 till +60 (rent)", Y.t)

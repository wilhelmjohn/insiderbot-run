"""Papperstest av småbolagsscreenen: billiga, lönsamma småbolag utan hård blankning eller svag rapport.

Körs i datarepot (workflow smabolag.yml). Läser borsapi/, kurser.csv, kurser_extra.csv, ticker_map.csv,
bolagsinfo.csv, splits.csv och smabolag_analys.json (djupanalyser skrivna av Claude).

- Rangordnar urvalet vid senaste kursdag (smabolag_lib).
- Ombalanserar papperet första körningen varje ny månad: de 10 bästa, lika vikt, köp på stängningen den dagen,
  0,5 % kostnad per bytt position. Jämförs med alla småbolag i urvalet (lika vikt, samma dag) och OMXSPI.
- Skriver smabolag_papper.json (ombalanseringar), smabolag.json, smabolag.html (från smabolag_mall.html)
  och smabolag_universum.txt (ISIN som rapportuppdateringen i borsapi_hamta.py läge uppdatera ska hålla färska).
- Notis via notis.py när papperet ombalanseras (dedupliceras i smabolag_notis.json).

  python smabolag_papper.py [--prov]   # --prov: skriver inget tillstånd och skickar inga notiser
"""
import argparse, json, os, subprocess, sys
from datetime import date
from pathlib import Path
import numpy as np
import pandas as pd
import smabolag_lib as L

ap = argparse.ArgumentParser()
ap.add_argument("--prov", action="store_true")
a = ap.parse_args()

TOPP, KOSTNAD = 10, 0.005
EXTRA_EVEBIT = 15   # utöver de 10 bästa: alla godkända med EV/EBIT högst 15 och positivt fritt kassaflöde (Wilhelm 2026-12-24)
START = pd.Timestamp("2026-12-23")
STATE = Path("smabolag_papper.json")
NOTIS = Path("smabolag_notis.json")
LANK = os.environ.get("SMABOLAG_LANK", "")

R, namn_api = L.las_rapporter()
BG = L.las_blankning()
tm = pd.read_csv("ticker_map.csv")
tm = tm[tm.Status.isin(["ok", "manuell"]) & tm.Ticker.astype(str).str.endswith(".ST")].drop_duplicates("ISIN")
isin2t = dict(zip(tm.ISIN, tm.Ticker))
isin2n = dict(zip(tm.ISIN, tm.Bolag))
bi = pd.read_csv("bolagsinfo.csv", dtype=str).set_index("ticker") if Path("bolagsinfo.csv").exists() else pd.DataFrame()
def info(t, k):
    try:
        v = bi.at[t, k]; return v if isinstance(v, str) else ""
    except Exception: return ""

k = pd.concat([pd.read_csv("kurser.csv"), pd.read_csv("kurser_extra.csv")]).drop_duplicates(["Datum", "Ticker"], keep="last")
k["Datum"] = pd.to_datetime(k.Datum)
P = k.pivot(index="Datum", columns="Ticker", values="Stang").sort_index()
V = k.assign(o=k.Stang * k.Volym).pivot(index="Datum", columns="Ticker", values="o").reindex(P.index)
# senaste kursdag med normal täckning (minst 60 % av bolagen dagen innan)
antal = P.notna().sum(axis=1)
t = antal[antal >= 0.6 * antal.shift(1).fillna(antal)].index.max()
P = P.loc[:t]; V = V.loc[:t]
oms60 = V.tail(60).median()
idx = P["^OMXSPI"].dropna() if "^OMXSPI" in P else pd.Series(dtype=float)

sp = pd.read_csv("splits.csv", parse_dates=["Datum"]) if Path("splits.csv").exists() else pd.DataFrame(columns=["Datum", "Ticker", "Faktor"])
def splitf(tk, efter):
    s = sp[(sp.Ticker == tk) & (sp.Datum > efter)]
    return float(np.prod(s.Faktor)) if len(s) else 1.0

FI = L.las_fi_total(t)
def blank_nu(isin): return L.blankat_nu(FI, BG, isin, t, namn_api.get(isin), isin2n.get(isin))

# ---------- dagens urval ----------
obs = []
for isin, g in R[R.kand <= t].groupby("isin"):
    tk = isin2t.get(isin)
    if tk is None or tk not in P: continue
    s = P[tk].dropna()
    if s.empty or (t - s.index[-1]).days > 7: continue
    if info(tk, "sektor") in ("Financial Services", "Real Estate"): continue
    o = L.observation(g, t, s.iloc[-1], oms60.get(tk, np.nan), splitf(tk, g.pslut.iloc[-1]))
    if o is None: continue
    o.update(isin=isin, tk=tk, namn=namn_api.get(isin, tk), blank=blank_nu(isin))
    obs.append(o)
O = pd.DataFrame(obs).sort_values("oms", ascending=False).drop_duplicates("tk")
near = O[O.mcap.between(0.6 * L.MCAP_MIN, 1.3 * L.MCAP_MAX) & (O.oms >= 0.5 * L.MINOMS)]
U = O[O.mcap.between(L.MCAP_MIN, L.MCAP_MAX) & (O.oms >= L.MINOMS) & (O.rev >= L.MINREV)]
# bolag med pågående uppköpsbud m.m. (handunderhållet): kursen styrs av budet, inte av värderingen
UTESLUT = json.loads(Path("smabolag_uteslut.json").read_text()) if Path("smabolag_uteslut.json").exists() else {}
U = L.rangordna(U)
U["uteslut"] = U.tk.map(lambda x: UTESLUT.get(x, ""))
U.loc[U.uteslut != "", "ok"] = False
U = U.sort_values(["ok", "vrank"], ascending=[False, True])
ok = U[U.ok]
topp = pd.concat([ok.head(TOPP), ok[(ok.ev_ebit <= EXTRA_EVEBIT) & (ok.fcf_ev > 0)]]).drop_duplicates("tk")

# ---------- papperet ----------
st = json.loads(STATE.read_text()) if STATE.exists() else {"start": str(START.date()), "ombal": []}
ombal = st["ombal"]
nytt = None
if not ombal or pd.Timestamp(ombal[-1]["datum"]).to_period("M") != t.to_period("M"):
    gamla = {h["tk"] for h in ombal[-1]["innehav"]} if ombal else set()
    nytt = {"datum": str(t.date()),
            "innehav": [{"tk": r.tk, "namn": r.namn, "kurs": round(float(r.pris), 4)} for r in topp.itertuples()],
            "alla": [{"tk": r.tk, "kurs": round(float(r.pris), 4)} for r in U.itertuples()],
            "in": sorted({r.tk for r in topp.itertuples()} - gamla), "ut": sorted(gamla - {r.tk for r in topp.itertuples()})}
    ombal = ombal + [nytt]

def kurva(nyckel, kostnad):
    """Värdeserie från första ombalanseringen till t: köp och behåll inom månaden, lika vikt vid varje ombalansering."""
    ut, v, prev = [], 1.0, set()
    for i, ob in enumerate(ombal):
        d0 = pd.Timestamp(ob["datum"]); d1 = pd.Timestamp(ombal[i + 1]["datum"]) if i + 1 < len(ombal) else t
        hold = ob[nyckel]
        if not hold: continue
        tks = [h["tk"] for h in hold]
        if kostnad:
            v *= 1 - KOSTNAD * len(set(tks) - prev) / len(tks)
        prev = set(tks)
        bas = np.array([h["kurs"] for h in hold])
        seg = P.loc[d0:d1, [x for x in tks]].ffill()
        for x in tks:
            if x not in seg: seg[x] = np.nan
        seg = seg[tks].ffill().fillna(pd.Series(bas, index=tks))
        rel = (seg.values / bas).mean(axis=1) * v
        for d, r in zip(seg.index, rel):
            if ut and ut[-1][0] == d: ut[-1] = (d, r)
            else: ut.append((d, r))
        v = rel[-1]
    return pd.Series({d: r for d, r in ut})

ks = kurva("innehav", True); ka = kurva("alla", False)
start = pd.Timestamp(ombal[0]["datum"])
ki = idx.loc[start:] / idx.loc[start:].iloc[0] if len(idx.loc[start:]) else pd.Series(dtype=float)
K = pd.concat([ks.rename("strategi"), ka.rename("alla"), ki.rename("omxspi")], axis=1).ffill().dropna(how="all")

# ---------- innehav nu ----------
sist = ombal[-1]
innehav = []
for h in sist["innehav"]:
    s = P[h["tk"]].dropna() if h["tk"] in P else pd.Series(dtype=float)
    nu = float(s.iloc[-1]) if len(s) else h["kurs"]
    r = U[U.tk == h["tk"]]
    innehav.append({"tk": h["tk"], "namn": h.get("namn", h["tk"]), "in": h["kurs"], "nu": round(nu, 2),
                    "pct": round((nu / h["kurs"] - 1) * 100, 1),
                    "kvar": bool(len(ok[ok.tk == h["tk"]]) and h["tk"] in set(topp.tk)),
                    "rang": int(ok.reset_index().index[ok.reset_index().tk == h["tk"]][0]) + 1 if h["tk"] in set(ok.tk) else None,
                    "nasta": info(h["tk"], "nasta_rapport")})

def rad(r):
    return {"tk": r.tk, "namn": r.namn, "mcap": round(r.mcap / 1e9, 2), "ev_ebit": None if pd.isna(r.ev_ebit) else round(r.ev_ebit, 1),
            "fcf_ev": None if pd.isna(r.fcf_ev) else round(r.fcf_ev * 100, 1), "marg": None if pd.isna(r.marginal) else round(r.marginal * 100, 1),
            "nd": round(r.nd / 1e6), "blank": round(r.blank, 2), "svag": bool(r.svag), "kval": bool(r.kval), "ok": bool(r.ok),
            "senaste": r.senaste, "oms": round(r.oms / 1e6, 1), "nasta": info(r.tk, "nasta_rapport"), "bransch": info(r.tk, "bransch"),
            "papper": r.tk in {h["tk"] for h in sist["innehav"]}, "uteslut": r.uteslut}

# kursserier för innehaven (ett år, dagliga stängningar) och 200-dagarssnitt
kurser_inn = {}
for h in sist["innehav"]:
    if h["tk"] not in P: continue
    s_ = P[h["tk"]].dropna()
    m200 = s_.rolling(200, min_periods=150).mean()
    s1 = s_.loc[t - pd.Timedelta(days=365):]
    kurser_inn[h["tk"]] = [[str(d.date()), round(float(v), 3), None if pd.isna(m200.get(d)) else round(float(m200[d]), 3)]
                           for d, v in s1.items()]

# ---------- fördjupning per innehav ----------
analys_pre = json.loads(Path("smabolag_analys.json").read_text()) if Path("smabolag_analys.json").exists() else {}
ih = pd.read_csv("insiderhandel.csv", low_memory=False) if Path("insiderhandel.csv").exists() else pd.DataFrame()
if len(ih):
    ih["Publiceringsdatum"] = pd.to_datetime(ih.Publiceringsdatum, errors="coerce")
    ih = ih[ih.Karaktär.isin(["Förvärv", "Avyttring"]) & (ih.Instrumenttyp == "Aktie") & (ih.Publiceringsdatum > t - pd.Timedelta(days=365))]
    ih["Belopp"] = pd.to_numeric(ih.Volym, errors="coerce") * pd.to_numeric(ih.Pris, errors="coerce")
fordj = {}
for h in sist["innehav"]:
    tk = h["tk"]; rr = U[U.tk == tk]
    isin = rr["isin"].iloc[0] if len(rr) else next((i for i, x in isin2t.items() if x == tk), None)
    g = R[R["isin"] == isin].sort_values("qn") if isin else R.iloc[:0]
    def mk(x): return None if pd.isna(x) else round(float(x) / 1e6, 1)
    kv = []
    for r in g[g.ar >= 2022].itertuples():
        nd_ = sum(0 if pd.isna(v) else v for v in [r.short_term_debt, r.long_term_debt]) - (0 if pd.isna(r.cash_and_equivalents) else r.cash_and_equivalents)
        kv.append({"p": r.period, "oms": mk(r.revenue), "ebit": mk(r.operating_income),
                   "marg": None if not r.revenue or pd.isna(r.operating_income) else round(r.operating_income / r.revenue * 100, 1),
                   "fcf": mk(r.free_cash_flow), "nd": mk(nd_), "kassa": mk(r.cash_and_equivalents)})
    # egen värderingshistorik: EV/EBIT vid varje rapportdatum (bara siffror kända då)
    evh = []
    if tk in P:
        sp_ = P[tk].dropna()
        for r in g.itertuples():
            d = r.kand
            if pd.isna(d) or d < pd.Timestamp("2022-09-01") or d > t: continue
            s_ = sp_.loc[:d]
            if s_.empty: continue
            o = L.observation(g[g.kand <= d], d, s_.iloc[-1], np.nan, splitf(tk, r.pslut))
            if o and o["ebit"] > 0: evh.append([str(d.date()), round(o["ev"] / o["ebit"], 1)])
    # jämförbara: samma Yahoo-sektor i urvalet (eller samma bransch om finns)
    sek = info(tk, "sektor"); br = info(tk, "bransch")
    A = O[O.tk != tk].copy()
    A["ev_ebit"] = np.where(A.ebit > 0, A.ev / A.ebit, np.nan)
    A["br"] = A.tk.map(lambda x: info(x, "bransch")); A["sek"] = A.tk.map(lambda x: info(x, "sektor"))
    egna = (analys_pre.get(tk) or {}).get("jamfor") or []
    jf = A[A.tk.isin(egna)] if egna else A[A.br == br]
    if not egna and len(jf) < 3: jf = pd.concat([jf, A[(A.sek == sek) & (A.br != br) & A.mcap.between(1e8, 2e10)]])
    jf = jf.drop_duplicates("namn")
    jf = jf.assign(samma=(jf.tk.isin(egna)) if egna else (jf.br == br)).sort_values(["samma", "mcap"], ascending=[False, False]).head(8)
    peers = [{"tk": r.tk, "namn": r.namn, "ev_ebit": None if pd.isna(r.ev_ebit) else round(r.ev_ebit, 1),
              "marg": None if pd.isna(r.marginal) else round(r.marginal * 100, 1), "mcap": round(r.mcap / 1e9, 2),
              "br": r.br} for r in jf.itertuples()]
    nsamma = int(jf.samma.sum())
    pv = [x["ev_ebit"] for x, sm in zip(peers, jf.samma) if (sm or nsamma < 2) and x["ev_ebit"] is not None and 0 < x["ev_ebit"] < 60]
    sekt_med = float(np.median(pv)) if pv else np.nan
    # insyn senaste 12 mån
    ins = []
    if len(ih) and isin:
        x = ih[ih.ISIN == isin].copy()
        x["namn"] = x["Person i ledande ställning"].astype(str); x["d"] = x.Publiceringsdatum.dt.date.astype(str)
        x = x.groupby(["d", "namn", "Befattning", "Karaktär"], as_index=False).agg(kr=("Belopp", "sum"), pris=("Pris", "mean"))
        for r in x.sort_values("d", ascending=False).itertuples():
            ins.append({"d": r.d, "namn": r.namn.title(), "roll": str(r.Befattning).replace("\xa0", " ")[:40],
                        "typ": "köp" if r.Karaktär == "Förvärv" else "sälj", "kr": None if pd.isna(r.kr) else round(r.kr),
                        "pris": None if pd.isna(r.pris) else round(float(r.pris), 2)})
    insk = sum(i["kr"] or 0 for i in ins if i["typ"] == "köp"); inss = sum(i["kr"] or 0 for i in ins if i["typ"] == "sälj")
    # blankning: FI:s total nu, innehavare över 0,5 % per månadsslut senaste två åren och nuvarande innehavare
    bl, nu_bl = [], []
    b = BG.get(isin)
    if b is not None:
        for d in pd.date_range(t - pd.Timedelta(days=730), t, freq="ME").append(pd.DatetimeIndex([t])):
            bl.append([str(d.date()), round(L.blankat(BG, isin, d), 2)])
        sb = b[b.datum <= t].groupby("holder").agg(pct=("pct", "last"), datum=("datum", "last"))
        nu_bl = [{"namn": k, "pct": round(v.pct, 2), "d": str(v.datum.date())} for k, v in sb[sb.pct > 0.5].sort_values("pct", ascending=False).iterrows()]
    sist_r = g.iloc[-1] if len(g) else None
    fordj[tk] = {"kv": kv[-20:], "evhist": evh, "peers": peers, "sektor": sek, "bransch": br,
                 "jf_median": None if pd.isna(sekt_med) else round(float(sekt_med), 1),
                 "insyn": ins[:15], "insyn_kop": round(insk), "insyn_salj": round(inss), "blank": bl, "blank_nu": nu_bl, "blank_tot": round(blank_nu(isin), 2),
                 "bas": {"pris": round(float(rr.pris.iloc[0]), 2) if len(rr) else None,
                         "aktier": None if sist_r is None or pd.isna(sist_r.shares_outstanding) else float(sist_r.shares_outstanding) * splitf(tk, sist_r.pslut),
                         "nd_mkr": round(float(rr.nd.iloc[0]) / 1e6, 1) if len(rr) else None,
                         "ebit_ttm": round(float(rr.ebit.iloc[0]) / 1e6, 1) if len(rr) else None,
                         "ev_ebit": None if not len(rr) or pd.isna(rr.ev_ebit.iloc[0]) else round(float(rr.ev_ebit.iloc[0]), 1)}}

analys = json.loads(Path("smabolag_analys.json").read_text()) if Path("smabolag_analys.json").exists() else {}
manad = (t + pd.offsets.MonthBegin(1)).date()
data = {
    "datum": str(t.date()), "start": ombal[0]["datum"], "ombal_senast": sist["datum"], "nasta_ombal": f"första handelsdagen i {manad:%Y-%m}",
    "antal_urval": len(U), "antal_ok": len(ok),
    "kurva": [[str(d.date()), None if pd.isna(r.strategi) else round(r.strategi, 5), None if pd.isna(r.alla) else round(r.alla, 5),
               None if pd.isna(r.omxspi) else round(r.omxspi, 5)] for d, r in K.iterrows()],
    "innehav": innehav, "lista": [rad(r) for r in U.head(25).itertuples()],
    "ombal": [{"datum": o["datum"], "in": o.get("in", []), "ut": o.get("ut", [])} for o in ombal],
    "analys": analys, "kurser": kurser_inn, "fordj": fordj,
}
Path("smabolag.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
mall = Path("smabolag_mall.html").read_text(encoding="utf-8")
Path("smabolag.html").write_text(mall.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False)), encoding="utf-8")
Path("smabolag_universum.txt").write_text("\n".join(sorted(set(near["isin"]) | set(U["isin"]))) + "\n")
s_, a_, i_ = (K.iloc[-1] - 1) * 100 if len(K) else (0, 0, 0)
print(f"Småbolag {t.date()}: urval {len(U)}, godkända {len(ok)}, papper sedan {ombal[0]['datum']}: "
      f"strategi {s_:+.1f} %, alla småbolag {a_:+.1f} %, OMXSPI {i_:+.1f} %. Universum för rapporter: {len(set(near['isin']) | set(U['isin']))}.")

if not a.prov:
    STATE.write_text(json.dumps({"start": st["start"], "ombal": ombal}, ensure_ascii=False, indent=1))
    if nytt and len(ombal) > 1 and os.environ.get("NTFY_TOPIC", "").strip():
        skickat = set(json.loads(NOTIS.read_text())) if NOTIS.exists() else set()
        nid = f"ombal-{nytt['datum']}"
        if nid not in skickat:
            text = (f"Papperet ombalanserat {nytt['datum']}. In: {', '.join(x.replace('.ST','') for x in nytt['in']) or 'inga'}. "
                    f"Ut: {', '.join(x.replace('.ST','') for x in nytt['ut']) or 'inga'}. Sedan start {s_:+.1f} % mot alla småbolag {a_:+.1f} %.")
            res = subprocess.run([sys.executable, "notis.py", "--sida", text, "--titel", "Småbolagsscreen: ny månad",
                                  "--lank", LANK, "--knapp", "Öppna Småbolagsscreen", "--prio", "3"])
            if res.returncode == 0:
                skickat.add(nid); NOTIS.write_text(json.dumps(sorted(skickat)))

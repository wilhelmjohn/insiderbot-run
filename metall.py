"""Metallkollen: guld, silver och gruvbolag (upplägg 2027-01-02, projektdokumentet claude/gruvbolag-signaltest.md).

  python metall.py [--prov]

Visar:
  * läget för guld och silver (trend mot MA50/MA200, RSI(9), avstånd från 1-årstopp, guld/silver-kvot)
  * fallmätaren: hur långt guld, silver, gruvfonder och några bolag ligger från sin 1-årstopp mot gränsen som höll i testet
  * nio bolag och GDX med kurs, trend och avstånd från topp
  * papperstest "Fallsignalen": köp GDX vid nästa dags öppning när GDX stänger minst 30 % under sin 1-årstopp,
    håll 60 börsdagar, sälj vid öppning. Ligger signalen kvar köps en ny affär direkt. Inget stopp
    (nedgångarna är korta och våldsamma, ett snävt stopp löses ut i onödan). 0,2 % kostnad per köp och sälj.
    Facit från 2007, papperstest från 2027-01-04.
  * egna positioner från metall_positioner.json: [{"ticker","namn","antal","kurs","datum","stopp"}]
Notiser via notis.py (vad som skickats sparas i metall_notis.json):
  köp/sälj i papperstestet, fallsignalen startar eller slutar, ett instrument i fallmätaren går under sin gräns,
  PAAS/HL/AG stänger över MA50 (första tecknet på vändning efter fallet), egna positioner under stopp.
Skriver metall.json och metall.html (från metall_mall.html).
"""
import argparse, json, os, subprocess, sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

LANK = os.environ.get("METALL_LANK", "https://claude.ai/artifact/NfwAu4Mh6HpBKd3E9psmH2")
STATE = Path("metall_notis.json")
POS = Path("metall_positioner.json")
TROSKEL, HALL, KOST = 0.30, 60, 0.002
FACIT_FRAN, PAPPER_FRAN = "2007-06-01", "2027-01-04"
BOLAG = [  # ticker, namn, typ
    ("PAAS", "Pan American Silver", "Silver"), ("AG", "First Majestic Silver", "Silver"), ("HL", "Hecla Mining", "Silver"),
    ("LUG.ST", "Lundin Gold", "Guld"), ("NEM", "Newmont", "Guld"), ("AEM", "Agnico Eagle", "Guld"), ("B", "Barrick", "Guld"),
    ("WPM", "Wheaton Precious Metals", "Streaming"), ("FNV", "Franco-Nevada", "Streaming"), ("GDX", "VanEck Gold Miners (GDX)", "Fond"),
]
MA50_NOTIS = ("PAAS", "HL", "AG")

ap = argparse.ArgumentParser()
ap.add_argument("--prov", action="store_true")
a = ap.parse_args()


def hamta(tk, start="2005-01-01"):
    h = yf.Ticker(tk).history(start=start, auto_adjust=True)
    h.index = h.index.tz_localize(None).normalize()
    return h[["Open", "High", "Low", "Close"]].dropna()


def rsi(s, n):
    d = s.diff(); u = d.clip(lower=0).ewm(alpha=1 / n).mean(); w = (-d.clip(upper=0)).ewm(alpha=1 / n).mean()
    return 100 - 100 / (1 + u / w)


ds = lambda t: t.strftime("%Y-%m-%d")
r4 = lambda x, d=4: None if x is None or pd.isna(x) else round(float(x), d)

gold, silv = hamta("GC=F")["Close"], hamta("SI=F")["Close"]
px = {tk: hamta(tk) for tk, _, _ in BOLAG}


def trend(s):
    s = s.dropna()
    m50, m200 = s.rolling(50).mean(), s.rolling(200).mean()
    top = s.rolling(252, min_periods=60).max()
    return {"kurs": r4(s.iloc[-1], 2), "d1": r4(s.iloc[-1] / s.iloc[-2] - 1), "d20": r4(s.iloc[-1] / s.iloc[-21] - 1),
            "ar": r4(s.iloc[-1] / s.iloc[-253] - 1) if len(s) > 253 else None,
            "ma50": r4(m50.iloc[-1], 2), "ma200": r4(m200.iloc[-1], 2),
            "vs50": r4(s.iloc[-1] / m50.iloc[-1] - 1), "vs200": r4(s.iloc[-1] / m200.iloc[-1] - 1),
            "ma50_upp": bool(m50.iloc[-1] > m50.iloc[-21]), "rsi9": r4(rsi(s, 9).iloc[-1], 1), "rsi14": r4(rsi(s, 14).iloc[-1], 1),
            "topp": r4(top.iloc[-1], 2), "franTopp": r4(s.iloc[-1] / top.iloc[-1] - 1)}


G, S_ = trend(gold), trend(silv)
kv = (gold / silv).dropna()
idag = ds(max(gold.index[-1], silv.index[-1], px["GDX"].index[-1]))

# ---- papperstest och facit: GDX −30 % från 1-årstopp ----
gdx = px["GDX"]
c, o = gdx.Close, gdx.Open
top = c.rolling(252, min_periods=200).max()
sig = (c / top <= 1 - TROSKEL) & top.notna()
dagar = list(c.index); N = len(dagar)
ci, oi, si = c.values, o.values, sig.values
affarer, inne, start_i, vantar = [], False, None, False
expo = np.zeros(N)   # 1 = GDX under dagen i
dagret = np.zeros(N)
for i in range(N):
    if vantar:                             # köp vid öppning i dag
        inne, start_i, vantar = True, i, False
        ent = oi[i]
        dagret[i] = ci[i] / ent * (1 - KOST) - 1
        expo[i] = 1
        affarer.append({"start": ds(dagar[i]), "kop": round(float(ent), 2), "slut": None, "salj": None, "dagar": 0, "resultat": None})
    elif inne:
        held = i - start_i
        if held >= HALL:                   # sälj vid öppning i dag
            ut_ = oi[i] * (1 - KOST)
            dagret[i] = ut_ / ci[i - 1] - 1
            af = affarer[-1]; af.update(slut=ds(dagar[i]), salj=round(float(oi[i]), 2), dagar=held,
                                        resultat=round(float(ut_ / (af["kop"] * (1 + KOST)) - 1), 4))
            inne = False
            if si[i - 1]:                  # signalen låg kvar i går: köp direkt igen (samma öppning, ingen extra kostnad räknas)
                inne, start_i = True, i
                dagret[i] = ci[i] / oi[i] - 1
                expo[i] = 1
                affarer.append({"start": ds(dagar[i]), "kop": round(float(oi[i]), 2), "slut": None, "salj": None, "dagar": 0, "resultat": None})
        else:
            dagret[i] = ci[i] / ci[i - 1] - 1
            expo[i] = 1
    if not inne and not vantar and si[i] and i + 1 <= N:
        vantar = True
af = affarer[-1] if affarer else None
if af and af["slut"] is None:
    af["dagar"] = N - 1 - dagar.index(pd.Timestamp(af["start"]))
    af["resultat"] = round(float(ci[-1] / (af["kop"] * (1 + KOST)) - 1), 4)
    af["kvar"] = HALL - af["dagar"]

idx = pd.DatetimeIndex(dagar)
R = pd.DataFrame({"sig": dagret, "gdx": c.pct_change().fillna(0).values,
                  "guld": gold.reindex(idx).ffill().pct_change().fillna(0).values}, index=idx)
m = idx >= pd.Timestamp(FACIT_FRAN)
Rm = R[m]; E = (1 + Rm).cumprod()
yrs = len(Rm) / 252


def nyck(k):
    e = E[k].values; s = Rm[k]
    y = (1 + s).groupby(s.index.year).prod() - 1
    return {"ar": r4(e[-1] ** (1 / yrs) - 1), "dd": r4((e / np.maximum.accumulate(e) - 1).min()),
            "sharpe": r4(s.mean() * 252 / (s.std() * 252 ** .5), 2), "samsta_ar": r4(y.min()), "forlustar": int((y < 0).sum())}


ta = np.array([x["resultat"] for x in affarer if x["slut"] and x["start"] >= FACIT_FRAN])
facit = {"fran": FACIT_FRAN, "ar_antal": round(yrs, 1), "sig": {**nyck("sig"), "affarer": int(len(ta)), "vinst": r4((ta > 0).mean(), 3),
         "snitt": r4(ta.mean()), "median": r4(np.median(ta)), "samsta": r4(ta.min()), "basta": r4(ta.max()),
         "inne": r4(expo[m].mean(), 3)}, "gdx": nyck("gdx"), "guld": nyck("guld")}
arlista = [[int(y), *[r4(v) for v in x[["sig", "gdx", "guld"]]]] for y, x in ((1 + Rm).groupby(Rm.index.year).prod() - 1).iterrows()]
kurva = [[ds(t), *[r4(v) for v in E.loc[t, ["sig", "gdx", "guld"]]]] for t in E.index[::5]]
kurva.append([ds(E.index[-1]), *[r4(v) for v in E.iloc[-1][["sig", "gdx", "guld"]]]])
# papperstest från PAPPER_FRAN
pm = idx >= pd.Timestamp(PAPPER_FRAN)
papper = None
if pm.any():
    Pp = (1 + R[pm]).cumprod()
    papper = {"fran": PAPPER_FRAN, "kurva": [[ds(t), r4(x.sig), r4(x.gdx), r4(x.guld)] for t, x in Pp.iterrows()],
              "affarer": [x for x in affarer if x["start"] >= PAPPER_FRAN or (x["slut"] is None)]}
else:
    papper = {"fran": PAPPER_FRAN, "kurva": [], "affarer": [x for x in affarer if x["slut"] is None]}

vantar_kop = bool(vantar)
lage_sig = {"aktiv": bool(si[-1]), "franTopp": r4(ci[-1] / top.iloc[-1] - 1), "topp": r4(top.iloc[-1], 2),
            "grans": r4(top.iloc[-1] * (1 - TROSKEL), 2), "inne": bool(af and af["slut"] is None), "kop_imorgon": vantar_kop,
            "salj_imorgon": bool(af and af["slut"] is None and af["dagar"] >= HALL - 1),
            "sedan": None}
if si[-1]:
    j = N - 1
    while j > 0 and si[j - 1]:
        j -= 1
    lage_sig["sedan"] = ds(dagar[j])

# ---- fallmätaren (test 2 jan 2027: 60 börsdagar efter första dagen under gränsen, tillfällen utan överlapp) ----
FALL = [  # ticker, namn, gräns, testresultat, betyg
    ("GDX", "Guldgruvor (GDX)", 0.30, "+8,8 % på 60 dagar mot +2,6 % normalt, 26 tillfällen, bättre än 96 % av slumpade köpdagar. Papperstestet följer den här.", "bast"),
    ("SIL", "Silvergruvor (SIL)", 0.40, "+9,4 % mot +2,9 %, 14 tillfällen, bättre än 86 %. Vid −50 %: +24 %, 5 tillfällen.", "bra"),
    ("SI=F", "Silver", 0.30, "+5,8 % mot +3,6 %, 24 tillfällen, bättre än 76 %. Sämsta −28 %.", "ok"),
    ("NEM", "Newmont", 0.40, "+14,8 % mot +3,3 %, 11 tillfällen, bättre än 98 %, men medianen bara +0,7 %.", "ok"),
    ("PAAS", "Pan American Silver", 0.50, "+24 % mot +4,5 %, 14 tillfällen, men medianen +8 % och sämsta −42 %.", "vild"),
    ("HL", "Hecla Mining", 0.50, "+22 % mot +5,7 %, 24 tillfällen, men medianen +8,5 % och sämsta −65 %.", "vild"),
    ("GC=F", "Guld", 0.20, "+3,9 % mot +2,7 %, 11 tillfällen, bättre än 67 %. Guld faller sällan mer än 20 %.", "svag"),
]
fallserier = {"GC=F": gold, "SI=F": silv}
signaler = []
for tk, namn, gr, test, betyg in FALL:
    s = fallserier[tk] if tk in fallserier else (px[tk]["Close"] if tk in px else hamta(tk)["Close"])
    s = s.dropna(); tp = s.rolling(252, min_periods=200).max()
    ft = float(s.iloc[-1] / tp.iloc[-1] - 1)
    j = len(s) - 1; sedan = None
    if ft <= -gr:
        while j > 0 and s.iloc[j - 1] / tp.iloc[j - 1] - 1 <= -gr:
            j -= 1
        sedan = ds(s.index[j])
    signaler.append({"id": tk, "namn": namn, "grans": gr, "franTopp": r4(ft), "aktiv": ft <= -gr, "sedan": sedan,
                     "kurs": r4(s.iloc[-1], 2), "topp": r4(tp.iloc[-1], 2), "nivå": r4(tp.iloc[-1] * (1 - gr), 2),
                     "kvar": r4((1 - gr) / (1 + ft) - 1), "test": test, "betyg": betyg})
gs = float(kv.iloc[-1])

# ---- vändning: hävstångssignal och förvarningar (test 2 jan 2027, hav.py och tidig.py) ----
def ma50_lage(s, fallgrans=0.30):
    s = s.dropna(); m = s.rolling(50).mean(); tp = s.rolling(252, min_periods=200).max()
    ft = float(s.iloc[-1] / tp.iloc[-1] - 1); over = bool(s.iloc[-1] > m.iloc[-1])
    j = len(s) - 1
    while over and j > 0 and s.iloc[j - 1] > m.iloc[j - 1]:
        j -= 1
    return {"kurs": r4(s.iloc[-1], 2), "ma50": r4(m.iloc[-1], 2), "vs50": r4(s.iloc[-1] / m.iloc[-1] - 1), "franTopp": r4(ft),
            "ifall": ft <= -fallgrans, "over": over, "sedan": ds(s.index[j]) if over else None,
            "aktiv": bool(over and ft <= -fallgrans)}
gsr = (silv / gold).dropna()
vand = [
    {"id": "v_GDX", "namn": "GDX över MA50 efter fall på 30 %", "typ": "havstang", **ma50_lage(px["GDX"]["Close"]),
     "test": "Hävstångssignalen. 2x i 20 dagar: snitt +16 %, median +23 %, 11 av 16 plus, sämsta −33 % (2008–2022). Utan hävstång +8 %."},
    {"id": "v_SI", "namn": "Silver över MA50 efter fall på 30 %", "typ": "forvarning", **ma50_lage(silv),
     "test": "Förvarning för GDX, kommer något tidigare. GDX 2x i 20 dagar: median +13 %, 9 av 14 plus, sämsta −31 %."},
    {"id": "v_SG", "namn": "Silver starkare än guld (kvot över MA50)", "typ": "forvarning", **ma50_lage(gsr, 9.9),
     "test": "Tidigast av de tester som höll, när GDX är i fall. GDX 2x i 20 dagar: median +5 %, sämsta −14 % men dipp −43 %."},
]
vand[2]["ifall"] = bool(signaler[0]["aktiv"]); vand[2]["aktiv"] = bool(vand[2]["over"] and signaler[0]["aktiv"])
vand[2]["kurs"] = r4(gsr.iloc[-1], 4); vand[2]["ma50"] = r4(gsr.rolling(50).mean().iloc[-1], 4)

# ---- hävstångsaffären: GDX ≥ 30 % under topp och stänger över MA50 → 2x från nästa öppning i 20 börsdagar ----
HH, HL_, HF = 20, 2.0, 0.02
m50g = c.rolling(50).mean()
hsig = ((c / top - 1 <= -TROSKEL) & (c > m50g) & (c.shift(1) <= m50g.shift(1))).fillna(False).values
hav, i = [], 0
while i < N:
    if hsig[i]:
        if i + 1 >= N:
            hav.append({"signal": ds(dagar[i]), "start": None, "kop": None, "slut": None, "salj": None, "dagar": 0,
                        "res1": None, "res2": None, "signalkurs": r4(ci[i], 2)})
            break
        e = i + 1; ent = oi[e]; k = min(e + HH, N - 1)
        slut = e + HH < N
        path = np.r_[ci[e] / ent, ci[e + 1:k + 1] / ci[e:k]] if not slut else np.r_[ci[e] / ent, ci[e + 1:e + HH] / ci[e:e + HH - 1], oi[e + HH] / ci[e + HH - 1]]
        r2 = float(np.prod(1 + HL_ * (path - 1) - (HL_ - 1) * HF / 252) * (1 - KOST) ** 2 - 1)
        ex = oi[e + HH] if slut else ci[-1]
        hav.append({"signal": ds(dagar[i]), "start": ds(dagar[e]), "kop": r4(ent, 2), "slut": ds(dagar[e + HH]) if slut else None,
                    "salj": r4(ex, 2) if slut else None, "dagar": HH if slut else N - 1 - e + 1,
                    "res1": r4(ex / ent * (1 - KOST) ** 2 - 1), "res2": r4(r2), "signalkurs": r4(ci[i], 2)})
        i = e + HH if slut else N
    else:
        i += 1
ha = hav[-1] if hav else None
hlage = {"lage": "ute"}
if ha and ha["start"] is None:
    hlage = {"lage": "kop", **ha}
elif ha and ha["slut"] is None:
    kvar = HH - ha["dagar"]
    slutdatum = ds(pd.bdate_range(dagar[-1], periods=kvar + 2)[-1])
    hlage = {"lage": "salj" if kvar <= 0 else "inne", "kvar": max(kvar, 0), "slut_ca": slutdatum, **ha}
hfacit = [x for x in hav if x["slut"]]

bolag = []
for tk, namn, typ in BOLAG:
    t = trend(px[tk]["Close"]); t.update(ticker=tk, namn=namn, typ=typ, valuta="SEK" if tk.endswith(".ST") else "USD")
    bolag.append(t)

# ---- egna positioner ----
pos = json.loads(POS.read_text()) if POS.exists() else []
egna = []
for p in pos:
    tk = p["ticker"]
    try:
        s = px[tk]["Close"] if tk in px else hamta(tk, "2025-01-01")["Close"]
        k = float(s.iloc[-1])
    except Exception:
        k = None
    egna.append({**p, "nu": r4(k, 2), "res": r4(k / p["kurs"] - 1) if k else None,
                 "under_stopp": bool(k is not None and p.get("stopp") and k <= p["stopp"])})

n2 = 520
ser_idx = idx[-n2:]
gser = gold.reindex(ser_idx).ffill(); sser = silv.reindex(ser_idx).ffill()
g200 = gold.rolling(200).mean().reindex(ser_idx).ffill(); s200 = silv.rolling(200).mean().reindex(ser_idx).ffill()
serie = [[ds(t), r4(gser[t], 1), r4(sser[t], 2), r4(g200[t], 1), r4(s200[t], 2), r4(ci[i], 2), r4(top.iloc[i] * (1 - TROSKEL), 2),
          int(expo[i] > 0), int(si[i])] for i, t in zip(range(N - n2, N), ser_idx)]

ut = {"uppdaterad": idag, "guld": G, "silver": S_, "kvot": {"nu": r4(gs, 1), "snitt2": r4(kv[-504:].mean(), 1)},
      "fall": lage_sig, "signaler": signaler, "vand": vand, "hav": {"lage": hlage, "affarer": hav[-10:], "n": len(hfacit), "plus": sum(1 for x in hfacit if x["res2"] > 0)}, "bolag": bolag, "egna": egna, "facit": facit, "ar": arlista, "kurva": kurva,
      "papper": papper, "affarer": affarer[-14:], "serie": serie,
      "regler": {"troskel": TROSKEL, "hall": HALL, "kost": KOST}}
print(json.dumps({"uppdaterad": idag, "fall": lage_sig, "guld": {k: G[k] for k in ("kurs", "vs200", "rsi9")},
                  "silver": {k: S_[k] for k in ("kurs", "vs200", "rsi9")}, "kvot": gs, "facit": facit["sig"]}, ensure_ascii=False))
if a.prov:
    sys.exit(0)
Path("metall.json").write_text(json.dumps(ut, ensure_ascii=False, indent=1))
mall = Path("metall_mall.html")
if mall.exists():
    Path("metall.html").write_text(mall.read_text(encoding="utf-8").replace(
        "/*__DATA__*/null", json.dumps(ut, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8")

# ---- notiser ----
st = json.loads(STATE.read_text()) if STATE.exists() else {}
forsta = not st
nf = lambda x, d=1: f"{x:.{d}f}".replace(".", ",")
pc = lambda x: f"{x * 100:+.1f} %".replace(".", ",").replace("-", "−")
msgs = []
def lagra(nyckel, varde, titel, text, prio=3):
    if st.get(nyckel) != varde:
        if not forsta and titel:
            msgs.append((titel, text, prio))
        st[nyckel] = varde

if vantar_kop:
    lagra("kop", idag, "Metall: köp GDX i morgon",
          f"GDX har stängt {pc(lage_sig['franTopp'])} från 1-årstoppen {nf(lage_sig['topp'], 2)}. Papperstestet köper vid öppning och håller {HALL} börsdagar.", 4)
if lage_sig["salj_imorgon"]:
    lagra("salj", af["start"], "Metall: sälj GDX i morgon",
          f"Affären från {af['start']} har gått {HALL} börsdagar och står på {pc(af['resultat'])}. "
          + ("Signalen ligger kvar, så en ny affär köps samtidigt." if si[-1] else "Signalen har släppt."), 4)
lagra("fall_aktiv", lage_sig["aktiv"], "Metall: fallsignalen " + ("har slagit till" if lage_sig["aktiv"] else "har släppt"),
      f"GDX står {pc(lage_sig['franTopp'])} från 1-årstoppen (gräns {nf(lage_sig['grans'], 2)}).")
for sg in signaler:
    if sg["id"] == "GDX":
        continue   # täcks av fallsignalen ovan
    lagra("fall_" + sg["id"], sg["aktiv"], f"Metall: {sg['namn']} har fallit {round(sg['grans'] * 100)} %" if sg["aktiv"] else "",
          f"{sg['namn']} står {pc(sg['franTopp'])} från 1-årstoppen ({nf(sg['kurs'], 2)} mot topp {nf(sg['topp'], 2)}). {sg['test']}", 4)
if hlage["lage"] == "kop":
    lagra("hav_kop", hlage["signal"], "Metall: köp hävstång i gruvbolagen i morgon",
          f"GDX stängde över MA50 ({nf(hlage['signalkurs'], 2)} $) efter ett fall på över 30 %. Regeln: 2x (t.ex. Leverage Shares 2x Gold Miners) från öppningen i morgon i {HH} börsdagar.", 5)
if hlage["lage"] == "salj":
    lagra("hav_salj", hlage["start"], "Metall: sälj hävstången i morgon",
          f"{HH} börsdagar har gått sedan köpet {hlage['start']}. GDX {pc(hlage['res1'])}, med 2x ungefär {pc(hlage['res2'])}. Sälj vid öppning i morgon.", 5)
for v in vand:
    prio = 5 if v["typ"] == "havstang" else 4
    lagra(v["id"], v["aktiv"], (("Metall: hävstångsläge i gruvbolagen" if v["typ"] == "havstang" else "Metall: förvarning, vändning på gång")
                                if v["aktiv"] else ""),
          f"{v['namn']}. Nu {nf(v['kurs'], 2)} mot MA50 {nf(v['ma50'], 2)} ({pc(v['vs50'])}). {v['test']}", prio)
for b in bolag:
    if b["ticker"] in MA50_NOTIS:
        ov = b["vs50"] > 0
        lagra("ma50_" + b["ticker"], ov, f"Metall: {b['namn']} över MA50" if ov else "",
              f"{b['ticker']} stängde på {nf(b['kurs'], 2)} $, {pc(b['vs50'])} över MA50 ({nf(b['ma50'], 2)}). Första tekniska tecknet på vändning.")
for p in egna:
    k = f"stopp_{p['ticker']}_{p.get('datum')}"
    lagra(k, p["under_stopp"], f"Metall: {p.get('namn', p['ticker'])} under stopp" if p["under_stopp"] else "",
          f"{p['ticker']} står på {nf(p['nu'], 2)} mot stopp {nf(p['stopp'], 2)} ({pc(p['res'])} sedan köp).", 5)

topic = os.environ.get("NTFY_TOPIC", "").strip()
for titel, text, prio in msgs:
    print(titel, "|", text)
    if topic:
        arg = [sys.executable, "notis.py", "--sida", text, "--titel", titel, "--prio", str(prio)]
        if LANK:
            arg += ["--lank", LANK, "--knapp", "Öppna Metallkollen"]
        subprocess.run(arg)
if not msgs:
    print("Metallkollen: inga notiser.", "Första körningen, läget sparat." if forsta else "")
STATE.write_text(json.dumps(st))

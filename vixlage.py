"""VIX-läge: kort VIX-terminer när Indexboost på S&P 500 är inne (upplägg från 2026-12-31).

  python vixlage.py [--prov]
  python vixlage.py --kvall  # ca 21:37 svensk tid (15:15–16:00 New York): notis om köp eller sälj i kväll, före 22

Regel (test 2026-12-31, projektdokumentet claude/vix-test.md):
  Köp kort VIX (ca −0,5x, t.ex. Vontobels mini future short VIX) samma kväll när Indexboost på S&P 500 har en position
  eller ska köpa i morgon (VIX över 30 eller RSI(9) på S&P under 30, 2x i 20 dagar, stopp −7 %) och VIX ligger under VIX3M.
  Håll 20 börsdagar, eller sälj tidigare om VIX stänger på eller över VIX3M. Ligger villkoren kvar efter en
  avslutad affär köps en ny samma kväll.
  Upplägg: ca 70 % av kapitalet i Indexboost och 30 % i den här regeln (mot 50/50 om regeln håller i verkligheten).
Indexboost på S&P spelas upp här med samma regler som indexboost.py (köp och sälj vid nästa dags öppning).
Facit från 2011 räknas med VIXY (korta VIX-terminer) som ersättning: −0,5x dagligen, 0,95 % avgift/år, 0,3 % spread per köp
och sälj. Kombinationerna ombalanseras varje månad. Indexen är utan utdelningar.
Skriver vixlage.json och vixlage.html (från vixlage_mall.html). Notiser via notis.py; vad som skickats sparas i
vixlage_notis.json (nyckeln "v2"). Utan NTFY_TOPIC skickas inget.
"""
import argparse, json, os, subprocess, sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

EXP, AVG, SPREAD = 0.5, 0.0095, 0.003          # kort VIX
HALL = 20                                      # börsdagar per VIX-affär
IB_H, IB_STOPP, IB_L, IB_RANTA, IB_SPREAD = 20, 0.07, 2.0, 0.01, 0.0015   # Indexboost (som indexboost.py)
VIKT = 0.7                                     # andel Indexboost i rekommenderad kombination
FACIT_FRAN = "2011-01-04"
LANK = os.environ.get("VIXLAGE_LANK", "https://claude.ai/artifact/N93QqnSitPQVpk8WvxXCZp")
STATE = Path("vixlage_notis.json")

ap = argparse.ArgumentParser()
ap.add_argument("--prov", action="store_true")
ap.add_argument("--kvall", action="store_true", help="koll strax före USA-stängning med senaste kurser")
a = ap.parse_args()


def hamta(tk, kol="Close", start="2009-01-01"):
    h = yf.Ticker(tk).history(start=start, auto_adjust=True)
    h.index = h.index.tz_localize(None).normalize()
    return h[kol].dropna()


vix, v3, vixy = hamta("^VIX"), hamta("^VIX3M"), hamta("VIXY")
spx = hamta("^GSPC", ["Open", "Close"])
spc, spo = spx.Close.copy(), spx.Open.copy()
if a.kvall:
    ny = pd.Timestamp.now(tz="America/New_York")
    if not (ny.hour == 15 and ny.minute >= 15):
        # körs 20:37 och 21:37 svensk tid; bara den som hamnar 15:15–16:00 New York-tid gäller (sommartidsveckor skiljer)
        print(f"VIX-läge kväll: New York-tid {ny:%H:%M}, inte strax före stängning. Hoppar över."); sys.exit(0)
    idag = ny.normalize().tz_localize(None)
    for tk, ser in (("^VIX", vix), ("^VIX3M", v3), ("^GSPC", spc)):
        if ser.index[-1] < idag:
            m = yf.Ticker(tk).history(period="1d", interval="1m")["Close"].dropna()
            if len(m):
                ser.loc[idag] = float(m.iloc[-1])
    if vix.index[-1] < idag or v3.index[-1] < idag or spc.index[-1] < idag:
        print("VIX-läge kväll: inga kurser för i dag (helgdag?)."); sys.exit(0)
    if spo.index[-1] < idag:
        spo.loc[idag] = spc.loc[idag]

df = pd.DataFrame({"vix": vix, "v3": v3, "spc": spc}).dropna()
df = df.join(spo.rename("spo")).join(vixy.rename("vixy")).ffill().dropna()
df["kvot"] = df.vix / df.v3
d_ = df.spc.diff()
g = d_.clip(lower=0).ewm(alpha=1 / 9).mean(); f = (-d_.clip(upper=0)).ewm(alpha=1 / 9).mean()
df["rsi"] = 100 - 100 / (1 + g / f)
N = len(df)
ds = lambda t: t.strftime("%Y-%m-%d")
dagar = list(df.index)
c, o, vx, kv, rsi = df.spc.values, df.spo.values, df.vix.values, df.kvot.values, df.rsi.values

# Indexboost på S&P (samma uppspelning som indexboost.py)
ib_sig = (vx > 30) | (rsi < 30)
ib_akt = np.zeros(N, bool)       # efter stängning t: har position (och ska inte sälja) eller ska köpa i morgon
ib_inne = np.zeros(N, bool)      # 2x under dagen t
ib_dag = np.zeros(N)
inne = vantar_kop = vantar_salj = False
entry_i, entry = -10 ** 9, None
ib_lage = {}
for i in range(1, N):
    r = c[i] / c[i - 1] - 1
    dag_r = r
    if vantar_kop:
        vantar_kop, inne, entry_i, entry = False, True, i, o[i]
        dag_r = r + (IB_L - 1) * (c[i] / o[i] - 1 - IB_RANTA / 252) - IB_SPREAD * (IB_L - 1)
    elif vantar_salj:
        dag_r = r + (IB_L - 1) * (o[i] / c[i - 1] - 1) - IB_SPREAD * (IB_L - 1)
        vantar_salj = inne = False
    elif inne:
        dag_r = r + (IB_L - 1) * (r - IB_RANTA / 252)
    ib_inne[i] = inne
    ib_dag[i] = dag_r
    if inne and not vantar_salj:
        if c[i] <= entry * (1 - IB_STOPP) or i - entry_i + 1 >= IB_H:
            vantar_salj = True
    elif not inne and not vantar_kop and i >= entry_i + IB_H and ib_sig[i]:
        vantar_kop = True
    ib_akt[i] = (inne and not vantar_salj) or vantar_kop
ib_lage = {"lage": "kop" if vantar_kop else "salj" if vantar_salj else "inne" if inne else "ute",
           "dag": (N - 1 - entry_i + 1) if inne else None, "in": ds(dagar[entry_i]) if inne else None,
           "rsi": round(float(rsi[-1]), 1), "vix": round(float(vx[-1]), 2), "signal_idag": bool(ib_sig[-1])}

# VIX-regeln
rv = np.r_[0, np.diff(df.vixy.values) / df.vixy.values[:-1]]
trigg = ib_akt & (kv < 1)
affarer, sig, t = [], np.zeros(N), 0
while t < N:
    if trigg[t]:
        s0, j, v = t, t, 1.0
        while j < N - 1 and j - s0 < HALL:
            j += 1; v *= 1 - EXP * rv[j] - EXP * AVG / 252; sig[j] = 1
            if kv[j] >= 1: break
        oppen = j == N - 1 and j - s0 < HALL and kv[j] < 1
        v *= (1 - SPREAD * EXP) ** (1 if oppen else 2)
        affarer.append({"start": ds(dagar[s0]), "slut": None if oppen else ds(dagar[j]), "dagar": int(j - s0),
                        "resultat": round(float(v - 1), 4), "vix": round(float(vx[s0]), 2), "kvot": round(float(kv[s0]), 3),
                        "rsi": round(float(rsi[s0]), 1),
                        "orsak": None if oppen else ("kvot" if kv[j] >= 1 and j - s0 < HALL else "tid")})
        t = j + 1
    else:
        t += 1
pos = -EXP * sig
vdag = pos * rv - np.abs(pos) * AVG / 252 - np.r_[0, np.abs(np.diff(pos)) > 0] * SPREAD * EXP

# facit
m = df.index >= FACIT_FRAN
idx = df.index[m]
S = pd.DataFrame({"vix": vdag[m], "ib": ib_dag[m], "sp": np.r_[0, np.diff(c) / c[:-1]][m]}, index=idx)


def mix(w):
    val, out, prev = np.array([w, 1 - w]), [], None
    for t_, (x1, x2) in zip(S.index, S[["ib", "vix"]].values):
        if prev is not None and t_.month != prev.month:
            val = val.sum() * np.array([w, 1 - w])
        tot = val.sum(); val = val * (1 + np.array([x1, x2])); out.append(val.sum() / tot - 1); prev = t_
    return np.array(out)


S["k70"] = mix(VIKT); S["k50"] = mix(0.5)
E = (1 + S).cumprod()
yrs = (idx[-1] - idx[0]).days / 365.25
m5 = idx >= idx[-1] - pd.DateOffset(years=5)
dd = lambda e: float((e / np.maximum.accumulate(e) - 1).min())


def nyckeltal(kol):
    e = E[kol].values; s = S[kol]
    e5 = np.cumprod(1 + s.values[m5])
    y = (1 + s).groupby(s.index.year).prod() - 1
    return {"ar": round(float(e[-1] ** (1 / yrs) - 1), 4), "dd": round(dd(e), 4), "ar5": round(float(e5[-1] ** (1 / 5) - 1), 4),
            "dd5": round(dd(e5), 4), "samsta_ar": round(float(y.min()), 4), "forlustar": int((y < 0).sum()),
            "sharpe": round(float(s.mean() * 252 / (s.std() * 252 ** .5)), 2)}


ta = np.array([x["resultat"] for x in affarer if x["slut"] and x["start"] >= FACIT_FRAN])
facit = {"fran": FACIT_FRAN, "ar_antal": round(yrs, 1),
         "vix": {**nyckeltal("vix"), "affarer_ar": round(len(ta) / yrs, 1), "vinst": round(float((ta > 0).mean()), 3),
                 "snitt": round(float(ta.mean()), 4), "samsta": round(float(ta.min()), 4), "inne": round(float(sig[m].mean()), 3)},
         "ib": nyckeltal("ib"), "k70": nyckeltal("k70"), "k50": nyckeltal("k50"), "sp": nyckeltal("sp")}
ar = [[int(y), *[round(float(x[k]), 4) for k in ("vix", "k70", "ib", "sp")]]
      for y, x in ((1 + S).groupby(S.index.year).prod() - 1).iterrows()]
kurva = [[ds(t_), *[round(float(x), 4) for x in E.loc[t_, ["vix", "k70", "ib", "sp"]]]] for t_ in idx[::5]]
kurva.append([ds(idx[-1]), *[round(float(x), 4) for x in E.iloc[-1][["vix", "k70", "ib", "sp"]]]])

sist = affarer[-1] if affarer else None
idag = ds(dagar[-1])
aktiv = bool(sist and sist["slut"] is None)
lage = {"aktiv": aktiv, "kop_idag": bool(sist and sist["start"] == idag), "salj_idag": bool(sist and sist["slut"] == idag),
        "affar": sist if aktiv or (sist and sist["slut"] == idag) else None, "dagar_kvar": HALL - sist["dagar"] if aktiv else None,
        "ib": ib_lage, "vix": round(float(vx[-1]), 2), "v3": round(float(df.v3.iloc[-1]), 2), "kvot": round(float(kv[-1]), 3)}
n2 = 520
serie = [[ds(dagar[i]), round(float(vx[i]), 2), round(float(df.v3.iloc[i]), 2), round(float(kv[i]), 3), int(sig[i] > 0), int(ib_inne[i])]
         for i in range(N - n2, N)]
ut = {"uppdaterad": idag, "lage": lage, "facit": facit, "ar": ar, "kurva": kurva, "affarer": affarer[-16:], "serie": serie,
      "regler": {"exponering": EXP, "avgift": AVG, "spread": SPREAD, "hall": HALL, "vikt": VIKT}}
print(json.dumps({"uppdaterad": idag, **{k: lage[k] for k in ("aktiv", "kop_idag", "salj_idag", "dagar_kvar", "kvot")},
                  "ib": ib_lage, "facit": {k: facit[k] for k in ("vix", "ib", "k70")}}, ensure_ascii=False))
if a.prov:
    sys.exit(0)

if not a.kvall:
    Path("vixlage.json").write_text(json.dumps(ut, ensure_ascii=False, indent=1))
    mall = Path("vixlage_mall.html")
    if mall.exists():
        Path("vixlage.html").write_text(mall.read_text(encoding="utf-8").replace(
            "/*__DATA__*/null", json.dumps(ut, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8")

# notiser
helt = json.loads(STATE.read_text()) if STATE.exists() else {}
st = helt.get("v2", {})
nf = lambda x, d=2: f"{x:.{d}f}".replace(".", ",")
pcs = lambda x: f"{x * 100:+.1f} %".replace(".", ",").replace("-", "−")
kvt = f"VIX {nf(lage['vix'])} mot VIX3M {nf(lage['v3'])} (kvot {nf(lage['kvot'])})"
ibt = {"inne": f"Indexboost S&P inne (dag {ib_lage['dag']})", "kop": "Indexboost S&P köper i morgon",
       "salj": "Indexboost S&P säljer i morgon", "ute": "Indexboost S&P ute"}[ib_lage["lage"]] + f", RSI(9) {nf(ib_lage['rsi'], 1)}"
nar = "före 22" if a.kvall else "i morgon"
msg = None
if lage["kop_idag"]:
    typ = "kop"
    msg = (f"VIX: köp kort VIX {'i kväll' if a.kvall else 'i morgon'}",
           f"{ibt} och VIX ligger under VIX3M. {kvt}. Köp kort VIX (t.ex. MFS VIX VT153/VT155, ca 30 % av kapitalet) {nar}, håll {HALL} börsdagar.")
elif lage["salj_idag"]:
    typ = "salj"
    af = lage["affar"]
    orsak = "VIX har gått över VIX3M" if af["orsak"] == "kvot" else f"{HALL} börsdagar har gått"
    msg = (f"VIX: sälj kort VIX {'i kväll' if a.kvall else 'i morgon'}",
           f"{orsak}. Affären från {af['start']} står på {pcs(af['resultat'])}. {kvt}. Sälj {nar}.")
elif a.kvall and aktiv and abs(lage["kvot"] - 1) < 0.02:
    typ = "nara"
    msg = ("VIX: nära gränsen", f"{kvt}. Kort VIX är inne, men säljsignal kan komma vid stängningen. Kolla igen strax före 22.")
else:
    typ = None
nid = f"{idag}|{typ}"
if not a.kvall and typ is None and st.get("kvall_typ") in ("kop", "salj") and st.get("kvall_dag") == idag:
    # kvällen skickade köp/sälj men stängningen gav inte samma signal
    k = st["kvall_typ"]
    msg = ("VIX: kvällens signal höll inte vid stängningen",
           (f"Kvällskollen sa köp, men vid stängningen gällde inte villkoren. {ibt}. {kvt}. Köpte du: sälj i morgon." if k == "kop" else
            f"Kvällskollen sa sälj, men vid stängningen låg affären kvar. {kvt}. Sålde du: köp tillbaka i morgon om du vill följa regeln."))
    nid = f"{idag}|avvikelse"
    typ = "avvikelse"
if msg and typ != "nara" and not a.kvall and st.get("kvall_dag") == idag and st.get("kvall_typ") == typ:
    msg = None   # redan skickat i kvällskollen
if msg and st.get("sent") == nid:
    msg = None
if msg:
    titel, text = msg
    if not a.kvall and typ in ("kop", "salj"):
        text = "Bekräftelse efter stängning. " + text
    print(titel, "|", text)
    ok = True
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if topic:
        arg = [sys.executable, "notis.py", "--sida", text, "--titel", titel, "--prio", "5" if a.kvall and typ != "nara" else "4"]
        if LANK: arg += ["--lank", LANK, "--knapp", "Öppna VIX-läge"]
        ok = subprocess.run(arg).returncode == 0
    if ok:
        st["sent"] = nid
        if a.kvall and typ in ("kop", "salj"):
            st["kvall_dag"], st["kvall_typ"] = idag, typ
else:
    print("VIX-läge:", "kväll" if a.kvall else "efter stängning", "– ingen notis.", "Inne" if aktiv else "Ute", kvt, "|", ibt)
helt["v2"] = st
STATE.write_text(json.dumps(helt))

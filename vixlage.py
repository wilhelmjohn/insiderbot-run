"""VIX-läge: när är det läge att vara kort VIX-terminer (t.ex. Vontobels mini future short VIX, hävstång ca 0,5)?

  python vixlage.py [--prov]

  python vixlage.py --kvall  # ca 21:40 svensk tid: notis om läget byts i kväll (handla före 22)

Regel (test 2026-12-26, projektdokumentet claude/vix-test.md):
  Inne (kort VIX, ca −0,5x) när VIX stänger under VIX3M (terminskurvan lutar uppåt, lugnt läge).
  Ute när VIX stänger på eller över VIX3M (oro, kurvan vänder). Beslut efter USA-stängning, handla nästa dag.
Facit 2011– räknas med VIXY (korta VIX-terminer) som ersättning: −0,5x dagligen, 0,95 % avgift/år, 0,3 % spread per byte,
handel nästa dags stängning (realistiskt). Handel samma kväll visas som jämförelse (klart bättre, se claude/vix-test.md).
Tillfällig signal (test 2026-12-31, claude/vix-test.md): VIX har varit över 25 de senaste 20 börsdagarna och har fallit
minst 20 % från toppen, kvot <1 → kort VIX samma kväll, håll 20 börsdagar (sälj tidigare om kvoten når 1). Notis i kvällskollen
vid köp och sälj, bekräftelse efter stängning om kvällen missade.
Skriver vixlage.json och vixlage.html (från vixlage_mall.html). Notis via notis.py när läget byts;
senast skickat läge sparas i vixlage_notis.json. Utan NTFY_TOPIC skickas inget.
"""
import argparse, json, os, subprocess, sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

EXP, AVG, SPREAD = 0.5, 0.0095, 0.003
TOPP, FALL, HALL = 25.0, 0.20, 20   # tillfällig signal efter VIX-topp
LANK = os.environ.get("VIXLAGE_LANK", "https://claude.ai/artifact/N93QqnSitPQVpk8WvxXCZp")
STATE = Path("vixlage_notis.json")

ap = argparse.ArgumentParser()
ap.add_argument("--prov", action="store_true")
ap.add_argument("--kvall", action="store_true", help="koll strax före USA-stängning med senaste kurser; notis om läget byts i kväll")
a = ap.parse_args()


def hamta(tk, start="2010-06-01"):
    h = yf.Ticker(tk).history(start=start, auto_adjust=True)
    h.index = h.index.tz_localize(None).normalize()
    return h["Close"].dropna()


vix, v3, vixy, spx = hamta("^VIX"), hamta("^VIX3M"), hamta("VIXY"), hamta("^GSPC")
if a.kvall:
    ny = pd.Timestamp.now(tz="America/New_York")
    if not (ny.hour == 15 and ny.minute >= 15):
        # körs 20:37 och 21:37 svensk tid; bara den som hamnar 15:15–16:00 New York-tid gäller (sommartidsveckor skiljer)
        print(f"VIX-läge kväll: New York-tid {ny:%H:%M}, inte strax före stängning. Hoppar över."); sys.exit(0)
    # dagens pågående värden (dagsstapeln finns oftast redan; annars senaste minutkurs)
    idag = pd.Timestamp.now(tz="America/New_York").normalize().tz_localize(None)
    for namn, tk in (("vix", "^VIX"), ("v3", "^VIX3M")):
        ser = vix if namn == "vix" else v3
        if ser.index[-1] < idag:
            m = yf.Ticker(tk).history(period="1d", interval="1m")["Close"].dropna()
            if len(m):
                ser.loc[idag] = float(m.iloc[-1])
    if vix.index[-1] < idag or v3.index[-1] < idag:
        print("VIX-läge kväll: inga kurser för i dag (helgdag?)."); sys.exit(0)
df = pd.DataFrame({"vix": vix, "v3": v3}).dropna()
df = df.join(vixy.rename("vixy")).join(spx.rename("spx")).ffill().dropna()
df["kvot"] = df.vix / df.v3
df["inne"] = df.kvot < 1
ds = lambda t: t.strftime("%Y-%m-%d")

# facit
r = df.vixy.pct_change().fillna(0).values
# Handel dagen efter signalen (signal på stängning, köp/sälj nästa dags stängning) = shift(2).
# Med handel samma kväll (shift 1) blir facit klart bättre; det visas som jämförelse.
pos = np.where(df.inne.shift(1, fill_value=False).values, -EXP, 0.0)   # huvudfacit: byte samma kväll (Wilhelm kan handla då)
pos1 = np.where(df.inne.shift(2, fill_value=False).values, -EXP, 0.0)  # jämförelse: byte dagen efter
dag1 = pos1 * df.vixy.pct_change().fillna(0).values - np.abs(pos1) * AVG / 252 - np.r_[0, np.abs(np.diff(pos1)) > 0] * SPREAD * EXP
eq1 = np.cumprod(1 + dag1)
byte = np.r_[0, np.abs(np.diff(pos)) > 0]
dag = pos * r - np.abs(pos) * AVG / 252 - byte * SPREAD * EXP
eq = np.cumprod(1 + dag)
ix = (df.spx / df.spx.iloc[0]).values
yrs = (df.index[-1] - df.index[0]).days / 365.25
dd = lambda e: float((e / np.maximum.accumulate(e) - 1).min())
s_eq = pd.Series(eq, index=df.index); s_ix = pd.Series(ix, index=df.index)
ye_s, ye_i = s_eq.groupby(s_eq.index.year).last(), s_ix.groupby(s_ix.index.year).last()
ar = pd.DataFrame({"strategi": ye_s / ye_s.shift(1).fillna(1.0) - 1, "index": ye_i / ye_i.shift(1).fillna(1.0) - 1})
sammanf = {"fran": ds(df.index[0]), "strategi_ar": round(eq[-1] ** (1 / yrs) - 1, 4), "index_ar": round(ix[-1] ** (1 / yrs) - 1, 4),
           "strategi_dd": round(dd(eq), 4), "index_dd": round(dd(ix), 4), "byten_ar": round(byte.sum() / yrs, 1),
           "andel_inne": round(float(df.inne.mean()), 3),
           "dagen_efter_ar": round(float(eq1[-1] ** (1 / ((df.index[-1] - df.index[0]).days / 365.25)) - 1), 4), "dagen_efter_dd": round(dd(eq1), 4), "forlustar": int((ar.strategi < 0).sum()), "ar": len(ar)}

# byten (lägesändringar på stängning)
ch = df.inne.ne(df.inne.shift(1)) & df.index.to_series().gt(df.index[0])
byten = [{"dag": ds(t), "till": "inne" if df.inne.loc[t] else "ute", "vix": round(float(df.vix.loc[t]), 2),
          "v3": round(float(df.v3.loc[t]), 2), "kvot": round(float(df.kvot.loc[t]), 3)} for t in df.index[ch]]
# hur positionen gick under varje period (byte samma kväll, −0,5x dagligen, avgift och spread in och ut).
# In-rad: resultat tills nästa ut (eller hittills). Ut-rad: vad kort VIX hade gett under ute-perioden (utan kostnader).
idx = {t: i for i, t in enumerate(df.index)}
rr = np.r_[0, np.diff(df.vixy.values) / df.vixy.values[:-1]]
for k, b in enumerate(byten):
    i0 = idx[pd.Timestamp(b["dag"])]
    nxt = idx[pd.Timestamp(byten[k + 1]["dag"])] if k + 1 < len(byten) else None
    i1 = nxt if nxt is not None else len(df) - 1
    if b["till"] == "inne":
        slut = min(i1 + 1, len(df) - 1) if nxt is not None else i1   # dagen efter ut-signalen bär säljspreaden
        b["resultat"] = round(float(eq[slut] / eq[i0] - 1), 4)
    else:
        b["resultat"] = round(float(np.prod(1 - EXP * rr[i0 + 1:i1 + 1]) - 1), 4)
    b["dagar"] = int(i1 - i0)
    b["pagar"] = nxt is None
# tillfällig signal efter VIX-topp
vmax = df.vix.rolling(20, min_periods=1).max().values
kv_, vx_ = df.kvot.values, df.vix.values
trigg = (vmax > TOPP) & (vx_ <= vmax * (1 - FALL)) & (kv_ < 1)
rv = df.vixy.pct_change().fillna(0).values
affarer, tsig, t = [], np.zeros(len(df)), 0
while t < len(df):
    if trigg[t]:
        s0, j, v = t, t, 1.0
        while j < len(df) - 1 and j - s0 < HALL:
            j += 1; v *= 1 - EXP * rv[j] - EXP * AVG / 252; tsig[j] = 1
            if kv_[j] >= 1: break
        oppen = j == len(df) - 1 and j - s0 < HALL and kv_[j] < 1
        v *= (1 - SPREAD * EXP) ** (1 if oppen else 2)
        affarer.append({"start": ds(df.index[s0]), "slut": None if oppen else ds(df.index[j]), "dagar": int(j - s0),
                        "resultat": round(float(v - 1), 4), "topp": round(float(vmax[s0]), 2), "vix": round(float(vx_[s0]), 2),
                        "orsak": None if oppen else ("kvot" if kv_[j] >= 1 and j - s0 < HALL else "tid")})
        t = j + 1
    else:
        t += 1
tpos = -EXP * tsig
tdag = tpos * rv - np.abs(tpos) * AVG / 252 - np.r_[0, np.abs(np.diff(tpos)) > 0] * SPREAD * EXP
teq = np.cumprod(1 + tdag)
m5 = df.index >= df.index[-1] - pd.DateOffset(years=5)
teq5 = np.cumprod(1 + tdag[m5])
ts = pd.Series(teq, index=df.index); tye = ts.groupby(ts.index.year).last()
ta = np.array([a_["resultat"] for a_ in affarer if a_["slut"]])
sist = affarer[-1] if affarer else None
idag = ds(df.index[-1])
topp = {"regel": {"topp": TOPP, "fall": FALL, "hall": HALL},
        "aktiv": bool(sist and sist["slut"] is None), "kop_idag": bool(sist and sist["start"] == idag),
        "salj_idag": bool(sist and sist["slut"] == idag),
        "vmax": round(float(vmax[-1]), 2), "fran_topp": round(float(vx_[-1] / vmax[-1] - 1), 4),
        "facit": {"ar": round(float(teq[-1] ** (1 / yrs) - 1), 4), "dd": round(dd(teq), 4),
                  "ar5": round(float(teq5[-1] ** (1 / 5) - 1), 4), "dd5": round(dd(teq5), 4),
                  "affarer_ar": round(len(ta) / yrs, 1), "vinst": round(float((ta > 0).mean()), 3) if len(ta) else None,
                  "snitt": round(float(ta.mean()), 4) if len(ta) else None, "samsta": round(float(ta.min()), 4) if len(ta) else None,
                  "inne": round(float(tsig.mean()), 3)},
        "arsvis": [[int(y), round(float(x), 4)] for y, x in (tye / tye.shift(1).fillna(1.0) - 1).items()],
        "affarer": affarer[-14:]}
if topp["aktiv"]:
    topp["dagar_kvar"] = HALL - sist["dagar"]
sista = df.iloc[-1]
sedan = byten[-1]["dag"] if byten else ds(df.index[0])
n = 520
serie = [[ds(t), round(float(x.vix), 2), round(float(x.v3), 2), round(float(x.kvot), 3), int(bool(x.inne))]
         for t, x in df.iloc[-n:].iterrows()]
kurva = [[ds(t), round(float(e), 4), round(float(i), 4)] for t, e, i in zip(df.index[::5], eq[::5], ix[::5])]
kurva.append([ds(df.index[-1]), round(float(eq[-1]), 4), round(float(ix[-1]), 4)])
ut = {"uppdaterad": ds(df.index[-1]), "lage": "inne" if sista.inne else "ute", "bytte_idag": bool(byten and byten[-1]["dag"] == ds(df.index[-1])),
      "sedan": sedan, "vix": round(float(sista.vix), 2), "v3": round(float(sista.v3), 2), "kvot": round(float(sista.kvot), 3),
      "facit": sammanf, "ar": [[int(y), round(float(x.strategi), 4), round(float(x["index"]), 4)] for y, x in ar.iterrows()],
      "byten": byten[-16:], "serie": serie, "kurva": kurva, "topp": topp,
      "regler": {"exponering": EXP, "avgift": AVG, "spread": SPREAD}}
print(json.dumps({k: ut[k] for k in ("uppdaterad", "lage", "bytte_idag", "sedan", "vix", "v3", "kvot", "facit")}, ensure_ascii=False))
print("Topp-signal:", json.dumps({k: topp[k] for k in ("aktiv", "kop_idag", "salj_idag", "vmax", "fran_topp", "facit")}, ensure_ascii=False))


def topp_notis(st, efter):
    """Notis för tillfälliga signalen. efter=False: kvällskoll (handla före 22). efter=True: bekräftelse efter stängning."""
    if not (topp["kop_idag"] or topp["salj_idag"]):
        return
    typ = "kop" if topp["kop_idag"] else "salj"
    nid = f"{ut['uppdaterad']}|{typ}"
    if st.get("topp") == nid:
        return
    kv = f"VIX {ut['vix']:.2f} (topp {topp['vmax']:.2f}, −{abs(topp['fran_topp']) * 100:.0f} %) mot VIX3M {ut['v3']:.2f}".replace(".", ",")
    if typ == "kop":
        titel = "VIX-topp: köp kort VIX " + ("i morgon" if efter else "i kväll")
        text = (f"VIX har fallit minst 20 % från en topp över 25 och ligger under VIX3M. {kv}. Tillfälliga signalen: köp kort VIX "
                f"(t.ex. MFS VIX VT153/VT155) {'i morgon' if efter else 'före 22'} och håll {HALL} börsdagar.")
    else:
        sa = affarer[-1]
        orsak = "VIX har gått över VIX3M" if sa["orsak"] == "kvot" else f"{HALL} börsdagar har gått"
        titel = "VIX-topp: sälj kort VIX " + ("i morgon" if efter else "i kväll")
        res = f"{sa['resultat'] * 100:+.1f}".replace(".", ",").replace("-", "−")
        text = (f"{orsak}. Affären från {sa['start']} står på {res} %. {kv}. "
                f"Tillfälliga signalen: sälj {'i morgon' if efter else 'före 22'}" + (" (alltid inne-regeln kan fortfarande säga inne)." if sa["orsak"] == "tid" else "."))
    if efter:
        text = "Bekräftelse efter stängning. " + text
    print(titel, "|", text)
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    ok = True
    if topic and not a.prov:
        arg = [sys.executable, "notis.py", "--sida", text, "--titel", titel, "--prio", "4" if efter else "5"]
        if LANK: arg += ["--lank", LANK, "--knapp", "Öppna VIX-läge"]
        ok = subprocess.run(arg).returncode == 0
    if ok:
        st["topp"] = nid
if a.prov:
    sys.exit(0)
if a.kvall:
    st = json.loads(STATE.read_text()) if STATE.exists() else {}
    kv = f"VIX {ut['vix']:.2f} mot VIX3M {ut['v3']:.2f} (kvot {ut['kvot']:.2f})".replace(".", ",")
    nara = abs(ut["kvot"] - 1) < 0.02
    nid = f"kvall|{ut['uppdaterad']}|{ut['lage']}"
    if st.get("lage") == ut["lage"] or st.get("kvall") == nid:
        msg = None
        if nara and st.get("nara") != ut["uppdaterad"]:
            msg = ("VIX-läge: nära gränsen", f"{kv}. Läget är fortfarande {st.get('lage')}, men kan slå om vid stängningen. Kolla igen strax före 22.")
            st["nara"] = ut["uppdaterad"]
    else:
        if ut["lage"] == "inne":
            msg = ("VIX-läge: köp kort VIX i kväll", f"VIX ligger under VIX3M strax före USA-stängning. {kv}. Regeln: köp kort VIX (t.ex. MFS VIX VT153 eller VT155) före 22.{' Nära gränsen, kan slå tillbaka.' if nara else ''}")
        else:
            msg = ("VIX-läge: sälj kort VIX i kväll", f"VIX har gått över VIX3M strax före USA-stängning. {kv}. Regeln: sälj kort VIX före 22.{' Nära gränsen, kan slå tillbaka.' if nara else ''}")
        st.update({"lage": ut["lage"], "dag": ut["uppdaterad"], "kvall": nid})
    if msg:
        print(msg[0], "|", msg[1])
        topic = os.environ.get("NTFY_TOPIC", "").strip()
        if topic:
            arg = [sys.executable, "notis.py", "--sida", msg[1], "--titel", msg[0], "--prio", "5" if "i kväll" in msg[0] else "3"]
            if LANK: arg += ["--lank", LANK, "--knapp", "Öppna VIX-läge"]
            subprocess.run(arg)
    else:
        print("VIX-läge kväll: oförändrat", ut["lage"], ut["kvot"])
    topp_notis(st, efter=False)
    STATE.write_text(json.dumps(st))
    sys.exit(0)
Path("vixlage.json").write_text(json.dumps(ut, ensure_ascii=False, indent=1))
mall = Path("vixlage_mall.html")
if mall.exists():
    Path("vixlage.html").write_text(mall.read_text(encoding="utf-8").replace(
        "/*__DATA__*/null", json.dumps(ut, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8")

# notis vid lägesbyte
st = json.loads(STATE.read_text()) if STATE.exists() else None
nu = {"lage": ut["lage"], "dag": ut["sedan"], **({k: st[k] for k in ("kvall", "nara", "topp") if k in st} if st else {})}
topp_notis(nu, efter=True)
if st is not None and st.get("topp") != nu.get("topp"):
    st["topp"] = nu["topp"]; STATE.write_text(json.dumps(st))
if st is None:
    STATE.write_text(json.dumps(nu)); print("VIX-läge: första körningen, ingen notis."); sys.exit(0)
if st.get("lage") == nu["lage"]:
    print("VIX-läge: oförändrat", nu["lage"]); sys.exit(0)
kv = f"VIX {ut['vix']:.2f} mot VIX3M {ut['v3']:.2f} (kvot {ut['kvot']:.2f})".replace(".", ",")
if nu["lage"] == "inne":
    titel, text = "VIX-läge: stängde inne", f"Vid stängningen låg VIX under VIX3M. {kv}. Köpte du inte i kväll: köp kort VIX (t.ex. MFS VIX VT153/VT155) i morgon."
else:
    titel, text = "VIX-läge: stängde ute", f"Vid stängningen låg VIX över VIX3M. {kv}. Sålde du inte i kväll: sälj kort VIX i morgon."
print(titel, "|", text)
topic = os.environ.get("NTFY_TOPIC", "").strip()
ok = True
if topic:
    arg = [sys.executable, "notis.py", "--sida", text, "--titel", titel, "--prio", "4"]
    if LANK: arg += ["--lank", LANK, "--knapp", "Öppna VIX-läge"]
    ok = subprocess.run(arg).returncode == 0
if ok:
    STATE.write_text(json.dumps(nu))

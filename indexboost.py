"""Indexboost: papperstest av hävstång på OMXS30, S&P 500 och Nasdaq-100 vid oro (ingen handel).

S&P 500 och Nasdaq-100 lades till 2026-12-26 efter testet av 22 instrument (bara breda USA-index och OMXS30 höll).
Varje index spelas upp för sig med samma regler; RSI(9) räknas på respektive index.

  python indexboost.py [--prov] [--start 2026-12-21]

Regler (från testet 2026-12-19, projektdokumentet claude/indexboost-test.md):
  Signal efter USA-stängning: VIX över 30 eller RSI(9) på OMXS30 under 30.
  Köp 2x (papper) vid nästa dags öppning. Ut efter 20 handelsdagar, eller om OMXS30 stänger 7 % under inträdet:
  då sälj vid nästa dags öppning. Ingen ny inträde förrän 20 handelsdagar efter förra inträdet.
  Kostnad: ränta 1 %/år på lånedelen och 0,15 % spread per köp och sälj (Nordnet Markets, bull ≤3x).

Hela papperstestet räknas om från startdatum varje kväll (ingen lagrad position som kan glida isär). Samma regler
körs också från 2008 som facit, så att sidan kan visa hur reglerna hade gått historiskt.
Skriver indexboost.json och indexboost.html (från indexboost_mall.html). Notiser via notis.py när något ska göras
nästa morgon; vad som redan skickats sparas i indexboost_notis.json. Utan NTFY_TOPIC skickas inget.
"""
import argparse, json, os, subprocess, sys
from pathlib import Path

import pandas as pd
import yfinance as yf

H, STOPP, L, RANTA, SPREAD = 20, 0.07, 2.0, 0.01, 0.0015
LANK = os.environ.get("INDEXBOOST_LANK", "https://claude.ai/artifact/HRCHPPWP6553fsnFmNdwfj")
STATE = Path("indexboost_notis.json")
INDEX = [  # nyckel, Yahoo-ticker, namn, facit från, papper från
    ("omx", "^OMX", "OMXS30", "2008-11-20", None),
    ("sp500", "^GSPC", "S&P 500", "1990-01-02", "2026-12-14"),  # från 14 dec så att pågående perioden (signal 14/12, köp 15/12) ingår, Wilhelms val 31/12
    ("ndx", "^NDX", "Nasdaq-100", "1990-01-02", "2026-12-28"),
]

ap = argparse.ArgumentParser()
ap.add_argument("--prov", action="store_true", help="skriv bara ut, skicka och spara inget")
ap.add_argument("--start", default="2026-12-21")
a = ap.parse_args()


def hamta(tk, kol, fran="2007-06-01"):
    h = yf.Ticker(tk).history(start=fran, auto_adjust=True)
    h.index = h.index.tz_localize(None).normalize()
    return h[kol].dropna()


vix = hamta("^VIX", "Close", "1989-06-01")
ds = lambda t: t.strftime("%Y-%m-%d")
nf = lambda x: f"{x:,.2f}".replace(",", " ").replace(".", ",")
pc = lambda x: f"{x * 100:+.1f} %".replace(".", ",").replace("-", "−")


def kor(start):
    """Spelar upp reglerna från start. Returnerar läge, affärer, händelser och dagliga kurvor."""
    start_i = next((i for i, t in enumerate(dagar) if ds(t) >= start), None)
    if start_i is None: return None
    start_i = max(start_i, 1)
    inne = vantar_kop = vantar_salj = False
    entry_i, entry, orsak = -10 ** 9, None, ""
    affarer, handelser, kurva = [], [], []
    eq_s = eq_i = 1.0
    for i in range(start_i, len(dagar)):
        r = c.iloc[i] / c.iloc[i - 1] - 1
        eq_i *= 1 + r
        dag_r, x = r, 1
        if vantar_kop:
            vantar_kop, inne, entry_i, entry = False, True, i, o.iloc[i]
            dag_r = r + (L - 1) * (c.iloc[i] / o.iloc[i] - 1 - RANTA / 252) - SPREAD * (L - 1)
            handelser.append({"dag": ds(dagar[i]), "typ": "köpt", "kurs": round(entry, 2)})
        elif vantar_salj:
            ut = o.iloc[i]
            dag_r = r + (L - 1) * (ut / c.iloc[i - 1] - 1) - SPREAD * (L - 1)
            ix = ut / entry - 1
            affarer.append({"in": ds(dagar[entry_i]), "inkurs": round(entry, 2), "ut": ds(dagar[i]), "utkurs": round(ut, 2),
                            "dagar": i - entry_i, "index": round(ix, 4),
                            "hav": round(L * ix - (L - 1) * RANTA * (i - entry_i) / 252 - 2 * SPREAD * (L - 1), 4), "orsak": orsak})
            handelser.append({"dag": ds(dagar[i]), "typ": "såld", "kurs": round(ut, 2)})
            vantar_salj = inne = False
        elif inne:
            dag_r = r + (L - 1) * (r - RANTA / 252)
        if inne: x = 2
        eq_s *= 1 + dag_r
        if inne and not vantar_salj:
            n = i - entry_i + 1
            if c.iloc[i] <= entry * (1 - STOPP) or n >= H:
                vantar_salj, orsak = True, ("stopp −7 %" if c.iloc[i] <= entry * (1 - STOPP) else f"{H} dagar")
                handelser.append({"dag": ds(dagar[i]), "typ": "sälj i morgon", "orsak": orsak})
        elif not inne and not vantar_kop and i >= entry_i + H and bool(sig.iloc[i]):
            vantar_kop = True
            handelser.append({"dag": ds(dagar[i]), "typ": "köp i morgon", "vix": round(float(v.iloc[i]), 1),
                              "rsi": round(float(rsi.iloc[i]), 1)})
        kurva.append([ds(dagar[i]), round(eq_s, 4), round(eq_i, 4), x])
    sista = len(dagar) - 1
    lage = ("kop" if vantar_kop else "salj" if vantar_salj else "inne" if inne else "ute")
    return {"lage": lage, "dag_i_period": (sista - entry_i + 1) if inne else None,
            "inne": {"in": ds(dagar[entry_i]), "inkurs": round(entry, 2), "stopp": round(entry * (1 - STOPP), 2),
                     "sedan": round(c.iloc[-1] / entry - 1, 4), "orsak": orsak if vantar_salj else None} if inne else None,
            "affarer": affarer, "handelser": handelser, "kurva": kurva}


def sammanfatta(k):
    kv = k["kurva"]; yrs = (pd.Timestamp(kv[-1][0]) - pd.Timestamp(kv[0][0])).days / 365.25
    s = pd.Series([x[1] for x in kv]); ix = pd.Series([x[2] for x in kv])
    return {"ar": round(yrs, 1), "strategi_ar": round(s.iloc[-1] ** (1 / yrs) - 1, 4), "index_ar": round(ix.iloc[-1] ** (1 / yrs) - 1, 4),
            "strategi_dd": round((s / s.cummax() - 1).min(), 4), "index_dd": round((ix / ix.cummax() - 1).min(), 4),
            "perioder": len(k["affarer"]), "perioder_ar": round(len(k["affarer"]) / yrs, 1),
            "vinnande": round(sum(1 for x in k["affarer"] if x["hav"] > x["index"]) / max(1, len(k["affarer"])), 3),
            "andel_2x": round(sum(1 for x in kv if x[3] == 2) / len(kv), 3)}


ALLA, KORT = {}, {}
for nyckel, tk, namn, facit_start, pap_start in INDEX:
    px = hamta(tk, ["Open", "Close"], "2007-06-01" if nyckel == "omx" else "1989-06-01")
    c, o = px.Close, px.Open
    d = c.diff()
    g = d.clip(lower=0).ewm(alpha=1 / 9).mean(); f = (-d.clip(upper=0)).ewm(alpha=1 / 9).mean()
    rsi = 100 - 100 / (1 + g / f)
    v = vix.reindex(c.index).ffill()
    sig = (v > 30) | (rsi < 30)
    dagar = list(c.index)
    start = pap_start if pap_start else a.start
    pap = kor(start)
    fac = kor(facit_start)
    fk = fac["kurva"]
    facit = {"sammanfattning": sammanfatta(fac), "kurva": fk[::5] + ([fk[-1]] if (len(fk) - 1) % 5 else []),
             "affarer": fac["affarer"][-12:], "lage": fac["lage"], "inne": fac["inne"], "start": facit_start,
             "perioder_alla": [[x["in"], x["ut"]] for x in fac["affarer"]]}
    n = 260
    serie = [[ds(dagar[i]), round(float(c.iloc[i]), 2), round(float(v.iloc[i]), 2), round(float(rsi.iloc[i]), 1), int(bool(sig.iloc[i]))]
             for i in range(len(dagar) - n, len(dagar))]
    ALLA[nyckel] = {"nyckel": nyckel, "namn": namn, "uppdaterad": ds(dagar[-1]), "start": start, "vix": round(float(v.iloc[-1]), 1),
                    "rsi9": round(float(rsi.iloc[-1]), 1), "omx": round(float(c.iloc[-1]), 2), "signal_idag": bool(sig.iloc[-1]),
                    "papper": ({k: pap[k] for k in ("lage", "dag_i_period", "inne", "affarer", "handelser", "kurva")} if pap else None),
                    "facit": facit, "serie": serie,
                    "regler": {"H": H, "stopp": STOPP, "L": L, "ranta": RANTA, "spread": SPREAD}}
    KORT[nyckel] = (namn, pap, c, dagar)
    print(json.dumps({"index": namn, "uppdaterad": ds(dagar[-1]), "lage": pap["lage"] if pap else "ej startat", "vix": round(float(v.iloc[-1]), 1),
                      "rsi9": round(float(rsi.iloc[-1]), 1), "facit": facit["sammanfattning"]}, ensure_ascii=False))

ut = dict(ALLA["omx"])  # OMXS30 på toppnivå som förut (andra läsare), alla index under "index"
ut["index"] = ALLA
if not a.prov:
    Path("indexboost.json").write_text(json.dumps(ut, ensure_ascii=False, indent=1))
    mall = Path("indexboost_mall.html")
    if mall.exists():
        Path("indexboost.html").write_text(mall.read_text(encoding="utf-8").replace(
            "/*__DATA__*/null", json.dumps(ut, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8")

# Notiser: bara för händelser på senaste kursdagen i varje papperstest
skickat = set(json.loads(STATE.read_text())) if STATE.exists() else set()
nya = []
CERT = {"omx": "bull OMX X2", "sp500": "bull S&P 500 X2", "ndx": "bull Nasdaq X2"}
for nyckel, (namn, pap, c, dagar) in KORT.items():
    if not pap:
        print(f"Indexboost {namn}: papperstestet startar senare, inga kursdagar än."); continue
    for h in pap["handelser"]:
        if h["dag"] != ds(dagar[-1]): continue
        nid = (f"{h['typ']}|{h['dag']}" if nyckel == "omx" else f"{nyckel}|{h['typ']}|{h['dag']}")
        if h["typ"] == "köp i morgon":
            orsaker = [x for x, ok in ((f"VIX {nf(h['vix'])}", h["vix"] > 30), (f"RSI(9) {nf(h['rsi'])}", h["rsi"] < 30)) if ok]
            nya.append((nid, f"Indexboost {namn}: öka till 2x i morgon",
                        f"Signal ({', '.join(orsaker)}). Papper: köp 2x {namn} vid öppning i morgon, {H} handelsdagar, "
                        f"stopp om {namn} stänger 7 % under inträdet. {namn} {nf(c.iloc[-1])}. Kolla köp/sälj-spread i ett {CERT[nyckel]} innan.", 4))
        elif h["typ"] == "sälj i morgon":
            inn = pap["inne"]
            nya.append((nid, f"Indexboost {namn}: tillbaka till 1x i morgon",
                        f"{h['orsak'].capitalize()}. Papper: sälj 2x vid öppning i morgon. Inträde {nf(inn['inkurs'])}, {namn} nu "
                        f"{nf(c.iloc[-1])} ({pc(inn['sedan'])}).", 4))
nya = [x for x in nya if x[0] not in skickat]
for nid, titel, text, prio in nya:
    print(f"[{prio}] {titel}\n    {text}")
    if a.prov or not os.environ.get("NTFY_TOPIC", "").strip(): continue
    res = subprocess.run([sys.executable, "notis.py", "--sida", text, "--titel", titel, "--lank", LANK,
                          "--knapp", "Öppna Indexboost", "--prio", str(prio)])
    if res.returncode == 0: skickat.add(nid)
if not nya: print("Indexboost: inget att göra i morgon.")
if not a.prov:
    STATE.write_text(json.dumps(sorted(skickat), ensure_ascii=False, indent=0))

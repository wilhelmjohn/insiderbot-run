"""Indexboost: papperstest av hävstång på OMXS30 vid oro (ingen handel).

  python indexboost.py [--prov] [--start 2026-12-21]

Regler (från testet 2026-12-19, projektdokumentet claude/indexboost-test.md):
  Signal efter USA-stängning: VIX över 30 eller RSI(9) på OMXS30 under 30.
  Köp 2x (papper) vid nästa dags öppning. Ut efter 20 handelsdagar, eller om OMXS30 stänger 7 % under inträdet:
  då sälj vid nästa dags öppning. Ingen ny inträde förrän 20 handelsdagar efter förra inträdet.
  Kostnad i loggen: ränta 1 %/år på lånedelen och 0,15 % spread per köp och sälj (Nordnet Markets, bull ≤3x).

Hela papperstestet räknas om från startdatum varje kväll (ingen lagrad position som kan glida isär).
Skriver indexboost.json (läge, affärer, utveckling mot index). Notiser via notis.py när något ska göras
nästa morgon; vad som redan skickats sparas i indexboost_notis.json. Utan NTFY_TOPIC skickas inget.
"""
import argparse, json, os, subprocess, sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

H, STOPP, L, RANTA, SPREAD = 20, 0.07, 2.0, 0.01, 0.0015
LANK = "https://claude.ai/artifact/PF5fxbjn9NGSDPuMA7kD2E"   # Börsläget
STATE = Path("indexboost_notis.json")

ap = argparse.ArgumentParser()
ap.add_argument("--prov", action="store_true", help="skriv bara ut, skicka och spara inget")
ap.add_argument("--start", default="2026-12-21")
a = ap.parse_args()


def hamta(tk, kol):
    h = yf.Ticker(tk).history(start="2024-01-01", auto_adjust=True)
    h.index = h.index.tz_localize(None).normalize()
    return h[kol].dropna()


omx = hamta("^OMX", ["Open", "Close"])
vix = hamta("^VIX", "Close")
c, o = omx.Close, omx.Open
d = c.diff()
g = d.clip(lower=0).ewm(alpha=1 / 9).mean(); f = (-d.clip(upper=0)).ewm(alpha=1 / 9).mean()
rsi = 100 - 100 / (1 + g / f)
v = vix.reindex(c.index).ffill()
sig = (v > 30) | (rsi < 30)
dagar = list(c.index)
ds = lambda t: t.strftime("%Y-%m-%d")
nf = lambda x: f"{x:,.2f}".replace(",", " ").replace(".", ",")
pc = lambda x: f"{x * 100:+.1f} %".replace(".", ",").replace("-", "−")

inne = vantar_kop = vantar_salj = False
entry_i, entry, orsak = -10 ** 9, None, ""
affarer, handelser = [], []
eq_s, eq_i = 1.0, 1.0
start_i = next((i for i, t in enumerate(dagar) if ds(t) >= a.start), None)
if start_i is None:
    print(f"Indexboost: papperstestet startar {a.start}, inga kursdagar än. VIX {nf(v.iloc[-1])}, RSI(9) {nf(rsi.iloc[-1])}.")
    sys.exit(0)
start_i = max(start_i, 1)
for i in range(start_i, len(dagar)):
    r = c.iloc[i] / c.iloc[i - 1] - 1
    eq_i *= 1 + r
    dag_r = r
    if vantar_kop:
        vantar_kop, inne, entry_i, entry = False, True, i, o.iloc[i]
        dag_r = r + (L - 1) * (c.iloc[i] / o.iloc[i] - 1 - RANTA / 252) - SPREAD * (L - 1)
        handelser.append({"dag": ds(dagar[i]), "typ": "köpt", "kurs": round(entry, 2)})
    elif vantar_salj:
        ut = o.iloc[i]
        dag_r = r + (L - 1) * (ut / c.iloc[i - 1] - 1) - SPREAD * (L - 1)
        ix = ut / entry - 1
        affarer.append({"in": ds(dagar[entry_i]), "inkurs": round(entry, 2), "ut": ds(dagar[i]), "utkurs": round(ut, 2),
                        "index": round(ix, 4), "hav": round(L * ix - (L - 1) * RANTA * (i - entry_i) / 252 - 2 * SPREAD * L, 4),
                        "orsak": orsak})
        handelser.append({"dag": ds(dagar[i]), "typ": "såld", "kurs": round(ut, 2)})
        vantar_salj = inne = False
    elif inne:
        dag_r = r + (L - 1) * (r - RANTA / 252)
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

sista = len(dagar) - 1
lage = ("Väntar köp i morgon" if vantar_kop else "Säljs i morgon" if vantar_salj else
        f"Inne 2x, dag {sista - entry_i + 1} av {H}" if inne else "Ute (1x index)")
ut = {"uppdaterad": ds(dagar[sista]), "start": a.start, "lage": lage, "vix": round(float(v.iloc[-1]), 1),
      "rsi9": round(float(rsi.iloc[-1]), 1), "omx": round(float(c.iloc[-1]), 2),
      "inne": {"in": ds(dagar[entry_i]), "inkurs": round(entry, 2), "stopp": round(entry * (1 - STOPP), 2),
               "sedan": round(c.iloc[-1] / entry - 1, 4)} if inne else None,
      "strategi": round(eq_s - 1, 4), "index": round(eq_i - 1, 4), "affarer": affarer, "handelser": handelser,
      "regler": f"VIX>30 eller RSI9<30 → 2x vid nästa öppning, {H} dagar, stopp −7 %, ränta 1 %, spread 0,15 %"}
print(json.dumps({k: ut[k] for k in ("uppdaterad", "lage", "vix", "rsi9", "omx", "inne", "strategi", "index")}, ensure_ascii=False))
if not a.prov:
    Path("indexboost.json").write_text(json.dumps(ut, ensure_ascii=False, indent=1))

# Notiser: bara för händelser på senaste kursdagen
skickat = set(json.loads(STATE.read_text())) if STATE.exists() else set()
nya = []
for h in handelser:
    if h["dag"] != ds(dagar[sista]): continue
    nid = f"{h['typ']}|{h['dag']}"
    if h["typ"] == "köp i morgon":
        orsaker = [x for x, ok in ((f"VIX {nf(h['vix'])}", h["vix"] > 30), (f"RSI(9) {nf(h['rsi'])}", h["rsi"] < 30)) if ok]
        nya.append((nid, "Indexboost: öka till 2x i morgon",
                    f"Signal ({', '.join(orsaker)}). Papper: köp 2x OMXS30 vid öppning i morgon, {H} handelsdagar, "
                    f"stopp om OMXS30 stänger 7 % under inträdet. OMXS30 {nf(c.iloc[-1])}. Kolla köp/sälj-spread i ett bull X2 innan.", 4))
    elif h["typ"] == "sälj i morgon":
        nya.append((nid, "Indexboost: tillbaka till 1x i morgon",
                    f"{h['orsak'].capitalize()}. Papper: sälj 2x vid öppning i morgon. Inträde {nf(entry)}, OMXS30 nu "
                    f"{nf(c.iloc[-1])} ({pc(c.iloc[-1] / entry - 1)}).", 4))
nya = [n for n in nya if n[0] not in skickat]
for nid, titel, text, prio in nya:
    print(f"[{prio}] {titel}\n    {text}")
    if a.prov or not os.environ.get("NTFY_TOPIC", "").strip(): continue
    res = subprocess.run([sys.executable, "notis.py", "--sida", text, "--titel", titel, "--lank", LANK,
                          "--knapp", "Öppna Börsläget", "--prio", str(prio)])
    if res.returncode == 0: skickat.add(nid)
if not nya: print("Indexboost: inget att göra i morgon.")
if not a.prov:
    STATE.write_text(json.dumps(sorted(skickat), ensure_ascii=False, indent=0))

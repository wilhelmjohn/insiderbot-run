#!/usr/bin/env python3
"""
Budbevakaren: följer pågående uppköpsbud (bud.json i datarepot) mot aktuell kurs.

För varje bud räknas:
  spread      = bud / kurs - 1            (vad du tjänar om budet går igenom)
  årlig       = (1 + spread)^(365/dagar) - 1, dagar till väntad utbetalning (minst 7)
  nedsida     = kurs före budet / kurs - 1 (om budet faller och kursen går tillbaka)
  marknadens sannolikhet = (kurs - före) / (bud - före)

Skriver bud_status.json och bud.html (från bud_mall.html). Notiser via notis.py (ntfy):
  - nytt bud i listan
  - läge: spread >= LAGE_SPREAD och årlig >= LAGE_AR (en gång per bolag och vecka)
  - budet ändrat (höjt/sänkt) eller status ändrad (fullföljt/fallit)
  - acceptfristen slutar inom 3 dagar
Första körningen markerar allt som redan skickat (inga gamla notiser).

  python budbevakning.py          # kör och skicka notiser
  python budbevakning.py --prov   # visa bara, skriv inget och skicka inget
"""
import argparse, json, os, subprocess, sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yfinance as yf

LAGE_SPREAD = 0.03
LAGE_AR = 0.15
LANK = os.environ.get("BUD_LANK", "")

ap = argparse.ArgumentParser()
ap.add_argument("--prov", action="store_true")
a = ap.parse_args()

nu = datetime.now(ZoneInfo("Europe/Stockholm"))
idag = nu.date()
B = json.loads(Path("bud.json").read_text())["bud"]
STATUS, NOTIS = Path("bud_status.json"), Path("bud_notis.json")
forr = {r["tk"]: r for r in json.loads(STATUS.read_text())["bud"]} if STATUS.exists() else {}


def d(s):
    return date.fromisoformat(s) if s else None


tks = [b["tk"] for b in B if b["tk"].endswith(".ST")]
kurser = {}
for t in tks:
    try:
        h = yf.Ticker(t).history(period="10d", auto_adjust=False)
        if not h.empty:
            kurser[t] = (float(h["Close"].iloc[-1]), str(h.index[-1].date()))
    except Exception as e:
        print(t, "fel", str(e)[:80])

rader = []
for b in B:
    r = dict(b)
    k = kurser.get(b["tk"])
    if not k and b.get("kurs_manuell"):
        k = (float(b["kurs_manuell"]), b.get("kurs_datum", ""))
    r["kurs"], r["kurs_datum"] = (k if k else (None, None))
    if r["kurs"]:
        p = r["kurs"]
        r["spread"] = b["bud"] / p - 1
        u = d(b.get("utbetalning"))
        r["dagar"] = (u - idag).days if u else None
        if r["dagar"] is not None and r["dagar"] > 0 and r["spread"] > -0.5:
            r["arlig"] = (1 + r["spread"]) ** (365 / max(r["dagar"], 7)) - 1
        if b.get("fore"):
            r["nedsida"] = b["fore"] / p - 1
            if b["bud"] != b["fore"]:
                r["sannolikhet"] = max(0.0, min(1.0, (p - b["fore"]) / (b["bud"] - b["fore"])))
    s = d(b.get("accept_slut"))
    r["dagar_accept"] = (s - idag).days if s else None
    r["lage"] = bool(b["status"] == "aktivt" and r.get("spread", 0) >= LAGE_SPREAD and r.get("arlig", 0) >= LAGE_AR)
    rader.append(r)

ordn = {"aktivt": 0, "fullfoljt": 1, "fallit": 2, "avslutat": 3}
rader.sort(key=lambda r: (ordn.get(r["status"], 9), -(r.get("arlig") or -9)))

for r in rader:
    f = lambda x, m=100, suf=" %": "–" if x is None else f"{x*m:+.1f}{suf}"
    print(f"{r['namn'][:22]:22} {r['status']:9} bud {r['bud']:>7.2f} kurs {r['kurs'] or 0:>7.2f} "
          f"spread {f(r.get('spread'))} årlig {f(r.get('arlig'))} nedsida {f(r.get('nedsida'))} "
          f"sannolikhet {'–' if r.get('sannolikhet') is None else f'{r['sannolikhet']*100:.0f} %'}{'  LÄGE' if r['lage'] else ''}")

data = {"uppdaterad": nu.strftime("%Y-%m-%d %H:%M"), "lage_spread": LAGE_SPREAD, "lage_ar": LAGE_AR, "bud": rader}
if a.prov:
    sys.exit(0)

STATUS.write_text(json.dumps(data, ensure_ascii=False, indent=1))
mall = Path("bud_mall.html").read_text(encoding="utf-8")
Path("bud.html").write_text(mall.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False)), encoding="utf-8")

# --- notiser ---
forsta = not NOTIS.exists()
skickat = set(json.loads(NOTIS.read_text())) if NOTIS.exists() else set()
vecka = f"{idag.isocalendar().year}-{idag.isocalendar().week}"
nya = []
for r in rader:
    tk, n = r["tk"], r["namn"]
    sp = "" if r.get("spread") is None else f" Kurs {r['kurs']:.2f}, spread {r['spread']*100:+.1f} %"
    sp += "" if r.get("arlig") is None else f" ({r['arlig']*100:+.0f} %/år)."
    if r["status"] == "aktivt":
        nya.append((f"ny-{tk}-{r['annonserad']}", f"Nytt bud: {n}", f"{r['budgivare']} bjuder {r['bud']:.2f} kr ({r['typ']}).{sp}"))
    nya.append((f"bud-{tk}-{r['bud']}", f"Budet ändrat: {n}", f"Nytt budpris {r['bud']:.2f} kr.{sp}"))
    nya.append((f"status-{tk}-{r['status']}", f"{n}: {r['status'].replace('fullfoljt', 'fullföljt')}", r.get("villkor", "")))
    if r["lage"]:
        nya.append((f"lage-{tk}-{vecka}", f"Budläge: {n}", f"Bud {r['bud']:.2f} kr.{sp} {r.get('risk', '')}"))
    if r["status"] == "aktivt" and r["dagar_accept"] is not None and 0 <= r["dagar_accept"] <= 3:
        nya.append((f"slut-{tk}-{r['accept_slut']}", f"Acceptfristen slutar snart: {n}",
                    f"Sista dag {r['accept_slut']}.{sp}"))

if forsta:
    # markera allt utom läge/slut som redan känt, så första körningen inte skickar gamla händelser
    skickat |= {i for i, _, _ in nya if i.split("-")[0] in ("ny", "bud", "status")}
topic = os.environ.get("NTFY_TOPIC", "").strip()
for i, titel, text in nya:
    if i in skickat:
        continue
    if not topic:
        print("(ingen NTFY_TOPIC)", titel, "|", text); skickat.add(i); continue
    arg = [sys.executable, "notis.py", "--sida", text, "--titel", titel, "--prio", "4" if i.startswith(("lage", "slut")) else "3"]
    if LANK:
        arg += ["--lank", LANK, "--knapp", "Öppna Budbevakaren"]
    if subprocess.run(arg).returncode == 0:
        skickat.add(i)
NOTIS.write_text(json.dumps(sorted(skickat), ensure_ascii=False, indent=0))

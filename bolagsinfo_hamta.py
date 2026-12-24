"""Sektor, bransch och nästa rapportdatum per svenskt bolag -> bolagsinfo.csv i datarepot.

Yahoo först (gratis): sektor/bransch ur .info och nästa rapportdatum ur .calendar.
BörsAPI:s kalender (/api/v1/companies/{isin}/calendar, kostar kvot) bara för bolag där Yahoo saknar datum
och där vi inte redan har ett kommande datum från BörsAPI. Rå kalender sparas i borsapi/kalender/<ISIN>.json.

  python bolagsinfo_hamta.py [--max-borsapi 600]
"""
import argparse, json, os, time
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

ap = argparse.ArgumentParser()
ap.add_argument("--max-borsapi", type=int, default=600)
a = ap.parse_args()

UT = Path("bolagsinfo.csv")
KAL = Path("borsapi/kalender")
LOGG = Path("borsapi_logg.txt")
idag = date.today()

tm = pd.read_csv("ticker_map.csv")
tm = tm[(tm.Status.isin(["ok", "manuell"])) & tm.Ticker.astype(str).str.endswith(".ST")
        & tm.ISIN.astype(str).str.startswith("SE")].drop_duplicates("Ticker")
gammal = pd.read_csv(UT, dtype=str).set_index("ticker") if UT.exists() else pd.DataFrame()

def gml(t, k):
    try:
        v = gammal.at[t, k]
        return v if isinstance(v, str) and v else ""
    except Exception:
        return ""

rader, y_ok, y_datum = [], 0, 0
for t, isin in zip(tm.Ticker, tm.ISIN):
    r = {"ticker": t, "isin": isin, "sektor": gml(t, "sektor"), "bransch": gml(t, "bransch"),
         "nasta_rapport": "", "kalla": ""}
    for forsok in range(2):
        try:
            tk = yf.Ticker(t)
            if not r["sektor"] or idag.day <= 7:          # sektor räcker att fräscha upp en gång i månaden
                i = tk.info or {}
                r["sektor"] = i.get("sector") or r["sektor"]
                r["bransch"] = i.get("industry") or r["bransch"]
            cal = tk.calendar
            d = cal.get("Earnings Date") if isinstance(cal, dict) else None
            d = [x for x in (d or []) if x >= idag]
            if d:
                r["nasta_rapport"], r["kalla"] = min(d).isoformat(), "yahoo"; y_datum += 1
            y_ok += 1
            break
        except Exception:
            time.sleep(3)
    # behåll ett tidigare BörsAPI-datum som fortfarande ligger framåt
    if not r["nasta_rapport"] and gml(t, "kalla") == "borsapi" and gml(t, "nasta_rapport") >= idag.isoformat():
        r["nasta_rapport"], r["kalla"] = gml(t, "nasta_rapport"), "borsapi"
    rader.append(r)
    time.sleep(0.2)

# BörsAPI för resten
nyckel = os.environ.get("BORSAPI_KEY", "").strip()
b_anrop = b_datum = 0
if nyckel:
    S = requests.Session()
    S.headers.update({"Authorization": f"Bearer {nyckel}", "Accept": "application/json", "User-Agent": "insiderbot/1.0"})
    KAL.mkdir(parents=True, exist_ok=True)
    for r in rader:
        if r["nasta_rapport"] or b_anrop >= a.max_borsapi:
            continue
        try:
            s = S.get(f"https://borsapi.se/api/v1/companies/{r['isin']}/calendar", timeout=60)
        except Exception:
            continue
        b_anrop += 1
        if s.status_code == 429: break
        if s.status_code != 200: continue
        d = s.json()
        (KAL / f"{r['isin']}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        h = [e["event_date"] for e in d.get("data", [])
             if e.get("event_type") in ("INTERIM", "ANNUAL", "OTHER", "QUARTERLY", "REPORT")
             and (e.get("extra_data") or {}).get("raw_type", e.get("event_type")) not in ("DIVIDEND", "AGM", "EGM")
             and e.get("event_date", "") >= idag.isoformat()]
        if h:
            r["nasta_rapport"], r["kalla"] = min(h), "borsapi"; b_datum += 1
        time.sleep(0.4)

df = pd.DataFrame(rader)
df["hamtad"] = idag.isoformat()
df.to_csv(UT, index=False)
msg = (f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M} bolagsinfo: {len(df)} bolag, Yahoo svarade för {y_ok}, "
       f"sektor för {(df.sektor != '').sum()}, rapportdatum Yahoo {y_datum} + BörsAPI {b_datum} "
       f"({b_anrop} anrop), saknas {(df.nasta_rapport == '').sum()}")
print(msg)
gl = LOGG.read_text(encoding="utf-8").splitlines()[-400:] if LOGG.exists() else []
LOGG.write_text("\n".join(gl + [msg]) + "\n", encoding="utf-8")

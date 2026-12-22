"""Hämtar data från BörsAPI (borsapi.se) till datarepot. Körs i GitHub Actions med hemligheten BORSAPI_KEY.

  python borsapi_hamta.py prov                  # kollar nyckeln och hämtar exempel för Volvo B (sandlåda, kostar ingen kvot)
  python borsapi_hamta.py rapporter [--max 90]  # kvartalsrapporter (RR+BR+KA sammanslagna per period) från 2019
  python borsapi_hamta.py blankning [--max 90]  # blankningspositioner (aktiva och historiska) per bolag

Bolagen tas ur insiderkop.csv (ISIN), i ordning efter hur mycket insiders köpt för sedan 2021, så att de bolag
som betyder mest för backtesten hämtas först. Varje bolag sparas som rå JSON i borsapi/<typ>/<ISIN>.json och hämtas
inte om (bortsett från att rapporter äldre än 80 dagar hämtas om för att få nya kvartal). --max begränsar antalet
kvotenheter per körning (med merge räknas varje period som en enhet). Vid 429 (kvoten slut) avbryts körningen.
Allt loggas i borsapi_logg.txt eftersom jobbloggar inte går att läsa från Claudes session.
"""
import argparse, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

BAS = os.environ.get("BORSAPI_BASE_URL", "https://borsapi.se")
NYCKEL = os.environ.get("BORSAPI_KEY", "").strip()
UT = Path("borsapi")
LOGG = Path("borsapi_logg.txt")
FRAN_AR = 2019

ap = argparse.ArgumentParser()
ap.add_argument("vad", choices=["prov", "rapporter", "blankning"])
ap.add_argument("--max", type=int, default=90, help="högsta antal kvotenheter i den här körningen")
a = ap.parse_args()

rader = []
def logg(s):
    print(s); rader.append(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M} {a.vad}: {s}")

def spara_logg():
    gammal = LOGG.read_text(encoding="utf-8").splitlines()[-400:] if LOGG.exists() else []
    LOGG.write_text("\n".join(gammal + rader) + "\n", encoding="utf-8")

if not NYCKEL:
    logg("FEL: BORSAPI_KEY saknas (lägg in den som hemlighet i insiderbot-run)."); spara_logg(); sys.exit(1)

S = requests.Session()
S.headers.update({"Authorization": f"Bearer {NYCKEL}", "Accept": "application/json", "User-Agent": "insiderbot/1.0"})

class Kvot(Exception): pass

def hamta(sokvag, **params):
    for forsok in range(3):
        r = S.get(BAS + sokvag, params={k: v for k, v in params.items() if v is not None}, timeout=60)
        if r.status_code == 429: raise Kvot(r.text[:300])
        if r.status_code >= 500 and forsok < 2: time.sleep(5 * (forsok + 1)); continue
        if r.status_code == 404: return None
        if r.status_code >= 400: raise RuntimeError(f"{r.status_code} {sokvag}: {r.text[:300]}")
        time.sleep(0.4)
        return r.json()

def skriv(typ, namn, data):
    p = UT / typ; p.mkdir(parents=True, exist_ok=True)
    (p / f"{namn}.json").write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")

def bolag_i_ordning():
    k = pd.read_csv("insiderkop.csv", low_memory=False, usecols=["ISIN", "Transaktionsdatum", "Karaktär", "Belopp", "Valuta"])
    k = k[k.ISIN.astype(str).str.match(r"^SE[A-Z0-9]{9}\d$") & (k["Karaktär"] == "Förvärv") & (k.Valuta == "SEK")
          & (pd.to_datetime(k.Transaktionsdatum, errors="coerce") >= "2021-01-01")]
    k["Belopp"] = pd.to_numeric(k.Belopp, errors="coerce")
    k = k[k.Belopp.between(50_000, 1e9)]          # signalens tröskel; orimliga belopp (felregistrerad volym) bort
    return list(k.groupby("ISIN").size().sort_values(ascending=False).index)   # flest köp först

try:
    if a.vad == "prov":
        logg(f"nyckel: {json.dumps(hamta('/api/v1/test'), ensure_ascii=False)[:500]}")
        for namn, sokvag, p in [
            ("volvo_bolag", "/api/v1/companies/VOLV-B", {}),
            ("volvo_rapporter_kvartal", "/api/v1/companies/VOLV-B/reports",
             {"period_type": "quarter", "merge": "true", "from_year": FRAN_AR, "limit": 100, "sort": "period", "order": "asc"}),
            ("volvo_blankning", "/api/v1/companies/VOLV-B/short-positions", {"limit": 100}),
            ("volvo_kalender", "/api/v1/companies/VOLV-B/calendar", {}),
        ]:
            d = hamta(sokvag, **p)
            skriv("prov", namn, d)
            n = len(d.get("data", [])) if isinstance(d, dict) and isinstance(d.get("data"), list) else "?"
            logg(f"{namn}: {n} rader, nycklar {list(d.keys())[:12] if isinstance(d, dict) else type(d).__name__}")

    else:
        typ = a.vad
        enheter, klara, tomma = 0, 0, 0
        for isin in bolag_i_ordning():
            fil = UT / typ / f"{isin}.json"
            if fil.exists() and (typ == "blankning" or time.time() - fil.stat().st_mtime < 80 * 86400):
                continue
            if enheter >= a.max: break
            if typ == "rapporter":
                rows, off = [], 0
                while True:
                    d = hamta(f"/api/v1/companies/{isin}/reports", period_type="quarter", merge="true",
                              from_year=FRAN_AR, limit=100, offset=off, sort="period", order="asc")
                    sid = (d or {}).get("data", []) or []
                    rows += sid; enheter += max(1, len(sid)); off += len(sid)
                    if len(sid) < 100 or off >= (d or {}).get("total", 0): break
            else:
                rows, off = [], 0
                while True:
                    d = hamta(f"/api/v1/companies/{isin}/short-positions", limit=100, offset=off)
                    sid = (d or {}).get("data", []) or []
                    rows += sid; enheter += 1; off += len(sid)
                    if len(sid) < 100: break
            skriv(typ, isin, {"hamtad": datetime.now(timezone.utc).isoformat(), "data": rows})
            klara += 1; tomma += (len(rows) == 0)
        logg(f"{klara} bolag hämtade ({tomma} utan data), ca {enheter} kvotenheter")
except Kvot as e:
    logg(f"KVOT SLUT (429): {e}")
except Exception as e:
    logg(f"FEL: {type(e).__name__}: {e}")
    spara_logg(); sys.exit(1)
spara_logg()

"""Hämtar data från BörsAPI (borsapi.se) till datarepot. Körs i GitHub Actions med hemligheten BORSAPI_KEY.

  python borsapi_hamta.py prov                  # kollar nyckeln och hämtar exempel för Volvo B (sandlåda, kostar ingen kvot)
  python borsapi_hamta.py rapporter [--max 90]  # kvartalsrapporter (RR+BR+KA sammanslagna per period) från 2019
  python borsapi_hamta.py blankning [--max 90]  # blankningspositioner (aktiva och historiska) per bolag
  python borsapi_hamta.py dag                   # daglig blankning för hela marknaden: flödet (nya/ändrade positioner)
                                                # och marknadslistan (summa per bolag), några få anrop per dag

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
ap.add_argument("vad", choices=["prov", "rapporter", "blankning", "dag", "uppdatera"])
ap.add_argument("--max", type=int, default=90, help="högsta antal kvotenheter i den här körningen")
ap.add_argument("--lista", default="", help="fil med ISIN (en per rad) som hämtas i den ordningen i stället för standardurvalet")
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

def kvar():
    try: return (hamta("/api/v1/test") or {}).get("usage", {}).get("remaining")
    except Exception: return None

def lista(d, *nycklar):
    """Plockar ut en lista ur ett svar oavsett om den ligger direkt, under data eller under en kategori."""
    if isinstance(d, list): return d
    if not isinstance(d, dict): return []
    for n in nycklar + ("data", "items", "results"):
        v = d.get(n)
        if isinstance(v, list): return v
        if isinstance(v, dict):
            for n2 in nycklar:
                if isinstance(v.get(n2), list): return v[n2]
    return []

def dag():
    import csv
    fore = kvar()
    idag = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # 1) flödet: nya och ändrade positioner senaste 3 dagarna (överlapp skyddar mot missade körningar)
    since = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    f = hamta("/api/v1/feed", since=since, types="shorts", limit=100)
    skriv("prov", "senaste_feed", f)
    pos = lista(f, "shorts", "short_positions")
    nya_ut = 0
    per_bolag = {}
    for x in pos:
        isin = x.get("isin") or (x.get("company") or {}).get("isin")
        if isin:
            x = {k: v for k, v in x.items() if k not in ("company", "companies")} | {"isin": isin}
            per_bolag.setdefault(isin, []).append(x)
    for isin, xs in per_bolag.items():
        fil = UT / "blankning" / f"{isin}.json"
        d = json.loads(fil.read_text(encoding="utf-8")) if fil.exists() else {"hamtad": None, "data": []}
        ids = {y.get("id") for y in d["data"]}
        for x in xs:
            if x.get("id") not in ids: d["data"].append(x); nya_ut += 1
        d["flode"] = idag
        skriv("blankning", isin, d)
    # 2) marknadslistan: summa blankning per bolag i dag
    rader_t, off = [], 0
    while True:
        d = hamta("/api/v1/short-positions", limit=100, offset=off, min_percentage=0.5)
        if off == 0: skriv("prov", "senaste_shortlista", d)
        sid = lista(d, "companies")
        for x in sid:
            rader_t.append({"datum": idag, "isin": x.get("isin") or (x.get("company") or {}).get("isin"),
                            "namn": x.get("name") or x.get("issuer_name") or (x.get("company") or {}).get("name"),
                            "total": x.get("total_short_percentage", x.get("total_percentage")),
                            "antal": x.get("active_positions_count", x.get("position_count"))})
        off += len(sid)
        if len(sid) < 100 or off > 2000: break
    ut = UT / "blankning_totalt.csv"   # en ögonblicksbild per dag; dagens rader skrivs om vid ny körning samma dag
    gamla = [r for r in csv.DictReader(ut.open(encoding="utf-8"))] if ut.exists() else []
    gamla = [r for r in gamla if r["datum"] != idag]
    with ut.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["datum", "isin", "namn", "total", "antal"])
        w.writeheader(); w.writerows(gamla + rader_t)
    efter = kvar()
    logg(f"flöde: {len(pos)} positioner ({nya_ut} nya, {len(per_bolag)} bolag); marknadslista: {len(rader_t)} bolag; "
         f"kvot {fore} -> {efter}")

def bolag_i_ordning():
    k = pd.read_csv("insiderkop.csv", low_memory=False, usecols=["ISIN", "Transaktionsdatum", "Karaktär", "Belopp", "Valuta"])
    k = k[k.ISIN.astype(str).str.match(r"^SE[A-Z0-9]{9}\d$") & (k["Karaktär"] == "Förvärv") & (k.Valuta == "SEK")
          & (pd.to_datetime(k.Transaktionsdatum, errors="coerce") >= "2021-01-01")]
    k["Belopp"] = pd.to_numeric(k.Belopp, errors="coerce")
    k = k[k.Belopp.between(50_000, 1e9)]          # signalens tröskel; orimliga belopp (felregistrerad volym) bort
    ok = set(pd.read_csv("ticker_map.csv").query("Status == 'ok'").ISIN.dropna())   # bara bolag med kurser (går att backtesta)
    n = k[k.ISIN.isin(ok)].groupby("ISIN").size().sort_values(ascending=False)       # flest köp först
    return list(n.index)

try:
    if a.vad == "prov":
        logg(f"nyckel: {json.dumps(hamta('/api/v1/test'), ensure_ascii=False)[:500]}")
        for namn, sokvag, p in [
            ("volvo_bolag", "/api/v1/companies/VOLV-B", {}),
            ("volvo_rapporter_kvartal", "/api/v1/companies/VOLV-B/reports",
             {"period_type": "quarter", "merge": "true", "from_year": FRAN_AR, "limit": 100, "sort": "period", "order": "asc"}),
            ("volvo_blankning", "/api/v1/companies/VOLV-B/short-positions", {"limit": 100}),
            ("volvo_kalender", "/api/v1/companies/VOLV-B/calendar", {}),
            ("volvo_agare", "/api/v1/companies/VOLV-B/owners", {}),
            ("volvo_agare2", "/api/v1/companies/VOLV-B/ownership", {}),
            ("volvo_agare3", "/api/v1/companies/VOLV-B/shareholders", {}),
            ("volvo_insider", "/api/v1/companies/VOLV-B/insider-transactions", {}),
            ("openapi", "/openapi.json", {}),
            ("openapi2", "/api/v1/openapi.json", {}),
            ("docs_api", "/api/docs", {}),
        ]:
            try: d = hamta(sokvag, **p)
            except Exception as e: logg(f"{namn}: fel {str(e)[:150]}"); continue
            if d is None: logg(f"{namn}: 404"); continue
            skriv("prov", namn, d)
            n = len(d.get("data", [])) if isinstance(d, dict) and isinstance(d.get("data"), list) else "?"
            logg(f"{namn}: {n} rader, nycklar {list(d.keys())[:12] if isinstance(d, dict) else type(d).__name__}")

    elif a.vad == "dag":
        dag()

    elif a.vad == "uppdatera":
        # Håller rapporterna färska för bolagen i --lista (småbolagsscreenens universum): hämtar bara senaste två åren
        # och slår ihop per period, för bolag där senaste kvartalet slutade för minst 100 dagar sedan (ett nytt kvartal
        # är troligen publicerat) och filen hämtades för minst 6 dagar sedan. Bolag utan fil hämtas helt.
        import pandas as _pd
        idag = datetime.now(timezone.utc)
        enheter = klara = nya = 0
        for isin in [x.strip() for x in Path(a.lista).read_text().split() if x.strip()]:
            if enheter >= a.max: break
            fil = UT / "rapporter" / f"{isin}.json"
            gam = json.loads(fil.read_text()) if fil.exists() else {"hamtad": "2000-01-01T00:00:00+00:00", "data": []}
            per = sorted(r.get("period", "") for r in gam["data"] if str(r.get("period", ""))[4:6] == "-Q")
            if per:
                ar, q = int(per[-1][:4]), int(per[-1][-1])
                slut = _pd.Timestamp(f"{ar}-{q*3:02d}-01", tz="UTC") + _pd.offsets.MonthEnd(0)
                if (idag - slut).days < 100: continue
            if (idag - datetime.fromisoformat(gam["hamtad"])).days < 6: continue
            fran = idag.year - 1 if per else FRAN_AR
            rows, off = [], 0
            while True:
                d = hamta(f"/api/v1/companies/{isin}/reports", period_type="quarter", merge="true",
                          from_year=fran, limit=100, offset=off, sort="period", order="asc")
                sid = (d or {}).get("data", []) or []
                rows += sid; enheter += max(1, len(sid)); off += len(sid)
                if len(sid) < 100 or off >= (d or {}).get("total", 0): break
            ny = {r.get("period"): r for r in gam["data"]}
            fore = len(ny)
            for r in rows: ny[r.get("period")] = r
            nya += len(ny) - fore
            skriv("rapporter", isin, {"hamtad": idag.isoformat(), "data": sorted(ny.values(), key=lambda r: str(r.get("period")))})
            klara += 1
        logg(f"{klara} bolag kollade, {nya} nya kvartal, ca {enheter} kvotenheter")

    else:
        typ = a.vad
        enheter, klara, tomma = 0, 0, 0
        ordning = ([x.strip() for x in Path(a.lista).read_text().split() if x.strip()] if a.lista and Path(a.lista).exists()
                   else bolag_i_ordning())
        for isin in ordning:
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

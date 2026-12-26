"""Börsvärde, kassa och förbrukning för Biotechscreen (sedan 2026-12-26). Används av bio_bygg.py och bio_sf.py.

Källor i ordning:
- Förbrukning: BörsAPI:s kvartalsrapporter (borsapi/rapporter/<ISIN>.json), de senaste fyra kvartalens operativa kassaflöde. Kvartal med
  orimliga värden sorteras bort. Alla fyra finns: det lägsta av summan och medianen × 4, så att en engångsintäkt inte döljer förbrukningen.
  Tre finns: det lägsta av medianen × 4 och Yahoo. Färre: Yahoo.
- Kassa: Yahoo (tar med kortfristiga placeringar). Emissioner efter senaste rapporten (Netto_MSEK) räknas in,
  men bara så länge Yahoos kassa är densamma som när raden lades in (Kassa_fore_MSEK). Ändras den har en ny rapport kommit och pengarna finns redan där.
- Antal aktier: Yahoo, eller bio_emissioner.csv när en ny emission inte har slagit igenom där.

bio_emissioner.csv (handunderhållen, datarepot): Ticker,Datum,Aktier,Netto_MSEK,Kassa_fore_MSEK,Galler_till,Kalla,Not
  Aktier = totalt antal aktier efter emissionen (tomt = använd Yahoo), Netto_MSEK = pengar in efter kostnader som inte finns i senaste rapporten,
  Galler_till = nästa rapport plus ca två veckor; därefter används raden inte och bygget skriver en KONTROLL-rad."""
import json
from pathlib import Path
import numpy as np, pandas as pd

HER = Path(__file__).resolve().parent
IDAG = pd.Timestamp.now(tz="Europe/Stockholm").tz_localize(None).normalize()

def _nz(x): return None if x is None or (isinstance(x, float) and np.isnan(x)) else float(x)

def las_emissioner():
    p = HER / "bio_emissioner.csv"
    if not p.exists(): return {}
    d = pd.read_csv(p, parse_dates=["Datum", "Galler_till"])
    return {r.Ticker: r for r in d.itertuples()}

def kvartal(isin):
    """De senaste fyra kvartalens operativa kassaflöde ur BörsAPI, rensade: (lista [(period, MSEK)], antal bortsorterade, antal aktier i senaste rapport, period)."""
    p = HER / "borsapi" / "rapporter" / f"{isin}.json"
    if not isinstance(isin, str) or not p.exists(): return [], 0, None, None, None
    d = {}
    for x in json.loads(p.read_text(encoding="utf-8"))["data"]:
        if str(x.get("period", ""))[4:6] == "-Q" and x.get("report_type") == "CONSOLIDATED" and (x.get("currency") or "SEK") == "SEK": d[x["period"]] = x
    if not d: return [], 0, None, None, None
    ind = lambda k: int(k[:4]) * 4 + int(k[-1])
    sist = max(d, key=ind); ut, bort = [], 0; per = {ind(k): x for k, x in d.items()}
    for k in sorted(d, key=ind):
        if ind(k) <= ind(sist) - 4: continue
        x = d[k]; o, n, t = (_nz(x.get(q)) for q in ("operating_cash_flow", "net_cash_flow", "total_assets"))
        if o is None: continue
        orimlig = bool(t and abs(o) > 0.8 * t)                                             # nästan hela balansräkningen på ett kvartal
        c1, c0 = _nz(x.get("cash_and_equivalents")), _nz((per.get(ind(k) - 1) or {}).get("cash_and_equivalents"))
        if n is not None and c1 is not None and c0 is not None and t and abs(n - (c1 - c0)) > 0.5 * t: orimlig = True   # kassan rörde sig inte så
        if orimlig: bort += 1; continue
        ut.append((k, o / 1e6))
    alder = (IDAG.year * 4 + IDAG.quarter) - ind(sist)
    return (ut if alder <= 3 else []), bort, _nz(d[sist].get("shares_outstanding")), sist, _nz((per.get(ind(sist) - 3) or per.get(ind(sist) - 4) or {}).get("shares_outstanding"))

def finans(t, i, isin, kurs, em=None):
    em = las_emissioner() if em is None else em
    v = []                                                                                 # varningar (rubrik, text)
    e = em.get(t); giltig = e is not None and IDAG <= e.Galler_till
    ymc, ysh = _nz(i.marketCap), _nz(i.sharesOutstanding)
    kv, bort, bsh, per, bsh1 = kvartal(isin)
    eakt = _nz(e.Aktier) if giltig else None
    if eakt: mc, akt_k = eakt * kurs, "bolagets pressmeddelande"
    else: mc, akt_k = ymc or 0.0, "Yahoo"
    if not eakt and ymc and bsh and kurs:
        k_ = ymc / kurs / bsh
        if (k_ > 1.25 or k_ < 0.8) and not giltig: v.append(("Börsvärde osäkert", f"Yahoo och BörsAPI anger olika många aktier ({ymc / kurs / 1e6:.0f} mot {bsh / 1e6:.0f} miljoner). Kontrollera mot bolagets senaste besked."))
    cash, yocf = _nz(i.totalCash), _nz(i.operatingCashflow)
    rapport_kassa = cash; netto = (_nz(e.Netto_MSEK) or 0) * 1e6 if giltig else 0.0
    if netto:
        kf = _nz(e.Kassa_fore_MSEK)
        if cash is None or kf is None or abs(cash / 1e6 - kf) > max(0.5, 0.01 * kf): netto = 0.0   # ny rapport: undvik att räkna pengarna dubbelt
        else: cash += netto
    q = [x[1] * 1e6 for x in kv]
    bocf = min(sum(q), float(np.median(q)) * 4) if len(q) == 4 else None
    if len(q) == 3:
        bocf = float(np.median(q)) * 4
        if yocf is not None and yocf < bocf: bocf = None                                   # ofullständigt underlag: den försiktigare källan
    ocf, kf_k = (bocf, "BörsAPI") if bocf is not None else (yocf, "Yahoo")
    if bocf is not None and yocf is not None:
        if (bocf > 0) != (yocf > 0): v.append(("Kassaflöde: källorna skiljer sig", f"BörsAPI ger {bocf / 1e6:.0f} MSEK per år och Yahoo {yocf / 1e6:.0f}. Sidan räknar med BörsAPI. Läs senaste rapporten."))
        elif min(abs(bocf), abs(yocf)) > 0 and max(abs(bocf), abs(yocf)) / min(abs(bocf), abs(yocf)) > 3 and max(abs(bocf), abs(yocf)) > 30e6:
            v.append(("Kassaflöde: källorna skiljer sig", f"BörsAPI ger {bocf / 1e6:.0f} MSEK per år och Yahoo {yocf / 1e6:.0f}. Sidan räknar med BörsAPI. Läs senaste rapporten."))
    sj = ocf is not None and ocf > 0
    burn = -ocf if ocf is not None and ocf < 0 else None
    rw = round(cash / burn * 12, 1) if cash is not None and burn else None
    rw_fore = round(rapport_kassa / burn * 12, 1) if rapport_kassa is not None and burn and netto else None
    u1, u3 = _nz(i.Utspadning_1ar), _nz(i.Utspadning_3ar)
    if eakt and bsh1:
        ny1 = eakt / bsh1                                                                  # mot antalet i rapporten ett år tidigare
        if u3 is not None and u1 is not None: u3 = round((ny1 * (1 + u3 / 100) / (1 + u1 / 100) - 1) * 100, 1)
        u1 = round((ny1 - 1) * 100, 1)
    if bort: v.append(("Kvartal bortsorterat", f"{bort} kvartal i BörsAPI hade orimliga belopp och räknas inte med."))
    return dict(mc=mc, utsp1=u1, utsp3=u3, netto=netto, rapport_kassa=rapport_kassa, rw_fore=rw_fore, aktier=eakt or ysh, akt_k=akt_k, cash=cash, ocf=ocf, kf_k=kf_k, sjalvfin=bool(sj), burn=burn, runway=rw, varn=v, emission=e if giltig else None,
                utgangen=e is not None and not giltig, kvartal=kv, bort=bort, bsh=bsh, period=per)

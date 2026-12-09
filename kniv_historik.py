#!/usr/bin/env python3
"""
Knivhistorik: hur gick tidigare insynsköp efter kursfall i samma bolag?

För varje bolag tas alla insynsköp på minst 50 tkr (signalen belopp_50k i backtest.py)
som gjordes när aktien låg i fall (minst 20 % under 52v-högsta) eller snabbt fall
(minst 15 % lägre än 15 handelsdagar tidigare). Ett tillfälle per bolag och kvartal,
så att samma kursrörelse inte räknas flera gånger. Utfall = kursutveckling 6 månader
efter inträdet (dagen efter publicering), utan justering mot index.

Resultatet sparas i kniv_historik.json och läses av bygg_sida.py:
  {"MIDS": {"n": 12, "upp": 6, "ned": 3, "median": 10.9, "senast": "2026-03-12"}, ...}

Kör: python kniv_historik.py   (filen räknas annars om av bygg_sida.py när den är äldre än 7 dagar)
"""
import json
import time
from pathlib import Path

import pandas as pd

import backtest as bt

MAPP = Path(__file__).parent
FIL = "kniv_historik.json"
MAX_ALDER_DAGAR = 7


def berakna(mapp: Path = MAPP) -> dict:
    k, _ = bt.las_kop(mapp / "insiderkop.csv", mapp / "ticker_map.csv")
    kurser = bt.las_kurser(mapp / "kurser.csv")
    dates, px, raw, ar, tillstand = bt.bygg_marknad(kurser, None, bt.INDEX)
    typ, param = bt.SIGNALER["belopp_50k"]
    c = bt.karens(bt.kandidater(k, typ, param))
    h = bt.hantera_handelser(c, "belopp_50k", dates, px, raw, ar, tillstand, None)
    h = h[h["Villkor"].isin(["fall", "snabbt_fall"]) & h["R_6m"].notna()].copy()
    h["Publicerat"] = pd.to_datetime(h["Publicerat"])
    h["q"] = h["Publicerat"].dt.to_period("Q")
    h = h.sort_values("Publicerat").drop_duplicates(["Ticker", "q"])
    ut = {}
    for tk, g in h.groupby("Ticker"):
        r = g["R_6m"] * 100
        ut[tk.replace(".ST", "")] = {
            "n": int(len(r)), "upp": int((r >= 20).sum()), "ned": int((r <= -20).sum()),
            "median": round(float(r.median()), 1), "senast": g["Publicerat"].max().date().isoformat(),
        }
    return ut


def las(mapp: Path = MAPP) -> dict:
    """Läs kniv_historik.json; räkna om och spara om den saknas eller är äldre än 7 dagar."""
    f = mapp / FIL
    if f.exists() and time.time() - f.stat().st_mtime < MAX_ALDER_DAGAR * 86400:
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        d = berakna(mapp)
        f.write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf-8")
        return d
    except Exception as e:
        print(f"Knivhistorik kunde inte räknas: {e}")
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


if __name__ == "__main__":
    d = berakna(MAPP)
    (MAPP / FIL).write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"Sparade {FIL}: {len(d)} bolag")

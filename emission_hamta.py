"""Hämtar råa kurser (auto_adjust=False) och Yahoos splitar/justeringar för tickers i emission_tickers.txt till emission_kurser.csv.gz och emission_splits.csv.
Används av emission_test.py. Körs i GitHub Actions (emission.yml)."""
import pandas as pd, yfinance as yf, time
from pathlib import Path
T = Path("emission_tickers.txt").read_text().split(); K, S, L = [], [], []
for t in T:
    for f in range(3):
        try:
            h = yf.Ticker(t).history(start="2020-06-01", auto_adjust=False, actions=True)
            if len(h): break
        except Exception as e: L.append(f"{t} {type(e).__name__}")
        time.sleep(3)
    else: L.append(f"{t} tom"); continue
    h.index = h.index.tz_localize(None).normalize()
    K.append(pd.DataFrame({"Datum": h.index, "Ticker": t, "Open": h.Open.values, "High": h.High.values, "Close": h.Close.values, "Volume": h.Volume.values}))
    s = h[h["Stock Splits"] != 0]["Stock Splits"]; S += [(t, d.date(), v) for d, v in s.items()]
    time.sleep(0.2)
pd.concat(K).to_csv("emission_kurser.csv.gz", index=False); pd.DataFrame(S, columns=["Ticker", "Datum", "Split"]).to_csv("emission_splits.csv", index=False)
Path("emission_logg.txt").write_text(f"{len(K)} av {len(T)} hämtade, {len(S)} justeringar\n" + "\n".join(L))

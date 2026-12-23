"""Hämtar daglig OHLC (öppning, högsta, lägsta, stängning, volym) från Yahoo 2015-06-01 till i dag för aktierna i
trapp10_tickers.txt. Skriver ohlc10.csv.gz (Datum,Ticker,Open,High,Low,Close,Volume; ojusterade kurser, splitjusterade av Yahoo)
och ohlc10_logg.txt. Används av trapp_urvaltest_ohlc.py (Trappans urvalstest med intradagsfyllnad). Körs i GitHub Actions."""
import sys, time
from pathlib import Path
import pandas as pd, yfinance as yf
tick = [t.strip() for t in (Path(__file__).resolve().parent / "trapp10_tickers.txt").read_text().split() if t.strip()]
ut, logg = [], []
for i in range(0, len(tick), 20):
    grp = tick[i:i + 20]
    for forsok in range(3):
        try:
            d = yf.download(grp, start="2015-06-01", auto_adjust=False, group_by="ticker", progress=False, threads=True)
            break
        except Exception as e:
            logg.append(f"fel {grp[0]}…: {e}"); time.sleep(10)
    else:
        continue
    for t in grp:
        try:
            x = d[t][["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
        except Exception:
            logg.append(f"{t}: ingen data"); continue
        if x.empty: logg.append(f"{t}: tom"); continue
        x = x.reset_index().rename(columns={"Date": "Datum"}); x.insert(1, "Ticker", t)
        ut.append(x); logg.append(f"{t}: {len(x)} dagar {x.Datum.min():%Y-%m-%d}–{x.Datum.max():%Y-%m-%d}")
    time.sleep(2)
D = pd.concat(ut, ignore_index=True)
D["Datum"] = pd.to_datetime(D.Datum).dt.strftime("%Y-%m-%d")
for c in ["Open", "High", "Low", "Close"]: D[c] = D[c].round(4)
D.to_csv("ohlc10.csv.gz", index=False, compression="gzip")
Path("ohlc10_logg.txt").write_text(f"{pd.Timestamp.now():%Y-%m-%d %H:%M} {D.Ticker.nunique()} aktier, {len(D)} rader\n" + "\n".join(logg) + "\n")
print(D.Ticker.nunique(), "aktier", len(D), "rader")

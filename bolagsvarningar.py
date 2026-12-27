"""Varningsmärken per bolag ur BörsAPI-datan (svenska bolag), testade 2026-12-22/23 (projektdokumentet claude/borsapi-test.md).

  import bolagsvarningar; v = bolagsvarningar.las(MAPP)     # dict ticker (t.ex. "HNSA.ST") -> lista av varningar
  varje varning: {"kod": "blank"|"rapport"|"kassa", "text": kort märke, "info": längre förklaring}

Regler (samma gränser som i testerna):
  blank   - sammanlagd blankning minst 2 % enligt senaste ögonblicksbilden i borsapi/blankning_totalt.csv (högst 10 dagar gammal).
            Insynsköp i sådana bolag har gått ungefär som andra insynsköp: 60 % gick sämre än index på 6 månader mot 58 %
            för övriga (318 fall sedan 2021, omräknat 2026-12-27). Den tidigare siffran, −4 till −5 %, räknade avslutade
            blankningar som öppna.
  rapport - senaste kvartalsrapporten (publicerad senast för 100 dagar sedan) var svag: rörelseresultatets förändring mot samma
            kvartal året innan delat med omsättningen högst −4,35 % (sämsta femtedelen) OCH omsättningstillväxt högst +2,7 %
            (sämsta 40 %). Gav −6,2 % mot index på 60 dagar.
  kassa   - fritt kassaflöde i snitt negativt de senaste fyra kvartalen och kassan räcker under 4 kvartal (senaste rapport högst
            200 dagar gammal). Gav −4,7 % (60 d) och −8,5 % (120 d) mot index; förlustbolag −11,8 % (120 d) och 22 % fick minst 10 %
            fler aktier inom två kvartal, vinstbolag −7,5 % och 7 %.
Saknas data blir det ingen varning (frånvaro av varning betyder inte att bolaget är kontrollerat).
"""
import json
from pathlib import Path

import pandas as pd

SUE_GRANS, TILLV_GRANS, BLANK_GRANS, KASSA_KV = -0.0435, 0.027, 2.0, 4


def _nf(x, d=1):
    return f"{x:.{d}f}".replace(".", ",").replace("-", "−")


def las(mapp):
    mapp = Path(mapp)
    idag = pd.Timestamp.now().normalize()
    tm = pd.read_csv(mapp / "ticker_map.csv")
    tm = tm[tm.Status.isin(["ok", "manuell"])].dropna(subset=["ISIN", "Ticker"]).drop_duplicates("ISIN")
    isin2tk = dict(zip(tm.ISIN, tm.Ticker))
    ut = {}

    def lagg(isin, v):
        tk = isin2tk.get(isin)
        if tk: ut.setdefault(tk, []).append(v)

    # blankning
    p = mapp / "borsapi" / "blankning_totalt.csv"
    if p.exists():
        b = pd.read_csv(p, parse_dates=["datum"])
        if len(b) and (idag - b.datum.max()).days <= 10:
            s = b[b.datum == b.datum.max()]
            for r in s.itertuples():
                if pd.notna(r.total) and r.total >= BLANK_GRANS:
                    lagg(r.isin, {"kod": "blank", "text": f"Blankad {_nf(r.total)} %",
                                  "info": f"{_nf(r.total, 2)} % blankat av {int(r.antal) if pd.notna(r.antal) else '?'} aktörer ({r.datum:%Y-%m-%d}). "
                                          "Insynsköp i bolag med över 2 % blankning har gått ungefär som andra insynsköp: 6 av 10 gick sämre än index på 6 månader."})

    # rapporter
    for f in (mapp / "borsapi" / "rapporter").glob("*.json"):
        isin = f.stem
        if isin not in isin2tk: continue
        try:
            d = pd.DataFrame(json.loads(f.read_text(encoding="utf-8"))["data"])
        except Exception:
            continue
        if d.empty or "report_date" not in d: continue
        d["rd"] = pd.to_datetime(d.report_date, errors="coerce")
        d = d[d.rd <= idag].sort_values(["period", "rd"]).drop_duplicates("period", keep="last").sort_values("period")
        if d.empty: continue
        d["ebit"] = d.get("adjusted_operating_income", pd.Series(index=d.index, dtype=float)).fillna(d.get("operating_income"))
        last = d.iloc[-1]; alder = (idag - last.rd).days
        # svag rapport
        if alder <= 100:
            prev = d[d.period == f"{int(str(last.period)[:4]) - 1}{str(last.period)[4:]}"]
            if len(prev) and last.revenue and prev.iloc[0].revenue and pd.notna(last.ebit) and pd.notna(prev.iloc[0].ebit):
                pv = prev.iloc[0]
                sue = (last.ebit - pv.ebit) / abs(last.revenue); tillv = last.revenue / pv.revenue - 1
                if sue <= SUE_GRANS and tillv <= TILLV_GRANS:
                    enh = 1e6
                    lagg(isin, {"kod": "rapport", "text": f"Svag rapport {last.period}",
                                "info": f"Rapport {last.rd:%Y-%m-%d} ({last.period}): rörelseresultat {_nf(last.ebit / enh, 0)} Mkr mot {_nf(pv.ebit / enh, 0)} "
                                        f"året innan, omsättning {'+' if tillv >= 0 else ''}{_nf(tillv * 100)} %. Svaga rapporter har fortsatt "
                                        "att gå ca 6 % sämre än index de följande 60 dagarna."})
        # kassa
        if alder <= 200 and "free_cash_flow" in d:
            l4 = d.tail(4)
            if len(l4) == 4 and l4.free_cash_flow.notna().all() and pd.notna(last.get("cash_and_equivalents")):
                fcf = l4.free_cash_flow.mean()
                if fcf < 0:
                    kv = last.cash_and_equivalents / -fcf
                    if kv < KASSA_KV:
                        vinst = pd.notna(l4.ebit).all() and l4.ebit.sum() > 0
                        lagg(isin, {"kod": "kassa", "text": f"Kassaflöde negativt, kassa ~{_nf(kv)} kv" if vinst else f"Kassa ~{_nf(kv)} kv, förlust",
                                    "info": f"Kassa {_nf(last.cash_and_equivalents / 1e6, 0)} Mkr ({last.period}) och fritt kassaflöde i snitt "
                                            f"{_nf(fcf / 1e6, 0)} Mkr per kvartal: räcker ca {_nf(kv)} kvartal. Bolag med under 4 kvartal har gått "
                                            + ("ca 6–8 % sämre än index på 120 dagar. Bolaget går med vinst, så nyemission är mindre trolig (7 % fick minst 10 % fler aktier inom två kvartal)."
                                             if vinst else "ca 12 % sämre än index på 120 dagar, och 22 % fick minst 10 % fler aktier inom två kvartal (nyemissionsrisk).")})
    return ut


if __name__ == "__main__":
    import sys
    v = las(sys.argv[1] if len(sys.argv) > 1 else ".")
    for tk, xs in sorted(v.items()):
        print(tk, " | ".join(x["text"] for x in xs))

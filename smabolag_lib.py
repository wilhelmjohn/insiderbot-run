"""Gemensam logik för småbolagsscreenen (felprisade småbolag): urval, nyckeltal och rangordning.

Samma regler som backtestet (smabolag_test.py, test 3 i projektdokumentet borsapi-test.md):
  urval      börsvärde 0,3–5 mdr, median omsättning >= 1 Mkr/dag (60 d), intäkter >= 50 Mkr (4 kv),
             rapporter i SEK, inte Financial Services / Real Estate
  billighet  rang på EV/EBIT (lågt) + FCF/EV (högt)
  kvalitet   rörelsevinst alla kvartal och nettoskuld <= 30 % av börsvärdet
  bort       blankning >= 2 % och svag senaste rapport (resultat och tillväxt mot samma kvartal i fjol)
Bara siffror som var publicerade vid datumet (publiceringsdatum, annars periodslut + 60 dagar).
"""
import glob, json, re
from pathlib import Path
import numpy as np
import pandas as pd

MCAP_MIN, MCAP_MAX, MINOMS, MINREV = 3e8, 5e9, 1e6, 5e7


def las_rapporter(mapp="borsapi/rapporter"):
    rows, namn = [], {}
    for f in glob.glob(f"{mapp}/*.json"):
        isin = Path(f).stem
        for r in json.load(open(f)).get("data", []):
            r["isin"] = isin; rows.append(r)
            c = r.get("company")
            if isinstance(c, dict) and c.get("name"): namn[isin] = c["name"]
    R = pd.DataFrame(rows)
    R = R[(R.currency == "SEK") & (R.period_months == 3) & R.period.astype(str).str.match(r"^\d{4}-Q[1-4]$")].copy()
    R["ar"] = R.period.str[:4].astype(int); R["q"] = R.period.str[-1].astype(int)
    R["pslut"] = pd.to_datetime(R.ar.astype(str) + "-" + (R.q * 3).astype(str) + "-01") + pd.offsets.MonthEnd(0)
    pub = pd.to_datetime(R.published_at, errors="coerce")
    rd = pd.to_datetime(R.report_date, errors="coerce")
    kand = R.pslut + pd.Timedelta(days=60)
    kand = kand.where(~((rd > R.pslut) & (rd < R.pslut + pd.Timedelta(days=120))), rd)
    R["kand"] = kand.where(~((pub > R.pslut) & (pub < R.pslut + pd.Timedelta(days=120))), pub)
    R["qn"] = R.ar * 4 + R.q
    for c in ["revenue", "operating_income", "free_cash_flow", "cash_and_equivalents", "short_term_debt",
              "long_term_debt", "shares_outstanding", "net_income"]:
        R[c] = pd.to_numeric(R[c], errors="coerce")
    R = R.sort_values(["isin", "qn"]).drop_duplicates(["isin", "qn"], keep="last")
    return R, namn


def las_blankning(mapp="borsapi/blankning"):
    B = []
    for f in glob.glob(f"{mapp}/*.json"):
        for r in json.load(open(f)).get("data", []):
            B.append((Path(f).stem, r.get("holder_name"), r.get("position_date"), float(r.get("percentage") or 0)))
    B = pd.DataFrame(B, columns=["isin", "holder", "datum", "pct"])
    B["datum"] = pd.to_datetime(B.datum, errors="coerce")
    B = B.dropna().sort_values("datum")
    return {i: g for i, g in B.groupby("isin")}


def blankat(BG, isin, t):
    """Summa av innehavarnas senast kända positioner (%) vid dagen t, för historik.
    BörsAPI sparar en position som gått under FI:s gräns för offentliggörande (0,5 %) som exakt 0,50.
    Den är alltså avslutad, så bara det som ligger över 0,50 räknas. Innehav under 0,5 % syns inte här."""
    b = BG.get(isin)
    if b is None: return 0.0
    b = b[b.datum <= t]
    if b.empty: return 0.0
    s = b.groupby("holder").pct.last()
    return float(s[s > 0.5].sum())


def _emittent(s):
    """Bolagsnamn utan bolagsform, för att para ihop FI:s emittentnamn med våra bolag."""
    s = re.sub(r"\(.*?\)", " ", str(s).lower())
    s = re.sub(r"\b(aktiebolag|aktiebolaget|ab|publ|group|holding|plc|ltd)\b", " ", s)
    return re.sub(r"[^a-zåäö0-9]", "", s)


def las_fi_total(t, fil="blankning.csv", max_alder=10):
    """FI:s samlade blankning per bolag i dag (alla positioner från 0,1 %) som {namn utan bolagsform: %}.
    Filen skrivs av blankning.py varje dag. Tom om den saknas eller är äldre än max_alder dagar vid t."""
    if not Path(fil).exists(): return {}
    d = pd.read_csv(fil)
    senast = pd.to_datetime(d.Datum, errors="coerce").max()
    if pd.isna(senast) or (t - senast).days > max_alder: return {}
    return d.groupby(d.Emittent.map(_emittent)).Niva.max().to_dict()


def blankat_nu(FI, BG, isin, t, *namn):
    """Blankning i dag (%): FI:s total om bolaget hittas på något av namnen, annars de offentliga positionerna."""
    for n in namn:
        v = FI.get(_emittent(n))
        if v is not None: return float(v)
    return blankat(BG, isin, t)


def observation(g, t, pris, oms, splitf):
    """Nyckeltal för ett bolag vid datum t ur dess rapporter g (bara de som var kända vid t)."""
    g = g.tail(8)
    s4 = g[g.qn > g.qn.iloc[-1] - 4]
    if len(s4) < 3: return None
    if (t - s4.pslut.iloc[-1]).days > 200: return None
    skala = 4 / len(s4)
    sist = s4.iloc[-1]
    sh = sist.shares_outstanding
    if not sh or pd.isna(sh) or sh <= 0: return None
    mcap = pris * sh * splitf
    ebit = s4.operating_income.sum() * skala
    rev = s4.revenue.sum() * skala
    fcf = s4.free_cash_flow.sum() * skala
    def v(x): return 0.0 if pd.isna(x) else float(x)
    nd = v(s4.short_term_debt.iloc[-1]) + v(s4.long_term_debt.iloc[-1]) - v(s4.cash_and_equivalents.iloc[-1])
    ev = mcap + nd
    fg = g[g.qn == sist.qn - 4]
    sue = growth = np.nan
    if len(fg) and sist.revenue:
        sue = (sist.operating_income - fg.operating_income.iloc[0]) / sist.revenue
        growth = sist.revenue / fg.revenue.iloc[0] - 1 if fg.revenue.iloc[0] else np.nan
    return dict(mcap=mcap, oms=oms, ebit=ebit, rev=rev, fcf=fcf, nd=nd, ev=ev, pris=pris,
                allpos=bool((s4.operating_income > 0).all()), sue=sue, growth=growth,
                senaste=sist.period, marginal=ebit / rev if rev else np.nan)


def rangordna(U):
    """Lägger till ev_ebit, fcf_ev, vrank, kval, svag och ok (= med i strategin)."""
    U = U.copy()
    U["ev_ebit"] = np.where(U.ebit > 0, U.ev / U.ebit, np.nan)
    U["fcf_ev"] = np.where(U.ev > 0, U.fcf / U.ev, np.nan)
    U["vrank"] = U.ev_ebit.rank(pct=True) + U.fcf_ev.rank(pct=True, ascending=False)
    U["kval"] = U.allpos & (U.nd / U.mcap <= 0.3)
    U["svag"] = (U.sue <= -0.0435) & (U.growth <= 0.027)
    U["ok"] = U.ev_ebit.notna() & U.kval & ~((U.blank >= 2) | U.svag)
    return U.sort_values(["ok", "vrank"], ascending=[False, True])

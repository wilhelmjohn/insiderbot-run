#!/usr/bin/env python3
"""
Översikt över alla trackers (för dashboarden "Trackeröversikt").

Läser statusfilerna i datarepot och skriver oversikt.json: {rows, kurvor, meta}.
  rows   = en rad per tracker med samma kolumner (start, affärer, resultat, mot index, öppna, läge)
  kurvor = utveckling över tid: datum, tracker, serie, varde, enhet ("%" eller "kr")
Trappan demo ligger i en artefakts databas, inte i repot: ge snapshot och cfg/main som JSON-filer
(--trapp-snap, --trapp-cfg), annars hoppas raden över.

  python3 oversikt.py <datarepo> [--trapp-snap snap.json --trapp-cfg cfg.json] > oversikt.json
"""
import argparse, json, sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("repo")
ap.add_argument("--trapp-snap")
ap.add_argument("--trapp-cfg")
ap.add_argument("--ut", help="mapp: skriv trackers.json och kurvor.json i stället för allt till stdout")
a = ap.parse_args()
R = Path(a.repo)
J = lambda f: json.loads((R / f).read_text()) if (R / f).exists() else None
idag = datetime.now(ZoneInfo("Europe/Stockholm")).date()
rows, kurvor = [], []

LANK = {
    "divergens": "https://claude.ai/artifact/V5DoqLGTqMiLmyFWFMFe88",
    "ras": "https://claude.ai/artifact/9u7xvSdRFgmmofUkYTNhBk",
    "trappan": "https://claude.ai/artifact/ETLZyNE3Jh4Jp9APHBA6Kj",
    "indexboost": "https://claude.ai/artifact/HRCHPPWP6553fsnFmNdwfj",
    "smabolag": "https://claude.ai/artifact/YSgekaMdBDbBXEfz3qC1gh",
    "bud": "https://claude.ai/artifact/TncoyHgiXWvoPcEKv4VWJY",
    "trappscreen": "https://claude.ai/artifact/Mis8w1jwr9hQm8CyFGGUHt",
    "bevakning": "https://claude.ai/artifact/4hi1JrjeYgkbTPsVWXfJQq",
}


def fkr(x):
    return f"{x:+,.0f} kr".replace(",", " ")


def rad(**k):
    base = dict(id=None, tracker=None, kategori="Strategitest", typ="papper", start=None, affarer=None, stangda=None,
                vinnare=None, res_kr=None, idx_kr=None, res_pct=None, index_pct=None, oppna=None, lage="",
                uppdaterad=None, lank=None)
    base.update(k)
    if base["res_pct"] is not None and base["index_pct"] is not None:
        base["mot_index_pe"] = round(base["res_pct"] - base["index_pct"], 2)
    elif base["res_kr"] is not None and base["idx_kr"] is not None:
        base["mot_index_kr"] = round(base["res_kr"] - base["idx_kr"])
    rows.append(base)


def kumulativ(tracker, serie, par):
    s = 0
    per = defaultdict(float)
    for d, kr in par:
        per[d] += kr
    for d in sorted(per):
        s += per[d]
        kurvor.append(dict(datum=d, tracker=tracker, serie=serie, varde=round(s), enhet="kr"))


# --- Divergensscreen: facit per signaltyp (loggade samma dag som signalen) ---
f = J("divergens_facit.json")
try:
    _h = (R / "divergens.html").read_text(encoding="utf-8")
    DM = json.JSONDecoder().raw_decode(_h[_h.index('{"meta"'):])[0]["meta"]
except (FileNotFoundError, ValueError):
    DM = {}
if f:
    namn = {"koplage": "Köpläge", "avvakta": "Avvakta"}
    for kalla, n in namn.items():
        sig = [s for s in f["signaler"] if s.get("kalla") == "screen" and s.get("status") == n]
        st = [s for s in sig if s.get("utfall") and not s["utfall"].get("oppen")]
        if not sig:
            continue
        kr = sum(s["utfall"].get("kr") or 0 for s in st)
        ik = sum(s["utfall"].get("idx_kr") or 0 for s in st)
        r = [s["utfall"]["r"] for s in st if s["utfall"].get("r") is not None]
        rad(id=f"div_{kalla}", tracker=f"Divergensscreen · {n}", start=f["start"], affarer=len(sig), stangda=len(st),
            vinnare=sum(1 for s in st if (s["utfall"].get("kr") or 0) > 0), res_kr=round(kr), idx_kr=round(ik),
            oppna=len(sig) - len(st), lage=f"Snitt {sum(r)/len(r):+.2f} R per affär, 500 kr risk".replace(".", ",", 1) if r else "",
            uppdaterad=f.get("kursdag"), lank=LANK["divergens"])
        kumulativ(f"Divergens {n}", n, [(s["utfall"]["slutdag"], s["utfall"].get("kr") or 0) for s in st if s["utfall"].get("slutdag")])

# --- Divergens egna affärer ---
P = DM.get("portfolj")
if P:
    af = P.get("affarer", [])
    op = [x for x in af if not x.get("stangd")]
    st = [x for x in af if x.get("stangd")]
    rad(id="div_egna", tracker="Divergens · egna affärer", typ="riktiga", start=P.get("start"), affarer=len(af),
        stangda=len(st), vinnare=sum(1 for x in st if (x.get("real", 0) + x.get("oreal", 0)) > 0),
        res_kr=round(P.get("real", 0) + P.get("oreal", 0)), oppna=len(op),
        lage=f"Dina köp på Nordnet. Realiserat {P.get('real', 0):+.0f} kr, orealiserat {P.get('oreal', 0):+.0f} kr",
        uppdaterad=DM.get("kursdag"), lank=LANK["divergens"])

# --- Rasbevakning ---
rf = R / "ras.html"
if rf.exists():
    t = rf.read_text(encoding="utf-8")
    i = t.find("const DATA=")
    if i >= 0:
        dec = json.JSONDecoder()
        D, _ = dec.raw_decode(t[i + len("const DATA="):].lstrip())
        fa = D.get("facit", [])
        kl = [x for x in fa if x.get("klar")]
        op = [x for x in fa if not x.get("klar")]
        kr = sum(x.get("kr") or 0 for x in fa)
        rad(id="ras", tracker="Rasbevakning (blankning)", start=D["meta"].get("start"), affarer=len(fa), stangda=len(kl),
            vinnare=sum(1 for x in kl if (x.get("kr") or 0) > 0), res_kr=round(kr), oppna=len(op),
            lage=(f"Öppna: {', '.join(x['namn'] for x in op)}" if op else "Inga öppna blankningar") + " · 500 kr risk per affär, inkl. orealiserat",
            uppdaterad=D["meta"].get("kursdag"), lank=LANK["ras"])
        kumulativ("Rasbevakning", "Rasbevakning", [(x["slutdag"], x.get("kr") or 0) for x in kl if x.get("slutdag")])

# --- Trappan demo (eToro demokonto) ---
if a.trapp_snap and a.trapp_cfg:
    def las(fn):
        for line in open(fn, encoding="utf-8"):
            j = line.find("{")
            if j >= 0:
                try:
                    o = json.loads(line[j:])
                    return o.get("data", o)
                except json.JSONDecodeError:
                    pass
        return json.load(open(fn))
    snap, cfg = las(a.trapp_snap), las(a.trapp_cfg)
    # Aktierna är inte märkta per test i snapshoten, så båda testen redovisas tillsammans.
    trapp = 0.0
    for tk, st_ in snap.get("stocks", {}).items():
        trapp += st_.get("realized") or 0
        for lot in st_.get("lots", []):
            trapp += lot["units"] * ((st_.get("price") or lot["rate"]) - lot["rate"])
    idxv = sum(ix.get("value", 0) - ix.get("cost", 0) + ix.get("realized", 0) for ix in snap.get("index", {}).values())
    alloc = sum(t["allocation"] for t in cfg.get("tests", {}).values()) or cfg.get("allocation", 50000)
    tot = trapp + idxv
    omx = (snap["omx"] / cfg["omxBase"] - 1) * 100 if snap.get("omx") and cfg.get("omxBase") else None
    rad(id="trappan", tracker="Trappan demo (eToro, båda testen)", typ="demo", start=cfg.get("start"),
        affarer=len(snap.get("stocks", {})), oppna=sum(1 for x in snap.get("stocks", {}).values() if x.get("lots")),
        res_kr=round(tot), res_pct=round(tot / alloc * 100, 2), index_pct=round(omx, 2) if omx is not None else None,
        lage=f"Trappan {fkr(trapp)}, kassa i index {fkr(idxv)}, av {alloc:,} kr avsatt".replace(f"{alloc:,}", f"{alloc:,}".replace(",", " ")),
        uppdaterad=snap.get("date"), lank=LANK["trappan"])

# --- Indexboost ---
ib = J("indexboost.json")
if ib:
    k = ib["papper"].get("kurva") or []
    s = ib["facit"]["sammanfattning"]
    rad(id="indexboost", tracker="Indexboost (2x OMXS30 vid oro)", start=ib.get("start"),
        affarer=len(ib["papper"].get("affarer") or []), oppna=1 if ib["papper"].get("lage") == "inne" else 0,
        res_pct=round((k[-1][1] - 1) * 100, 2) if k else None, index_pct=round((k[-1][2] - 1) * 100, 2) if k else None,
        lage=f"Läge: {ib['papper'].get('lage')}. VIX {ib.get('vix')}, RSI(9) {ib.get('rsi9')}. Historiskt {s['strategi_ar']*100:.1f} %/år mot index {s['index_ar']*100:.1f} %".replace(".", ",").replace(", VIX", ". VIX").replace(", Historiskt", ". Historiskt"),
        uppdaterad=ib.get("uppdaterad"), lank=LANK["indexboost"])
    for d, st, ix, *_ in k:
        kurvor += [dict(datum=d, tracker="Indexboost", serie="Indexboost", varde=round((st - 1) * 100, 2), enhet="%"),
                   dict(datum=d, tracker="Indexboost", serie="OMXS30 (Indexboost)", varde=round((ix - 1) * 100, 2), enhet="%")]

# --- Småbolagsscreen ---
sb = J("smabolag.json")
if sb:
    k = sb.get("kurva") or []
    rad(id="smabolag", tracker="Småbolagsscreen", start=sb.get("start"), affarer=len(sb.get("innehav") or []),
        oppna=len(sb.get("innehav") or []), res_pct=round((k[-1][1] - 1) * 100, 2) if k else None,
        index_pct=round((k[-1][3] - 1) * 100, 2) if k else None,
        lage=f"{len(sb.get('innehav') or [])} innehav. Alla småbolag {((k[-1][2]-1)*100 if k else 0):+.1f} %".replace(".", ",").replace("innehav,", "innehav.") + f". Nästa ombalansering {sb.get('nasta_ombal')}",
        uppdaterad=sb.get("datum"), lank=LANK["smabolag"])
    for d, st, al, ix in k:
        kurvor += [dict(datum=d, tracker="Småbolagsscreen", serie="Småbolagsscreen", varde=round((st - 1) * 100, 2), enhet="%"),
                   dict(datum=d, tracker="Småbolagsscreen", serie="OMXSPI (Småbolag)", varde=round((ix - 1) * 100, 2), enhet="%")]

# --- Budbevakaren ---
bs = J("bud_status.json")
if bs:
    akt = [b for b in bs["bud"] if b["status"] == "aktivt"]
    med = [b for b in akt if b.get("arlig") is not None]
    bast = max(med, key=lambda b: b["arlig"], default=None)
    rad(id="bud", tracker="Budbevakaren (uppköpsbud)", kategori="Bevakning", typ="bevakning", oppna=len(akt),
        lage=(f"{sum(1 for b in akt if b.get('lage'))} i läge. Bäst per år: {bast['namn']} " + f"{bast['spread']*100:+.1f} % ({bast['arlig']*100:+.0f} %/år)".replace(".", ",") if bast else "Inga bud med kurs"),
        uppdaterad=bs.get("uppdaterad", "")[:10], lank=LANK["bud"])

# --- Trappscreen ---
tl = J("trapp_lage.json")
if tl:
    c = defaultdict(int)
    for v in tl["lage"].values():
        c[v] += 1
    rad(id="trappscreen", tracker="Trappscreen", kategori="Bevakning", typ="bevakning", oppna=c["k"],
        lage=f"{c['k']} i Köpläge, {c['n']} neutrala, {c['a']} avvakta", uppdaterad=tl.get("datum"), lank=LANK["trappscreen"])

# --- Bevakningslistan (insiderköp) ---
bf = R / "bevakning.csv"
if bf.exists():
    b = pd.read_csv(bf)
    regel = b[b["Regel"].astype(str).str.strip().str.lower().isin(["ja", "true", "1", "regelträff", "x"])] if "Regel" in b else b.iloc[0:0]
    rad(id="bevakning", tracker="Bevakningslistan (insiderköp)", kategori="Bevakning", typ="bevakning", oppna=len(b),
        lage=f"{len(b)} bolag bevakas" + (f", {len(regel)} regelträffar" if len(regel) else ""),
        uppdaterad=str(idag), lank=LANK["bevakning"])

kod = Path(__file__).read_text(encoding="utf-8")
meta = [{"label": "oversikt.py", "value": kod, "type": "code", "lang": "python"},
        {"label": "Indata", "value": "wilhelmjohn/insiderbot: divergens_facit.json, divergens.html, ras.html, indexboost.json, smabolag.json, bud_status.json, trapp_lage.json, bevakning.csv; Trappan demo: sidans databas (snap/<senaste dag>, cfg/main)"},
        {"label": "Skapad", "value": datetime.now(ZoneInfo("Europe/Stockholm")).strftime("%Y-%m-%d %H:%M")}]
if a.ut:
    ut = Path(a.ut); ut.mkdir(parents=True, exist_ok=True)
    (ut / "trackers.json").write_text(json.dumps({"rows": rows, "meta": meta}, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    (ut / "kurvor.json").write_text(json.dumps({"rows": kurvor, "meta": meta}, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(f"{len(rows)} trackers, {len(kurvor)} kurvpunkter -> {ut}")
else:
    print(json.dumps({"rows": rows, "kurvor": kurvor, "meta": meta}, ensure_ascii=False, allow_nan=False))

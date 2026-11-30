"""Påminnelse 17:00 från Divergensscreen: alla aktier som står i Köpläge just nu, så att Wilhelm hinner köpa
före stängningen i Stockholm 17:30 (Wilhelm 2026-11-30: missar ofta köpet dagen efter signalen).

  python divergens_paminnelse.py          # skickar notisen (kräver NTFY_TOPIC)
  python divergens_paminnelse.py --prov   # skriver bara ut

Körs i divergens_live.yml efter ett preliminärt bygge (input paminnelse=true), så kurserna är högst ca 15 min gamla.
Tar med Köpläge från tidigare dagar (bekräftade) och dagens nya (preliminära, bekräftas först vid stängningen).
Aktier han redan äger (öppen position i divergens_positioner.json) tas bort. Oslo stänger 16:20 och Köpenhamn 17:00,
så de aktierna står under en egen rad. Inget Köpläge = ingen notis.
"""
import json, subprocess, sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

LANK = "https://claude.ai/artifact/V5DoqLGTqMiLmyFWFMFe88"
prov = "--prov" in sys.argv
idag = datetime.now(ZoneInfo("Europe/Stockholm")).strftime("%Y-%m-%d")

status = json.load(open("divergens_status.json", encoding="utf-8"))
agda = set()
if Path("divergens_positioner.json").exists():
    pf = json.load(open("divergens_positioner.json", encoding="utf-8"))
    agda = {p["ticker"] for p in pf.get("positioner", []) if not p.get("stangd")}

f = lambda x: f"{x:,.2f}".replace(",", " ").replace(".", ",")
kort = lambda t: t.rsplit(".", 1)[0]


def rad(t, v):
    n = v["niv"]; val = "" if v.get("valuta", "SEK") == "SEK" else f" {v['valuta']}"
    kurs = v.get("kurs") or n["kop"]
    avv = (kurs / n["kop"] - 1) * 100
    nu = f" (nu {f(kurs)}, {avv:+.1f} %)" if abs(avv) >= 0.5 else ""
    return (f"{v['namn']} ({kort(t)}): köp {f(n['kop'])}{val}{nu}, stopp {f(n['stopp'])}, "
            f"mål {f(n['m2'])} / {f(n['m3'])}, {n['antal']} st")


kop = [(t, v) for t, v in status.items()
       if not t.startswith("_") and v.get("status") == "Köpläge" and v.get("niv") and t not in agda]
if not kop:
    print("Inget Köpläge just nu, ingen påminnelse.")
    sys.exit(0)

sthlm = [(t, v) for t, v in kop if t.endswith(".ST")]
ovr = [(t, v) for t, v in kop if not t.endswith(".ST")]
bekr = [(t, v) for t, v in sthlm if v["niv"]["signaldag"] != idag]
prel = [(t, v) for t, v in sthlm if v["niv"]["signaldag"] == idag]

delar = []
if bekr:
    delar.append("Köpläge, köp före 17:30:\n" + "\n".join(rad(t, v) for t, v in bekr))
if prel:
    delar.append("Nytt i dag (preliminärt, bekräftas vid stängningen):\n" + "\n".join(rad(t, v) for t, v in prel))
if ovr:
    delar.append("Oslo/Köpenhamn har stängt, lägg order i morgon:\n" + "\n".join(rad(t, v) for t, v in ovr))
text = "\n\n".join(delar)
titel = "17:00 Köpläge: " + ", ".join(v["namn"] for _, v in kop)
print(titel); print(text)
if not prov:
    r = subprocess.run([sys.executable, "notis.py", "--sida", text, "--titel", titel, "--lank", LANK,
                        "--prio", "4" if sthlm else "3"])
    sys.exit(r.returncode)

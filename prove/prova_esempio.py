"""Il puzzle di esempio dell'app, dalle foto alla soluzione, confrontato con la risposta giusta.

    python -m prove.turno python -m prove.prova_esempio <cartella dati>

L'esempio si rifà con `python -m test.finto <figura> <cartella> --foto 4x3`: la sua `verita.json` sta in incastro-prove/esempio.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

from incastro import esempio
from incastro.motore import Motore
from incastro.progetto import Archivio

from .dati import CARTELLA


def main():
    archivio, detti = Archivio(Path(sys.argv[1])), []
    inizio = time.time()

    def evento(tipo, dati):
        lav = dati.get("lavoro") if tipo == "lavoro" else None
        if lav and (not detti or detti[-1] != lav["testo"]):
            detti.append(lav["testo"])
            print(f"    {time.time() - inizio:5.1f}s {lav['testo']}", flush=True)

    motore = Motore(archivio, evento)
    p = esempio.crea(archivio)
    print(f"{p.id}: copiato in {time.time() - inizio:.1f}s", flush=True)
    motore.risolvi(p)
    while motore.occupato(p):
        time.sleep(0.2)
    d = p.copia()
    print({k: v for k, v in d["raccolta"].items() if k != "foto"})
    print(d["soluzione"])
    v = json.loads((CARTELLA / "esempio" / "verita.json").read_text(encoding="utf-8"))
    r, m = motore.leggi(p, "raccolta"), motore.leggi(p, "montato")
    vero = np.full(len(r.pezzi), -1)
    for n, q in enumerate(r.pezzi):
        k, i = q.viste[0]
        dist = np.hypot(*(np.array(v["foto"][k]["centri"]) - r.trovati[k][i].contorno.mean(0)).T)
        if dist.min() < 0.4 * r.casella:
            vero[n] = v["casella"][int(dist.argmin())]
    giusti = np.array([q >= 0 and vero[q] == c for c, q in enumerate(m.pezzo)])
    print(f"pezzi trovati {len(r.pezzi)} su {len(v['casella'])}, al posto giusto {giusti.sum()} su {len(giusti)}")
    for s, nome in ((3, "sicuri"), (2, "probabili"), (1, "dubbi")):
        k = m.sicurezza == s
        print(f"  {nome}: {k.sum()}, di cui sbagliati {(k & ~giusti).sum()}")
    print(f"tutto in {time.time() - inizio:.0f}s")
    motore.chiudi()


if __name__ == "__main__":
    main()

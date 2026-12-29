"""Il motore dell'app dall'inizio alla fine, senza finestra: figura, foto, tavolo, soluzione.

    python -m prove.prova_motore <tavolo> <cartella dati>
"""
import sys
import time
from pathlib import Path

import numpy as np

from incastro.motore import Motore
from incastro.progetto import Archivio

from .dati import CARTELLA
from .figure import figura


def main():
    nome, casa = sys.argv[1], Path(sys.argv[2])
    archivio = Archivio(casa)
    detti = []

    def evento(tipo, dati):
        lav = dati.get("lavoro") if tipo == "lavoro" else None
        if lav and (not detti or detti[-1] != lav["testo"]):
            detti.append(lav["testo"])
            print(f"    {time.time() - inizio:5.1f}s {lav['testo']}", flush=True)

    inizio = time.time()
    motore = Motore(archivio, evento)
    p = archivio.nuovo(nome)
    import json
    import cv2
    tavolo = CARTELLA / "tavoli" / nome
    insieme = json.loads((tavolo / "verita.json").read_text())["set"]
    im, angoli, _ = figura(insieme)
    p.metti_figura(cv2.imencode(".png", im)[1].tobytes())
    rng = np.random.default_rng(2)
    with p as d:
        d["figura"]["angoli"] = (angoli + rng.uniform(-1, 1, (4, 2)) * 0.012 * np.hypot(*(angoli[2] - angoli[0]))).tolist()
        d["figura"]["dichiarati"] = 1000
    for f in sorted(tavolo.glob("foto_*.jpg")):
        p.aggiungi_foto(f.read_bytes(), f.name)
        motore.chiedi(p, "foto")
    print(f"foto caricate {time.time() - inizio:.1f}s", p.id, flush=True)
    while (p.dati["raccolta"] or {}).get("stato") not in ("pronta", "errore"):
        time.sleep(0.2)
    print({k: v for k, v in p.dati["raccolta"].items() if k != "foto"})
    print([(f["pezzi"], f["tagliati"], f["lato"], f["nitidezza"], f["avviso"]) for f in p.dati["foto"]][:5])
    motore.chiedi(p, "soluzione")
    time.sleep(0.5)
    while motore.occupato(p) or (p.dati["soluzione"] or {}).get("stato") == "in corso":
        time.sleep(0.2)
    print(p.dati["soluzione"])
    print(f"tutto in {time.time() - inizio:.0f}s; disco {sum(f.stat().st_size for f in p.cartella.rglob('*') if f.is_file()) / 1e6:.0f} MB")
    motore.chiudi()


if __name__ == "__main__":
    main()

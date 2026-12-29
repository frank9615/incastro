"""L'immagine unica del tavolo: tempo, dimensioni e un controllo sulle giunte.

    python -m prove.prova_tavolo <tavolo>
"""
import pickle
import sys
import time
from pathlib import Path

from incastro import lavoro, tavolo
from incastro.raccolta import raccogli

from .dati import CARTELLA
from .leggi_foto import cartella


def main():
    nome, uscita = sys.argv[1], Path(sys.argv[2])
    f = CARTELLA / "cache" / f"indizi_{nome}.pkl"
    if "--rifai" in sys.argv:
        r = raccogli(cartella(CARTELLA / "tavoli" / nome))
    else:
        with open(f, "rb") as x:
            r = pickle.load(x)[0]
    print("guadagni", r.mosaico.guadagni.round(2).tolist()[:6])
    t0 = time.time()
    t = tavolo.disegna(r, uscita / "tavolo")
    print(f"{t.larghezza}x{t.altezza} = {t.larghezza * t.altezza / 1e6:.0f} Mpx, {t.livelli} livelli, {time.time() - t0:.1f}s")
    t0 = time.time()
    tavolo.intera(uscita / "tavolo", uscita / "tavolo.jpg")
    print(f"immagine unica {(uscita / 'tavolo.jpg').stat().st_size / 1e6:.0f} MB in {time.time() - t0:.1f}s")
    lavoro.chiudi()


if __name__ == "__main__":
    main()

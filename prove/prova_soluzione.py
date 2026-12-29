"""Tutto il percorso su un tavolo simulato: foto -> pezzi -> figura -> puzzle risolto, contro la verità.

    python -m prove.prova_soluzione <tavolo> [--rifai] [--angoli 0.01] [--scegli]
"""
import argparse
import pickle
import time

import numpy as np

from incastro import lavoro
from incastro import riferimento as rf
from incastro import solutore as so
from incastro import soluzione as sl
from incastro.raccolta import raccogli

from . import verita
from .dati import CARTELLA
from .figure import figura
from .leggi_foto import cartella


def main():
    a = argparse.ArgumentParser()
    a.add_argument("nome")
    a.add_argument("--rifai", action="store_true")
    a.add_argument("--angoli", type=float, default=0.0)
    a.add_argument("--scegli", action="store_true")
    a.add_argument("--seme", type=int, default=1)
    o = a.parse_args()
    f = CARTELLA / "cache" / f"indizi_{o.nome}.pkl"
    inizio = t = time.time()

    def tappa(testo):
        nonlocal t
        print(f"  {time.time() - t:5.1f}s  {testo}", flush=True)
        t = time.time()

    if o.rifai or not f.exists():
        r = raccogli(cartella(CARTELLA / "tavoli" / o.nome))
        tappa(f"pezzi dalle foto: {len(r.pezzi)}")
        ind = sl.prepara(r)
        tappa("indizi")
        with open(f, "wb") as x:
            pickle.dump((r, ind), x)
    with open(f, "rb") as x:
        r, ind = pickle.load(x)
    t = time.time()
    V, P = verita.apri(o.nome)
    immagine, angoli, giri = figura(V["set"])
    G, righe, col = verita.giuste(r, ind.forme, V, P, giri)
    if o.angoli:
        rng = np.random.default_rng(o.seme)
        angoli = angoli + rng.uniform(-1, 1, (4, 2)) * o.angoli * np.hypot(*(angoli[2] - angoli[0]))
    if o.scegli or o.angoli:
        cand = sl.griglie(ind, angoli, 1000) if o.scegli else [(col, righe, 0.0)]
        tr = rf.scegli_griglia(immagine, angoli, cand, ind.T, ind.M, ind.forme)
        tappa(f"griglia {tr.colonne}x{tr.righe} (vera {col}x{righe}) fra {[c[:2] for c in cand]}, voto {tr.voto:.0f}")
        angoli = tr.angoli
        if (tr.righe, tr.colonne) != (righe, col):
            print("GRIGLIA SBAGLIATA")
            return
    m, U = sl.risolvi(ind, immagine, angoli, righe, col)
    sol = so.Solutore(righe, col, ind.tipi, ind.S, U)
    tappa(f"risolto, costo {m.costo:.0f}")
    noto = np.array([p >= 0 and G[p, 0] >= 0 for p in m.pezzo])
    giusto = np.array([p >= 0 and tuple(G[p]) == (c, g) for c, (p, g) in enumerate(zip(m.pezzo, m.giro, strict=True))])
    print(f"{o.nome}: GIUSTI {giusto.sum()} su {noto.sum()} pezzi di cui si sa il posto; caselle vuote "
          f"{(m.pezzo < 0).sum()}, pezzi avanzati {len(m.avanzati)}")
    for k, nome in ((3, "sicuri"), (2, "probabili"), (1, "dubbi")):
        q = (m.sicurezza == k) & noto
        print(f"  {nome}: {q.sum()}, sbagliati {(q & ~giusto).sum()}")
    if (noto & ~giusto).any():
        # la soluzione vera, completata dove non la si sa: se costa meno sbaglia la ricerca, se no il giudizio
        pezzo, giro = np.full(righe * col, -1), np.zeros(righe * col, int)
        for p, (c, g) in enumerate(G):
            if c >= 0:
                pezzo[c], giro[c] = p, g
        vuote = np.nonzero(pezzo < 0)[0]
        vera = sol.ripassa(so.Soluzione(pezzo, giro), solo=vuote)
        pezzo, giro = vera.pezzo, vera.giro
        print(f"  costo trovata {sol.totale(m.pezzo, m.giro):.1f}, vera {sol.totale(pezzo, giro):.1f}")
        for c in np.nonzero(noto & ~giusto)[0]:
            v = pezzo[c]
            print(f"    r{c // col + 1} c{c % col + 1}: messo {m.pezzo[c] + 1} figura {sol.U[c, m.pezzo[c], m.giro[c]]:.1f}, "
                  f"giusto {v + 1} figura {sol.U[c, v, giro[c]] if v >= 0 else -1:.1f}, margine {m.margine[c]:.1f}, "
                  f"incastro {m.incastro[c]:.1f}, sicurezza {m.sicurezza[c]}")
    print(f"  totale {time.time() - inizio:.0f}s")
    with open(CARTELLA / "cache" / f"montato_{o.nome}.pkl", "wb") as x:
        pickle.dump((m, G, noto, giusto, sol), x)
    lavoro.chiudi()


if __name__ == "__main__":
    main()

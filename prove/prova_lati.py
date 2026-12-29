"""Quanto i lati veri si riconoscono fra tutti gli altri, dopo il percorso dalle foto.

    python -m prove.prova_lati prova
"""
import json
import sys
import time

import numpy as np

from incastro import forma
from incastro.progetto import leggi_dati

from .dati import CARTELLA, carica

if __name__ == "__main__":
    nome = sys.argv[1]
    r, F, m, vero = leggi_dati(CARTELLA / "cache" / f"raccolta_{nome}.pkl")
    V = json.loads((CARTELLA / "tavoli" / nome / "verita.json").read_text())
    P = carica(V["set"])
    t = time.time()
    F, K, m = forma.combacia_tutti([p.contorno for p in r.pezzi])
    print(f"{time.time() - t:.1f}s, gioco {K.gioco:.4f}, sporgenze {len(K.sporgenze)}, incavi {len(K.incavi)}")
    # quale lato trovato corrisponde a quale lato vero
    lato = {}
    for i, (f, v) in enumerate(zip(F, vero, strict=True)):
        if f is None or v < 0:
            continue
        giri = [k for k in range(4) if (np.roll(f.tipi, -k) == P.forme[v].tipi).all()]
        if not giri:
            continue
        # fra i giri possibili quello con le lunghezze e i profili più simili
        e = [sum(np.abs(f.profili[(j + k) % 4] / m - P.forme[v].profili[j] / P.forme[v].lato * f.lato / m).mean() for j in range(4)) for k in giri]
        k = giri[int(np.argmin(e))]
        for j in range(4):
            lato[int(v), j] = (i, (j + k) % 4)
    sp = {tuple(x): k for k, x in enumerate(K.sporgenze.tolist())}
    inc = {tuple(x): k for k, x in enumerate(K.incavi.tolist())}
    W = P.colonne
    giusto, posto, meglio = [], [], []
    for c in range(P.righe * W):
        for d, v in ((1, c + 1 if c % W < W - 1 else -1), (2, c + W if c + W < P.righe * W else -1)):
            if v < 0:
                continue
            a = lato.get((int(P.pezzo[c]), int((d + P.giro[c]) % 4)))
            b = lato.get((int(P.pezzo[v]), int((d + 2 + P.giro[v]) % 4)))
            if a is None or b is None:
                continue
            if a in sp and b in inc:
                x, y = sp[a], inc[b]
            elif b in sp and a in inc:
                x, y = sp[b], inc[a]
            else:
                continue
            e = K.scarto[x, y]
            giusto.append(e)
            posto.append((K.scarto[x] < e).sum())
            meglio.append(np.partition(np.delete(K.scarto[x], y), 0)[0])
    giusto, posto = np.array(giusto), np.array(posto)
    print(f"{len(giusto)} coppie vere: scarto mediano {np.median(giusto):.4f}, 90% {np.quantile(giusto, .9):.4f}; "
          f"miglior sbagliato {np.median(meglio):.4f}; primo posto {np.mean(posto == 0):.1%}, nei primi 5 {np.mean(posto < 5):.1%}, "
          f"nei primi 20 {np.mean(posto < 20):.1%}, nei primi 60 {np.mean(posto < 60):.1%}")

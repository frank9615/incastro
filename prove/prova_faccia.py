"""Precisione del bordo della faccia stampata, tolto lo spessore, contro quello vero (in millesimi di casella).

Per ogni pezzo: errore con segno lungo la normale; la parte costante non conta (è un gioco uniforme).

    python -m prove.prova_faccia prova 1 8 14
"""
import json
import sys
import time

import cv2
import numpy as np
from scipy.spatial import cKDTree

from incastro import pezzi

from .dati import CARTELLA, carica
from .prova_pezzi import sagome_vere


def con_segno(c, vero):
    """Distanza con segno (positiva = fuori) dei punti di c dal contorno vero."""
    A = cKDTree(vero)
    i = A.query(c)[1]
    t = np.roll(vero, -3, 0) - np.roll(vero, 3, 0)
    n = np.stack([t[:, 1], -t[:, 0]], 1) / np.maximum(np.hypot(*t.T), 1e-9)[:, None]
    return ((c - vero[i]) * n[i]).sum(1)


if __name__ == "__main__":
    cart = CARTELLA / "tavoli" / sys.argv[1]
    V = json.loads((cart / "verita.json").read_text())
    P = carica(V["set"])
    for k in map(int, sys.argv[2:]):
        im = cv2.imread(str(cart / f"foto_{k:02d}.jpg"))
        T, tav = pezzi.trova(im)
        veri, sotto = sagome_vere(P, V, k - 1), sagome_vere(P, V, k - 1, "H0")
        cv = np.array([c.mean(0) for c in veri])
        casella = float(np.median(np.concatenate([f.lunghezze for f in P.forme]))) / P.px_mm
        cx, cy, cz = V["camere"][k - 1]["centro"]
        px = V["f_px"] / (cz - 2)
        q = 1000 / px / casella
        righe, lati = {}, []

        def sporge(x, cv=cv, veri=veri, sotto=sotto):
            p = int(np.argmin(np.hypot(*(cv - x.centro).T)))
            return p, sotto[p].mean(0) - veri[p].mean(0)

        interi = [x for x in T if not x.bordo_foto]
        larghi = sorted(interi, key=lambda x: -np.hypot(*sporge(x)[1]))[:25]
        pezzi.impara_cartone(im, tav, [(x.contorno, sporge(x)[1]) for x in larghi])
        t = time.time()
        for x in interi:
            p, b = sporge(x)
            c, w = pezzi.faccia(im, x.contorno, b, tav)
            e = con_segno(c, veri[p]) * q
            tan = np.hypot(V["xy"][p][0] - cx, V["xy"][p][1] - cy) / cz
            righe.setdefault(int(min(tan // 0.15, 4)), []).append((e.mean(), e.std(), np.abs(e - np.median(e)).mean()))
            lati.append(np.stack([w, e], 1))
        t = time.time() - t
        lati = np.concatenate(lati)
        col = np.exp(tav.cartone[0] + np.array([(2 * tav.cartone[2] - tav.cartone[1]) / 3, (-tav.cartone[1] - tav.cartone[2]) / 3, (2 * tav.cartone[1] - tav.cartone[2]) / 3])) - 10
        print(f"foto {k}: cartone BGR {col.round().astype(int)} {t / len(interi) * 1000:.0f} ms a pezzo\n      " + "  ".join(f"tan {f * .15:.2f}: costante {np.median([r[0] for r in righe[f]]):+.1f} resto {np.median([r[1] for r in righe[f]]):.1f} ({np.median([r[2] for r in righe[f]]):.1f})" for f in sorted(righe)))
        print("      per larghezza del cartone (px): " + "  ".join(
            f"{a}-{b}: {np.median(s):+.1f} ±{np.median(np.abs(s - np.median(s))) * 1.48:.1f}" for a, b in ((0, .5), (.5, 2), (2, 4), (4, 7), (7, 12), (12, 20))
            for s in [lati[(lati[:, 0] >= a) & (lati[:, 0] < b), 1]] if len(s) > 50))

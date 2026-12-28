"""Tutto il percorso foto -> pezzi: quanti trovati, precisione del bordo, precisione dei lati che combaciano.

    python -m prove.prova_raccolta prova [--salva]
"""
import json
import pickle
import sys
import time

import numpy as np

from incastro import forma, raccolta

from .dati import CARTELLA, carica
from .leggi_foto import cartella
from .prova_faccia import con_segno


def abbina(r, V, P):
    """Pezzo vero di ogni pezzo trovato, con la similitudine fra piano vero e piano trovato."""
    from scipy.spatial import cKDTree
    xy = np.array(V["xy"])
    vis = [v for v in r.mosaico.viste]
    a, b = [], []
    for k, v in enumerate(vis):  # punti veri -> foto -> piano trovato
        Hs = np.array(V["camere"][k]["Hs"])
        g = np.array([[800, 600], [3200, 600], [3200, 2400], [800, 2400.0]])
        w = np.linalg.inv(Hs) @ np.vstack([g.T, np.ones(4)])
        a.append((w[:2] / w[2]).T)
        b.append(v.verso_piano(g))
    a, b = np.concatenate(a) @ [1, 1j], np.concatenate(b) @ [1, 1j]
    s = (np.conj(a - a.mean()) @ (b - b.mean())) / (np.conj(a - a.mean()) @ (a - a.mean()))
    t = b.mean() - s * a.mean()
    veri = []
    for p in range(len(xy)):
        c = P.contorni[p]
        q = (c - c.mean(0)) / P.px_mm
        z = (q @ [1, 1j]) * np.exp(1j * V["ang"][p]) + xy[p] @ [1, 1j]
        z = s * z + t
        veri.append(np.stack([z.real, z.imag], 1))
    d, i = cKDTree(np.array([c.mean(0) for c in veri])).query(np.array([p.centro for p in r.pezzi]))
    vero = np.where(d < 0.3 * r.casella, i, -1)
    return vero, veri


if __name__ == "__main__":
    nome = sys.argv[1]
    cart = CARTELLA / "tavoli" / nome
    V = json.loads((cart / "verita.json").read_text())
    P = carica(V["set"])
    t0 = time.time()
    tappe = {}
    r = raccolta.raccogli(cartella(cart), lambda s, q: tappe.setdefault(s, time.time() - t0), 5)
    t1 = time.time() - t0
    vero, veri = abbina(r, V, P)
    n = len(veri)
    print(f"{nome}: {t1:.0f}s  tappe {({k: round(v) for k, v in tappe.items()})}")
    print(f"pezzi veri {n}, trovati {len(r.pezzi)}, giusti {len(set(vero[vero >= 0]))}, doppi {(vero >= 0).sum() - len(set(vero[vero >= 0]))}, "
          f"inventati {(vero < 0).sum()}, viste a pezzo {np.mean([len(p.viste) for p in r.pezzi]):.2f}, avvisi {len(r.avvisi)}")
    F = forma.analizza_tutti([p.contorno for p in r.pezzi])
    mis = forma.misure_tipiche(F)
    m = float(np.sqrt(mis[0] * mis[1]))
    err = {1: [], 2: [], 3: []}
    for p, v in zip(r.pezzi, vero, strict=True):
        if v >= 0:
            e = con_segno(p.contorno, veri[v]) / m * 1000
            err[len(p.viste)].append(((e - np.median(e)).std(), np.abs(e - np.median(e)).mean()))
    print("bordo (millesimi di casella): " + "  ".join(f"{k} viste: {np.median([x[0] for x in e]):.1f} ({np.median([x[1] for x in e]):.1f}), {len(e)} pezzi" for k, e in err.items() if e))
    tv = np.array([P.forme[v].tipi if v >= 0 else (9, 9, 9, 9) for v in vero])
    # tipi giusti: stessa sequenza ciclica
    ok = [f is not None and any((np.roll(f.tipi, k) == t).all() for k in range(4)) for f, t in zip(F, tv, strict=True)]
    print(f"forma letta giusta: {sum(ok)}/{len(ok)}")
    if "--salva" in sys.argv:
        for f in r.foto:
            f.leggi = None
        pickle.dump((r, F, m, vero), open(CARTELLA / "cache" / f"raccolta_{nome}.pkl", "wb"))

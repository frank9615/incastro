"""Tavola dei pezzi con problemi: mancanti, inventati, forma letta male.

    python -m prove.guarda_raccolta prova uscita.jpg
"""
import json
import sys

import cv2
import numpy as np

from incastro.progetto import leggi_dati

from .dati import CARTELLA, carica
from .leggi_foto import cartella
from .prova_raccolta import abbina

nome, uscita = sys.argv[1], sys.argv[2]
cart = CARTELLA / "tavoli" / nome
r, F, m, vero = leggi_dati(CARTELLA / "cache" / f"raccolta_{nome}.pkl")
r.foto = cartella(cart)
V = json.loads((cart / "verita.json").read_text())
P = carica(V["set"])
_, veri = abbina(r, V, P)
celle = []


def cella(centro, testo, cont=None, vero_c=None, ang=None):
    s = 170 / r.casella
    o = centro - np.array([0.95, 0.95]) * r.casella
    k = min(range(len(r.foto)), key=lambda k: r.mosaico.viste[k].sbieco(centro))
    g = np.stack(np.meshgrid(np.arange(323), np.arange(323)), -1) / s + o
    q = r.mosaico.viste[k].verso_foto(g).astype(np.float32)
    im = cv2.remap(r.foto[k].leggi(), q[..., 0], q[..., 1], cv2.INTER_LINEAR)
    for c, col in ((vero_c, (255, 0, 255)), (cont, (0, 255, 0))):
        if c is not None:
            cv2.polylines(im, [np.round((c - o) * s * 8).astype(np.int32)], True, col, 1, cv2.LINE_AA, 3)
    if ang is not None:
        for a in ang:
            cv2.circle(im, tuple(int(x) for x in (a - o) * s), 4, (0, 0, 255), -1)
    cv2.putText(im, testo, (4, 16), 0, 0.5, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(im, testo, (4, 16), 0, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    celle.append(im)


for v in sorted(set(range(len(veri))) - set(vero[vero >= 0].tolist())):
    cella(veri[v].mean(0), f"manca {v}", None, veri[v])
for i in np.nonzero(vero < 0)[0]:
    cella(r.pezzi[i].centro, f"inventato {i + 1}", r.pezzi[i].contorno)
for i, (f, v) in enumerate(zip(F, vero, strict=True)):
    if v >= 0 and (f is None or not any((np.roll(f.tipi, k) == P.forme[v].tipi).all() for k in range(4))):
        cella(r.pezzi[i].centro, f"{i + 1}: {f.tipi if f else None} vero {P.forme[v].tipi}", r.pezzi[i].contorno, veri[v], None if f is None else f.angoli)
while len(celle) % 6:
    celle.append(np.zeros_like(celle[0]))
cv2.imwrite(uscita, np.vstack([np.hstack(celle[i:i + 6]) for i in range(0, len(celle), 6)]))
print(len(celle))

"""Misura il ritaglio dei pezzi su un tavolo simulato: quanti trovati e quanto è preciso il bordo.

    python -m prove.prova_pezzi prova 1 8 20
"""
import json
import sys
import time

import cv2
import numpy as np
from scipy.spatial import cKDTree

from incastro import pezzi

from .dati import CARTELLA, carica


def distorci(p, k1, W=4032, H=3024):
    """Dalla foto ideale a quella con la distorsione dell'obiettivo (inversa, a passi)."""
    u = (p - (W / 2, H / 2)) / (W / 2)
    v = u.copy()
    for _ in range(6):
        v = u / (1 + k1 * (v ** 2).sum(-1, keepdims=True))
    return v * (W / 2) + (W / 2, H / 2)


def bordo_sagoma(sopra, sotto):
    """Bordo dell'unione fra faccia di sopra e di sotto (il cartone che si vede di sbieco)."""
    q = 8
    tutti = [sotto + (sopra - sotto) * t for t in np.linspace(0, 1, 9)]
    o = np.floor(np.min([x.min(0) for x in tutti], 0)) - 3
    d = np.ceil(np.max([x.max(0) for x in tutti], 0)) + 3 - o
    m = np.zeros((int(d[1] * q), int(d[0] * q)), np.uint8)
    for x in tutti:
        cv2.fillPoly(m, [np.round((x - o + 0.5) * q * 16 - 8).astype(np.int32)], 1, cv2.LINE_8, 4)
    c = max(cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)[:, 0]
    return (c + 0.5) / q - 0.5 + o


def sagome_vere(P, V, k, quale="Hs"):
    """Contorno vero della faccia di sopra (Hs) o di sotto (H0) di ogni pezzo, nella foto k."""
    Hs, xy, ang = np.array(V["camere"][k][quale]), np.array(V["xy"]), np.array(V["ang"])
    out = []
    for p in range(len(xy)):
        c = P.contorni[p]
        q = (c - c.mean(0)) / P.px_mm
        co, si = np.cos(ang[p]), np.sin(ang[p])
        m = np.stack([q[:, 0] * co - q[:, 1] * si + xy[p][0], q[:, 0] * si + q[:, 1] * co + xy[p][1], np.ones(len(q))])
        f = Hs @ m
        out.append(distorci((f[:2] / f[2]).T, V["camere"][k]["k1"]))
    return out


if __name__ == "__main__":
    cart = CARTELLA / "tavoli" / sys.argv[1]
    V = json.loads((cart / "verita.json").read_text())
    P = carica(V["set"])
    for k in map(int, sys.argv[2:]):
        im = cv2.imread(str(cart / f"foto_{k:02d}.jpg"))
        t = time.time()
        T, tav = pezzi.trova(im)
        t = time.time() - t
        veri, sotto = sagome_vere(P, V, k - 1), sagome_vere(P, V, k - 1, "H0")
        centri = np.array([c.mean(0) for c in veri])
        dentro = [p for p, c in enumerate(veri) if c.min() > 6 and c[:, 0].max() < 4026 and c[:, 1].max() < 3018]
        interi = [x for x in T if not x.bordo_foto]
        A = cKDTree(np.array([x.centro for x in interi]))
        d, i = A.query(centri[dentro])
        lato = np.sqrt(np.median([x.area for x in interi]))
        presi = d < 0.25 * lato
        err = []
        for p, j, ok in zip(dentro, i, presi, strict=True):
            if ok:
                e, _ = cKDTree(bordo_sagoma(veri[p], sotto[p])).query(interi[j].contorno)
                err.append((np.quantile(e, 0.5), np.quantile(e, 0.95), p))
        err = np.array(err)
        print(f"foto {k}: {t:.1f}s  veri interi {len(dentro)}  presi {presi.sum()}  in più {len(interi) - presi.sum()}  "
              f"attaccati {sum(x.attaccato for x in interi)}  bordo: mediana {np.median(err[:, 0]):.2f}px  95% {np.median(err[:, 1]):.2f}px  "
              f"brutti {(err[:, 1] > 3).sum()}  tavolo {tav.quota:.0%} contrasto {np.median([x.contrasto for x in interi]):.2f}")
        v = im.copy()
        for x in T:
            col = (0, 140, 255) if x.bordo_foto else ((0, 0, 255) if x.attaccato else (0, 255, 0))
            cv2.polylines(v, [np.round(x.contorno * 8).astype(np.int32)], True, col, 3, cv2.LINE_AA, 3)
        for p in np.array(dentro)[~presi]:
            cv2.circle(v, tuple(int(q) for q in centri[p]), 90, (255, 0, 255), 12)
        for e in err[err[:, 1] > 3]:
            cv2.circle(v, tuple(int(q) for q in centri[int(e[2])]), 130, (0, 255, 255), 10)
        cv2.imwrite(str(cart / f"vista_{k:02d}.jpg"), cv2.resize(v, None, fx=0.45, fy=0.45, interpolation=cv2.INTER_AREA))

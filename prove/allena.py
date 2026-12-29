"""Insegna alla rete a vedere i pezzi: disegna centinaia di tavoli diversi e impara da lì.

I pezzi hanno forme vere ma stampa, dorso, spessore, luce, ombre e tavolo cambiano a ogni foto, anche oltre il
credibile: così la rete impara che cos'è un pezzo e non com'era fatto un certo tavolo. Un terzo dei pezzi e alcune
superfici non si usano mai qui: servono alle prove.

    python -m prove.allena dati 0 100           disegna i tavoli da 0 a 99, su più processi
    <python con torch> prove/allena.py rete     impara e scrive incastro/occhio.onnx
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

CASA = Path(__file__).resolve().parents[1]
DATI = CASA.parent / "incastro-prove" / "allenamento"
SUPERFICI = CASA.parent / "incastro-prove" / "superfici"    # foto di superfici vere, da polyhaven.com (CC0)
LATI = 4            # faccia stampata, dorso, nocciolo (il pezzo senza l'orlo: tiene separati quelli che si toccano), fianco


# --- i tavoli ----------------------------------------------------------------------------------

def _tinta(rng, chiaro=None) -> np.ndarray:
    """Un colore qualsiasi, più spesso spento che acceso."""
    v = rng.uniform(22, 238) if chiaro is None else chiaro
    c = np.array([1, 1, 1.0]) + rng.normal(0, 1, 3) * rng.choice([0.03, 0.12, 0.35], p=[0.4, 0.4, 0.2])
    return np.clip(v * np.clip(c, 0.08, 2.2), 3, 250)


def _superficie(w, h, q, rng, nomi) -> np.ndarray:
    n = nomi[rng.integers(len(nomi))]
    im = cv2.imdecode(np.fromfile(SUPERFICI / f"{n}.jpg", np.uint8), 1)
    mm = json.loads((SUPERFICI / "misure.json").read_text())[n]["mm"]
    s = q * mm / im.shape[1] * rng.uniform(0.65, 1.5)
    im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    d = (int(w * q), int(h * q))
    a = np.radians(rng.choice([0, 90, 180, 270]) + rng.normal(0, 8))
    M = np.array([[np.cos(a), -np.sin(a), rng.uniform(0, im.shape[1])], [np.sin(a), np.cos(a), rng.uniform(0, im.shape[0])]])
    im = cv2.warpAffine(im, M, d, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_WRAP).astype(np.float32)
    if rng.random() < 0.6:
        g = im.mean(-1, keepdims=True)
        im = g + (im - g) * rng.uniform(0, 1.6)
        im = 255 * (np.clip(im, 1, 255) / 255) ** np.exp(rng.normal(0, 0.45)) * np.exp(rng.normal(0, 0.12, 3)).astype(np.float32)
        m = im.mean((0, 1))
        im = m + (im - m) * rng.uniform(0.5, 1.4)
    return np.clip(im, 1, 255)


def _fantasia(w, h, q, rng) -> np.ndarray:
    """Righe, quadri, pois, macchie coi colori più vari."""
    n = (int(h * q), int(w * q))
    yy, xx = np.mgrid[0:n[0], 0:n[1]].astype(np.float32) / q
    t, p = rng.uniform(0, np.pi), rng.uniform(4, 60)
    x, y = xx * np.cos(t) + yy * np.sin(t), -xx * np.sin(t) + yy * np.cos(t)
    tipo = rng.integers(4)
    duro = rng.uniform(1.5, 12)
    if tipo == 0:
        m = 0.5 + np.clip(np.sin(x * np.pi / p) * duro, -0.5, 0.5)
    elif tipo == 1:
        m = (np.clip(np.sin(x * np.pi / p) * duro, 0, 1) + np.clip(np.sin(y * np.pi / p) * duro, 0, 1)) / 2
    elif tipo == 2:
        r = np.hypot(np.mod(x, p) - p / 2, np.mod(y, p) - p / 2)
        m = np.clip((p * rng.uniform(0.1, 0.4) - r) * 2, 0, 1)
    else:
        from . import sfondi
        m = np.clip(0.5 + duro * 0.2 * sfondi.macchie(n, p * 0.6, p * 0.6, rng), 0, 1)
    a = _tinta(rng)
    b = _tinta(rng) if rng.random() < 0.35 else np.clip(a * rng.uniform(0.6, 1.4) * np.exp(rng.normal(0, 0.08, 3)), 3, 250)
    return (a + (b - a) * m[..., None]).astype(np.float32) * (1 + 0.02 * rng.standard_normal(n).astype(np.float32))[..., None]


def _quadro(lato: float, rng, tavolo: np.ndarray) -> np.ndarray:
    """Un'illustrazione inventata: zone dai colori netti, scure e chiare, con contorni e sfumature. `lato`: pezzo in pixel."""
    from scipy.spatial import cKDTree

    from . import sfondi
    n = (420, 560)
    k = lato / 60                                   # un pezzo qui è largo 60 punti
    grandi = rng.uniform(14, 90)                    # misura delle zone
    semi = rng.uniform((-40, -40), (n[1] + 40, n[0] + 40), (int((n[0] + 80) * (n[1] + 80) / grandi ** 2) + 4, 2))
    yy, xx = np.mgrid[0:n[0], 0:n[1]].astype(np.float32)
    storto = grandi * rng.uniform(0, 0.5)
    p = np.stack([xx + storto * sfondi.macchie(n, 9, 9, rng), yy + storto * sfondi.macchie(n, 9, 9, rng)], -1)
    d, i = cKDTree(semi).query(p.reshape(-1, 2), k=2)
    colori = [_tinta(rng, rng.uniform(8, 60)), _tinta(rng, rng.uniform(195, 250))] + [_tinta(rng) for _ in range(rng.integers(2, 9))]
    if rng.random() < 0.5:
        colori.append(np.clip(tavolo * rng.uniform(0.5, 1.1), 2, 250))
    im = np.array(colori)[rng.integers(0, len(colori), len(semi))][i[:, 0]].reshape(*n, 3)
    if rng.random() < 0.4:                          # contorni disegnati
        riga = np.clip(rng.uniform(0.5, 2.5) - (d[:, 1] - d[:, 0]) / 2, 0, 1).reshape(n)[..., None]
        im = im * (1 - riga) + _tinta(rng, rng.uniform(5, 70)) * riga
    im = im * (1 + rng.uniform(0, 0.25) * sfondi.macchie(n, 14, 14, rng)[..., None] + rng.uniform(0, 0.16) * sfondi.macchie(n, 1.2, 1.2, rng)[..., None])
    return cv2.resize(np.clip(im, 1, 255).astype(np.float32), None, fx=k, fy=k, interpolation=cv2.INTER_LINEAR)


def _fondo(w, h, q, rng, nomi) -> np.ndarray:
    from . import sfondi
    sfondi.Q = q
    k = rng.random()
    if k < 0.42:
        return _superficie(w, h, q, rng, nomi)
    if k < 0.54:
        c = _tinta(rng)
        return sfondi.legno(w, h, rng, c, np.clip(c * rng.uniform(0.3, 0.85) * np.exp(rng.normal(0, 0.06, 3)), 2, 255),
                            rng.uniform(0.3, 1.7), (rng.uniform(40, 150), rng.uniform(160, 700)), rng.uniform(0, 2))[0]
    if k < 0.66:
        return sfondi.panno(w, h, rng, _tinta(rng), rng.uniform(0.2, 2.2), rng.uniform(0, 0.10), rng.choice([0, 0, 0.05, 0.14]))[0]
    if k < 0.76:
        return sfondi.carta(w, h, rng, _tinta(rng, rng.uniform(170, 245)))[0]
    if k < 0.84:
        return sfondi.nero(w, h, rng, _tinta(rng, rng.uniform(12, 60)), rng.uniform(0.2, 2.5))[0]
    if k < 0.90:
        return sfondi.pietra(w, h, rng, _tinta(rng), rng.choice([0, rng.uniform(0.3, 1)]))[0]
    if k < 0.95:
        return sfondi.tovaglia(w, h, rng, rng.choice(["quadretti", "fiori"]), _tinta(rng, rng.uniform(150, 240)), rng.uniform(0.4, 3))[0]
    return _fantasia(w, h, q, rng)


# --- i pezzi -----------------------------------------------------------------------------------

class Mazzo:
    """Pezzi con la forma vera e la stampa cambiata, già ridotti alla misura a cui si vedono nella foto."""

    def __init__(self, P, quali, px, rng, stampa, A, ang):
        self.px_mm, self.contorni, self._r = px, [], []
        f = px / P.px_mm
        A = A * f
        # l'orlo tagliato dalla fustella è tondo: verso la luce brilla, dall'altra parte è scuro
        smusso, forza, verso = rng.uniform(0.25, 1.1) * P.px_mm, rng.uniform(0, 0.6) * (rng.random() < 0.7), rng.uniform(0, 2 * np.pi)
        for p, giro in zip(quali, ang, strict=True):
            col, alfa, o = P.ritaglio(p)
            col = stampa(col.astype(np.float32), alfa)
            if forza > 0.05:
                dentro = cv2.distanceTransform((alfa > 0.5).astype(np.uint8), cv2.DIST_L2, 3)
                m = cv2.GaussianBlur(alfa, (0, 0), 2.0)
                gx, gy = cv2.Sobel(m, cv2.CV_32F, 1, 0), cv2.Sobel(m, cv2.CV_32F, 0, 1)
                luce = (gx * np.cos(verso - giro) + gy * np.sin(verso - giro)) / np.maximum(np.hypot(gx, gy), 1e-4)
                col = np.clip(col * (1 + forza * luce * np.clip(1 - dentro / smusso, 0, 1))[..., None], 1, 255).astype(np.float32)
            h, w = alfa.shape
            q = np.array([[0, 0], [w, 0], [w, h], [0, h]]) @ A.T
            t = 1.5 - q.min(0)
            d = np.ceil(np.ptp(q, 0) + 3).astype(int)
            s = 0.45 * np.sqrt(max(1 / f ** 2 - 1, 0))
            tutto = np.dstack([col * alfa[..., None], alfa * 255])
            tutto = cv2.warpAffine(cv2.GaussianBlur(tutto, (0, 0), s) if s > 0.3 else tutto, np.c_[A, t], tuple(int(x) for x in d))
            a = tutto[..., 3:] / 255
            self._r.append((tutto[..., :3] / np.maximum(a, 0.02), a[..., 0], np.zeros(2)))
            self.contorni.append((P.contorni[p] - o) @ A.T + t)

    def ritaglio(self, p):
        return self._r[p]


def _stampa(rng, fondo, nomi, lato):
    """Come cambia la stampa di tutti i pezzi di una foto. L'orlo consumato dal taglio resta sempre un po'."""
    k = rng.random()
    # colori mescolati a caso, ma sempre vicini a quelli di una stampa
    M = np.eye(3) + rng.normal(0, 0.16, (3, 3))
    g, luce = np.exp(rng.normal(0, 0.30)), np.exp(rng.normal(0, 0.18))

    def colori(c):
        c = cv2.pow(np.clip(cv2.transform(np.ascontiguousarray(c, np.float32), M), 1, 255) / 255, g)
        return np.clip(255 * luce * c, 1, 255).astype(np.float32)

    orlo, forza = _tinta(rng, rng.uniform(120, 245)), rng.uniform(0, 0.75)

    def con_orlo(nuovo, alfa):
        dentro = cv2.distanceTransform((alfa > 0.5).astype(np.uint8), cv2.DIST_L2, 3)
        r = (forza * np.clip(1 - dentro / 5.0, 0, 1))[..., None]
        return np.clip(nuovo * (1 - r) + orlo * r, 1, 255).astype(np.float32)

    if k < 0.30:
        return lambda c, a: colori(c)
    if k < 0.68:            # il disegno viene da un'altra immagine
        altra = _quadro(lato, rng, fondo[::9, ::9].mean((0, 1))) if k < 0.58 else _superficie(260, 200, 4, rng, nomi) if k < 0.65 \
            else _fantasia(260, 200, 4, rng)

        def ritaglia(c, a):
            h, w = a.shape
            y, x = rng.integers(0, max(altra.shape[0] - h, 1)), rng.integers(0, max(altra.shape[1] - w, 1))
            return con_orlo(colori(np.resize(altra[y:y + h, x:x + w], (h, w, 3))), a)
        return ritaglia
    if k < 0.82:            # tinte piatte: cielo, neve, notte, puzzle tutto bianco
        base = [_tinta(rng) for _ in range(rng.integers(1, 7))]
        sfuma = rng.uniform(0, 0.10)

        def piatta(c, a):
            h, w = a.shape
            t = base[rng.integers(len(base))] * np.exp(rng.normal(0, 0.05))
            piano = 1 + sfuma * (np.linspace(-1, 1, w)[None] * rng.normal() + np.linspace(-1, 1, h)[:, None] * rng.normal())
            grana = 1 + 0.015 * rng.standard_normal((h, w))
            return con_orlo(t * (piano * grana)[..., None], a)
        return piatta
    # mimetici: la stampa ha i colori del tavolo, a volte anche il disegno
    disegno = rng.random() < 0.4

    def mimetica(c, a):
        h, w = a.shape
        y, x = rng.integers(0, max(fondo.shape[0] - h, 1)), rng.integers(0, max(fondo.shape[1] - w, 1))
        z = fondo[y:y + h, x:x + w]
        z = np.resize(z, (h, w, 3)) if disegno else np.broadcast_to(z.mean((0, 1)), (h, w, 3))
        return con_orlo(z * np.exp(rng.normal(0, 0.10)) * np.exp(rng.normal(0, 0.05, 3)), a)
    return mimetica


def _vicino(a: np.ndarray, b: np.ndarray, gioco: float) -> np.ndarray:
    """Quanto spostare b verso a perché restino a `gioco` millimetri."""
    a, b = a[::max(1, len(a) // 90)], b[::max(1, len(b) // 90)]
    d = a.mean(0) - b.mean(0)
    d /= max(np.hypot(*d), 1e-6)
    for passo in np.arange(0, 45, 0.25):
        if np.hypot(*(a[:, None] - (b + d * passo)[None]).transpose(2, 0, 1)).min() < max(gioco, 0.3):
            return d * passo
    return d * 0


def tavolo(seme: int) -> tuple[np.ndarray, np.ndarray]:
    """Un tavolo a caso: (foto BGR, verità) con la verità nei quattro strati di LATI."""
    from . import sfondi
    from . import tavolo as tv
    from .dati import carica
    from .prova_pezzi import distorci
    from .scene import _blocco, _in_mm
    rng = np.random.default_rng(seme)
    P = _mazzi(carica)[rng.choice(3, p=[0.4, 0.4, 0.2])]
    nomi = [n for n, v in json.loads((SUPERFICI / "misure.json").read_text()).items() if not v["prova"] and (SUPERFICI / f"{n}.jpg").exists()]
    lato = float(np.clip(np.exp(rng.normal(np.log(44), 0.42)), 15, 92))         # lato di un pezzo nella copia di lavoro
    px = lato / 18.7
    larga_px = int(np.clip(lato * 21, 640, 1088)) // 32 * 32
    dim = (larga_px, larga_px * 3 // 4 // 32 * 32)
    larga, alta = dim[0] / px, dim[1] / px
    q = px * 1.15
    fondo = _fondo(larga + 300, alta + 300, q, rng, nomi)
    if rng.random() < 0.15:                                                     # un foglio, un vassoio, una tovaglietta
        altro = _fondo(larga + 300, alta + 300, q, rng, nomi)[:fondo.shape[0], :fondo.shape[1]]
        c = np.array([rng.uniform(0.2, 0.8) * fondo.shape[1], rng.uniform(0.2, 0.8) * fondo.shape[0]])
        t = rng.uniform(0, np.pi)
        r = np.array([rng.uniform(80, 260), rng.uniform(80, 200)]) * q
        quad = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * r @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]]) + c
        m = np.zeros(fondo.shape[:2], np.float32)
        cv2.fillPoly(m, [np.round(quad * 8).astype(np.int32)], 1.0, cv2.LINE_AA, 3)
        fondo = fondo * (1 - m[..., None]) + altro * m[..., None]
    spessore = rng.uniform(1.1, 2.6)
    tv.SPESSORE = spessore
    # dove stanno i pezzi
    passo = rng.uniform(27, 46)
    nx, ny = int((larga + 30) // passo), int((alta + 30) // passo)
    posti = np.array([(x, y) for y in range(ny) for x in range(nx)], float)
    posti = posti[rng.random(len(posti)) < rng.uniform(0.35, 1.0)]
    xy = (posti + 0.5) * passo + (np.array([larga, alta]) - np.array([nx, ny]) * passo) / 2 + rng.uniform(-0.13, 0.13, posti.shape) * passo
    ang = rng.uniform(0, 2 * np.pi, len(xy))
    buoni = np.nonzero(np.arange(len(P.forme)) % 3 != 0)[0]
    quali = rng.choice(buoni, len(xy))
    blocchi = []
    if rng.random() < 0.22:
        for _ in range(rng.integers(1, 5)):
            bq, bxy, bang = _blocco(P, int(rng.integers(1, 4)), int(rng.integers(2, 5)), rng)
            c = rng.uniform((0.1 * larga, 0.1 * alta), (0.9 * larga, 0.9 * alta))
            via = np.hypot(*(xy - c).T) < np.hypot(*bxy.T).max() + 26
            xy, ang, quali = xy[~via], ang[~via], quali[~via]
            blocchi = [b for b in blocchi if np.hypot(*(b[1].mean(0) - c)) > 110]
            blocchi.append((bq, bxy + c, bang))
    A = np.eye(2)
    if not blocchi and rng.random() < 0.6:
        a, b = np.exp(rng.normal(0, 0.07)), rng.normal(0, 0.03)
        A = np.array([[a, b], [0, 1 / a]])
    if rng.random() < 0.4 and len(xy) > 3:                                       # coppie che si toccano
        for i in rng.permutation(len(xy))[:int(rng.uniform(0.05, 0.4) * len(xy))]:
            d = np.hypot(*(xy - xy[i]).T)
            j = int(np.argsort(d)[1])
            if d[j] < 1.5 * passo:
                xy[j] += _vicino(_in_mm(P, quali[i], xy[i], ang[i]) @ np.eye(2), _in_mm(P, quali[j], xy[j], ang[j]), rng.choice([0.3, 0.6, 1.5]))
    if blocchi:
        xy = np.vstack([xy, *[b[1] for b in blocchi]])
        ang, quali = np.concatenate([ang, *[b[2] for b in blocchi]]), np.concatenate([quali, *[b[0] for b in blocchi]])
    dentro = (xy > -25).all(1) & (xy[:, 0] < larga + 25) & (xy[:, 1] < alta + 25)
    xy, ang, quali = xy[dentro], ang[dentro], quali[dentro]
    n = len(xy)
    rov = rng.random(n) < (rng.uniform(0.05, 0.7) if rng.random() < 0.38 else 0)
    Z = Mazzo(P, quali, px * 1.15, rng, _stampa(rng, fondo, nomi, 18.7 * P.px_mm), A, ang)
    # la foto
    focale = rng.choice([24, 26, 35, 52])
    f_px = focale / 43.27 * np.hypot(*dim)
    z = larga * f_px / dim[0]
    incl = rng.normal(0, 3, 3) if rng.random() < 0.7 else np.array([*rng.normal(0, 15, 2), rng.normal(0, 5)])
    incl = np.clip(incl, -33, 33)
    a, b, _ = tv.camera(0, 0, z, incl, f_px, dim)(0)[2]                       # l'asse ottico cade in mezzo al tavolo
    giu = np.sqrt(1 - a * a - b * b)
    Hz = tv.camera(larga / 2 - z * a / giu, alta / 2 - z * b / giu, z, incl, f_px, dim)
    grigio = _tinta(rng, rng.uniform(95, 225))
    sc: dict = {"quali": range(n), "rovescio": rov, "cartone": tuple(grigio),
                "dorso": tuple(np.clip(np.array([(150, 155, 154), (166, 132, 98), (170, 160, 130), (205, 212, 216), (110, 140, 165),
                                                 (148, 160, 128), (190, 170, 140), (95, 98, 100)][rng.integers(8)]) * np.exp(rng.normal(0, 0.10, 3)), 5, 250))}
    if rng.random() < 0.25:
        sfondi.Q = q
        quad = np.array([[-300, rng.uniform(-60, 0.35 * alta)], [larga + 300, rng.uniform(-60, 0.35 * alta)], [larga + 300, alta + 300], [-300, alta + 300]])
        t = rng.choice([0, 90, 180, 270])
        R = np.round(np.array([[np.cos(np.radians(t)), np.sin(np.radians(t))], [-np.sin(np.radians(t)), np.cos(np.radians(t))]]))
        c = np.array([larga, alta]) / 2
        sc["pavimento"] = {"sfondo": (_fondo(900, 700, 1.2, rng, nomi), 1.2), "bordo": (quad - c) @ R + c, "luce": rng.uniform(0.35, 1.1)}
        sfondi.Q = q
    if rng.random() < 0.28:
        sc["riflesso"] = sfondi.finestra(Hz(0), dim[::-1], rng, (larga, alta)) * rng.uniform(0.15, 1.0)
        sc["specchio"] = rng.uniform(0, 0.5)
    if rng.random() < 0.35:
        sc["briciole"] = sfondi.briciole(int(rng.uniform(10, 260)), (larga, alta), rng)
    if rng.random() < 0.35:
        sc["oggetti"] = _oggetti(int(rng.integers(1, 7)), larga, alta, rng, nomi)
    if rng.random() < 0.10:
        b, verso = rng.uniform((0, 0), (larga, alta)), rng.uniform(0, 2 * np.pi)
        lato_v = np.array([-np.sin(verso), np.cos(verso)])
        sc["dita"] = [sfondi.dito(b + lato_v * 20 * k, verso + 0.1 * k) for k in range(rng.integers(1, 5))]
    scatola = None
    if rng.random() < 0.10:
        c, t = rng.uniform((-60, -60), (larga + 60, alta + 60)), rng.uniform(0, np.pi)
        r = np.array([rng.uniform(60, 160), rng.uniform(80, 200)])
        quad = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * r @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]]) + c
        fig = _superficie(200, 260, 2, rng, nomi) if rng.random() < 0.4 else _figura(P, rng)
        scatola = sc["scatola"] = {"angoli": quad, "alta": rng.uniform(15, 60), "figura": fig}
    luci = [{"ombra": (0.1, 0.1), "forza": rng.uniform(0.05, 0.35), "sfuma": rng.uniform(0.6, 2.0)}]
    for _ in range(rng.integers(0, 4)):
        L, t = rng.uniform(0.5, 12) if rng.random() < 0.3 else rng.uniform(0.5, 4), rng.uniform(0, 2 * np.pi)
        f = rng.uniform(0.10, 0.62)
        luci.insert(0, {"ombra": (L * np.cos(t), L * np.sin(t)), "forza": np.clip(f * (1 + np.array([-1, 0, 1]) * rng.uniform(-0.05, 0.18)), 0, 0.8),
                        "sfuma": rng.uniform(0.15, 1.6)})
    luce = {"luci": luci, "pendenza": rng.normal(0, 0.16, 2), "metà": (larga / 2, alta / 2),
            "riflessi": [(rng.uniform(0, larga), rng.uniform(0, alta), rng.uniform(30, 160), rng.uniform(0, 60)) for _ in range(rng.integers(0, 4))]}
    if rng.random() < 0.25:
        t = rng.uniform(0, 2 * np.pi)
        s = np.array([[-85, -48], [82, -44], [90, -10], [140, 60], [170, 260], [90, 260], [62, 90], [40, 42], [-40, 40], [-60, 100], [-95, 260],
                      [-170, 260], [-120, 40], [-92, 0.0]]) * rng.uniform(0.5, 1.5)
        luce["mano"] = {"forza": rng.uniform(0.15, 0.6) * (1 + np.array([-1, 0, 1]) * rng.uniform(0, 0.15)), "sfuma": rng.uniform(1, 45) * px,
                        "sagoma": s @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]]) + rng.uniform((0, 0), (larga, alta))}
    foto = {"guadagno": np.exp(rng.normal(-0.05, 0.28)), "bilanciamento": np.exp(rng.normal(0, 0.28 if rng.random() < 0.2 else 0.09, 3)).tolist(),
            "k1": rng.uniform(-0.01, 0.004), "sfocatura": rng.uniform(0.25, 1.1), "nitido": rng.uniform(0, 0.9), "dim": dim,
            "rumore": rng.choice([0.2, 0.6, 1.2, 2.5])}
    if rng.random() < 0.12:
        foto["mosso"] = (rng.uniform(1.5, 5), rng.uniform(0, 180))
    im = tv.scatta(Z, xy, ang, fondo, q, Hz, luce, rng, foto, sc)
    if rng.random() < 0.5:
        im = cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, int(rng.uniform(30, 95))])[1], 1)

    # la verità, disegnata al doppio e poi ridotta: il bordo cade anche fra un punto e l'altro
    def in_foto(p, quota):
        return (distorci(tv._porta(Hz(quota), p), foto["k1"], *dim) + 0.5) * 2 - 0.5

    d2 = (dim[1] * 2, dim[0] * 2)
    faccia, dorso, nocciolo, fianco = (np.zeros(d2, np.uint8) for _ in range(4))
    orlo = 2 * min(1.4, 0.055 * lato)
    for p in range(n):
        c = _in_mm(Z, p, xy[p], ang[p], rov[p])
        F, B = in_foto(c, spessore), in_foto(c, 0)
        a = np.maximum(np.floor(np.minimum(F.min(0), B.min(0))).astype(int) - 6, 0)
        b = np.minimum(np.ceil(np.maximum(F.max(0), B.max(0))).astype(int) + 7, (d2[1], d2[0]))
        if (b - a < 4).any():
            continue
        w = np.s_[a[1]:b[1], a[0]:b[0]]
        u, m = np.zeros((b - a)[::-1], np.uint8), np.zeros((b - a)[::-1], np.uint8)
        for t in np.linspace(0, 1, 5):
            cv2.fillPoly(u, [np.round((B + (F - B) * t - a) * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
        cv2.fillPoly(m, [np.round((F - a) * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
        for strato, valore in ((faccia, not rov[p]), (dorso, rov[p])):
            strato[w][u > 0] = 0
            strato[w][m > 0] = 255 * valore
        dentro = cv2.distanceTransform(cv2.copyMakeBorder(m, 1, 1, 1, 1, cv2.BORDER_REPLICATE), cv2.DIST_L2, 5)[1:-1, 1:-1]
        nocciolo[w][cv2.dilate(m, np.ones((3, 3), np.uint8)) > 0] = 0
        nocciolo[w][dentro > orlo] = 255
        fianco[w][u > 0] = 255
        fianco[w][m > 0] = 0
    coperti = [(p, 6) for p in sc.get("dita", ())]
    if scatola:
        coperti += [(scatola["angoli"], t) for t in np.linspace(0, scatola["alta"], 5)]
    for p, quota in coperti:
        v = np.round(in_foto(p, quota) * 16).astype(np.int32)
        for strato in (faccia, dorso, nocciolo, fianco):
            cv2.fillPoly(strato, [v], 0, cv2.LINE_8, 4)
    return im, np.dstack([cv2.resize(s, dim, interpolation=cv2.INTER_AREA) for s in (faccia, dorso, nocciolo, fianco)])


_pronti: list = []


def _mazzi(carica) -> list:
    if not _pronti:
        _pronti.extend(carica(n) for n in ("deer", "venice", "test_ordered"))
    return _pronti


def _figura(P, rng) -> np.ndarray:
    """Un'immagine qualunque da mettere su una scatola: tanti pezzi stampati accostati, senza tagli."""
    fuori = np.zeros((520, 400, 3), np.float32)
    for y in range(0, 520, 104):
        for x in range(0, 400, 100):
            c, a, _ = P.ritaglio(int(rng.integers(len(P.forme))))
            h, w = a.shape
            fuori[y:y + 104, x:x + 100] = cv2.resize(c[h // 4:3 * h // 4, w // 4:3 * w // 4], (100, 104))[:520 - y]
    return fuori


def _oggetti(quanti, larga, alta, rng, nomi) -> list:
    """Cose piatte che non sono pezzi: penne, bicchieri, telefoni, carte, monete, cavi."""
    fuori = []
    for _ in range(quanti):
        c, t = rng.uniform((0, 0), (larga, alta)), rng.uniform(0, 2 * np.pi)
        k = rng.integers(5)
        a = np.linspace(0, 2 * np.pi, 40)[:-1]
        if k == 0:
            r = rng.uniform(6, 45)
            p = np.stack([np.cos(a), np.sin(a) * rng.uniform(0.6, 1)], 1) * r
        elif k == 1:
            p = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * (rng.uniform(40, 90), rng.uniform(3, 7))
        elif k == 2:
            p = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * (rng.uniform(10, 90), rng.uniform(10, 60))
        elif k == 3:                                        # sagome a caso, anche grandi come un pezzo
            p = np.stack([np.cos(a), np.sin(a)], 1) * rng.uniform(5, 16) * (1 + 0.35 * np.sin(a * rng.integers(2, 6) + 1) * rng.random())[:, None]
        else:
            s = np.linspace(-1, 1, 30)
            m = np.stack([s * rng.uniform(60, 200), 25 * np.sin(s * rng.uniform(1, 5))], 1)
            p = np.vstack([m, (m + (0, rng.uniform(1.5, 5)))[::-1]])
        p = p @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]]) + c
        fuori.append((p, _tinta(rng), rng.uniform(0, 0.5)))
    return fuori


def _scrivi(seme: int) -> float:
    t = time.time()
    im, y = tavolo(seme)
    np.save(DATI / f"{seme:05d}.npy", np.dstack([im, y]))
    return time.time() - t


# --- la rete -----------------------------------------------------------------------------------

def crea_rete():
    """Una U con pochi canali: guarda a metà risoluzione e risponde a quella intera."""
    import torch
    from torch import nn

    def passo(a, b, s=1, d=1, k=3):
        return nn.Sequential(nn.Conv2d(a, b, k, s, d * (k // 2), dilation=d, bias=False), nn.BatchNorm2d(b), nn.ReLU(inplace=True))

    class Occhio(nn.Module):
        def __init__(self, c=(24, 40, 72, 112)):
            super().__init__()
            self.e1 = nn.Sequential(passo(3, c[0], 2, k=5), passo(c[0], c[0]))
            self.e2 = nn.Sequential(passo(c[0], c[1], 2), passo(c[1], c[1]))
            self.e3 = nn.Sequential(passo(c[1], c[2], 2), passo(c[2], c[2]), passo(c[2], c[2]))
            self.e4 = nn.Sequential(passo(c[2], c[3], 2), passo(c[3], c[3], d=2), passo(c[3], c[3], d=4), passo(c[3], c[3], d=2))
            self.e5 = nn.Sequential(passo(c[3], c[3], 2), passo(c[3], c[3], d=2), passo(c[3], c[3], d=3))
            self.d4 = passo(c[3] * 2, c[3])
            self.d3 = nn.Sequential(passo(c[3] + c[2], c[2]), passo(c[2], c[2]))
            self.d2 = nn.Sequential(passo(c[2] + c[1], c[1]), passo(c[1], c[1]))
            self.d1 = nn.Sequential(passo(c[1] + c[0], 32), passo(32, 32))
            self.fine = nn.Conv2d(32, LATI * 4, 1)
            self.su = nn.Upsample(scale_factor=2, mode="nearest")

        def forward(self, x):
            a = self.e1(x)
            b = self.e2(a)
            c = self.e3(b)
            d = self.e4(c)
            e = self.e5(d)
            d = self.d4(torch.cat([self.su(e), d], 1))
            c = self.d3(torch.cat([self.su(d), c], 1))
            b = self.d2(torch.cat([self.su(c), b], 1))
            a = self.d1(torch.cat([self.su(b), a], 1))
            return self.fine(a)

    return Occhio()


def prepara(bgr):
    """La foto come la vuole la rete: logaritmi, con il colore di mezzo della foto a zero."""
    x = np.log(bgr.astype(np.float32) + 10.0)
    return np.clip((x - np.median(x.reshape(-1, 3)[::17], 0)) / 0.6, -4, 4)


def _posto(serve: float = 2.0) -> str:
    """Scheda video se ha memoria libera per tutti, altrimenti processore."""
    import torch
    if torch.cuda.is_available():
        libera, tutta = torch.cuda.mem_get_info()
        if libera > serve * 1e9:
            torch.cuda.set_per_process_memory_fraction(min(0.5, (libera - 0.8e9) / tutta))
            return "cuda"
    return "cpu"


def impara(minuti: float) -> None:
    import copy
    from concurrent.futures import ThreadPoolExecutor

    import torch
    import torch.nn.functional as F
    disp = _posto()
    file = sorted(DATI.glob("[0-9]*.npy"))
    prova, scuola = file[::25], [f for i, f in enumerate(file) if i % 25]
    torch.manual_seed(0)
    rete = crea_rete().to(disp)
    media = copy.deepcopy(rete).eval()              # i pesi buoni sono la media degli ultimi, non gli ultimi
    print(f"{len(scuola)} tavoli, {sum(p.numel() for p in rete.parameters()) / 1e6:.2f} milioni di pesi, {disp}", flush=True)
    lato, insieme = 384, 8
    opt = torch.optim.AdamW(rete.parameters(), 2.5e-3, weight_decay=1e-4)
    scala = torch.amp.GradScaler(enabled=disp == "cuda")

    def pesca(seme):
        rng = np.random.default_rng(seme)
        X, Y = [], []
        while len(X) < insieme:
            a = np.load(scuola[rng.integers(len(scuola))], mmap_mode="r")
            t = min(int(lato * np.exp(rng.normal(0, 0.12))), a.shape[0], a.shape[1])
            y, x = rng.integers(0, a.shape[0] - t + 1), rng.integers(0, a.shape[1] - t + 1)
            a = np.array(a[y:y + t, x:x + t])
            if a[::4, ::4, 3:5].max() < 128 and rng.random() < 0.8:
                continue                            # senza pezzi si impara poco: se ne tiene qualcuno
            if t != lato:
                a = np.dstack([cv2.resize(a[..., k:k + 1], (lato, lato), interpolation=cv2.INTER_AREA if t > lato else cv2.INTER_LINEAR) for k in range(7)])
            a = np.rot90(a, rng.integers(4))
            if rng.random() < 0.5:
                a = a[:, ::-1]
            v = np.log(a[..., :3].astype(np.float32) + 10)
            v = (v - np.median(v[::5, ::5].reshape(-1, 3), 0)) * np.exp(rng.normal(0, 0.08)) + rng.normal(0, 0.12, 3)
            X.append(np.clip(v / 0.6, -4, 4).transpose(2, 0, 1))
            Y.append(a[..., 3:].transpose(2, 0, 1))
        return torch.from_numpy(np.stack(X).astype(np.float32)), torch.from_numpy(np.stack(Y).copy())

    def errore(z, y):
        z = F.pixel_shuffle(z, 2).float()
        # vicino ai bordi si sbaglia di più e conta di più
        orlo = F.max_pool2d(y, 5, 1, 2) + F.max_pool2d(-y, 5, 1, 2)
        w = 1 + 3 * orlo
        bce = (F.binary_cross_entropy_with_logits(z, y, reduction="none") * w).mean((0, 2, 3)) / w.mean((0, 2, 3))
        p = z.sigmoid()
        dado = 1 - (2 * (p * y).sum((0, 2, 3)) + 50) / ((p * p).sum((0, 2, 3)) + (y * y).sum((0, 2, 3)) + 50)
        return ((bce * 2 + dado) * torch.tensor([1.0, 0.8, 1.0, 0.4], device=z.device)).sum()

    inizio, k, corrente = time.time(), 0, 0.0
    with ThreadPoolExecutor(4) as ex:
        coda = [ex.submit(pesca, i) for i in range(8)]
        while (q := (time.time() - inizio) / 60 / minuti) < 1:
            X, Y = coda.pop(0).result()
            coda.append(ex.submit(pesca, k + 8))
            for g in opt.param_groups:
                g["lr"] = 2.5e-3 * min(1, k / 200) * (0.5 + 0.5 * np.cos(np.pi * q)) + 1e-5
            with torch.autocast(disp, enabled=disp == "cuda"):
                z = rete(X.to(disp, non_blocking=True))
            e = errore(z, Y.to(disp, non_blocking=True).float() / 255)
            opt.zero_grad(set_to_none=True)
            scala.scale(e).backward()
            scala.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(rete.parameters(), 2.0)
            scala.step(opt)
            scala.update()
            k += 1
            with torch.no_grad():
                d = min(0.999, k / (k + 20))
                for a, b in zip(media.state_dict().values(), rete.state_dict().values(), strict=True):
                    if a.dtype.is_floating_point:
                        a.lerp_(b, 1 - d)
                    else:
                        a.copy_(b)
            corrente += 0.02 * (float(e.detach()) - corrente) if k > 1 else float(e.detach())
            if k % 500 == 0:
                print(f"  {k} passi, {(time.time() - inizio) / 60:.1f} min, errore {corrente:.3f}", flush=True)
            if disp == "cuda":
                time.sleep(0.004)                   # un respiro per lo schermo, che usa la stessa scheda
    conto = np.zeros((LATI, 3))
    with torch.no_grad():
        for f in prova:
            a = np.load(f)
            z = F.pixel_shuffle(media(torch.from_numpy(prepara(a[..., :3]).transpose(2, 0, 1)[None]).to(disp)), 2)[0].cpu().numpy() > 0
            y = a[..., 3:].transpose(2, 0, 1) > 127
            conto += np.stack([(z & y).sum((1, 2)), (z & ~y).sum((1, 2)), (~z & y).sum((1, 2))], 1)
    iou = conto[:, 0] / np.maximum(conto.sum(1), 1)
    print(f"{k} passi; sovrapposizione su {len(prova)} tavoli mai visti: faccia {iou[0]:.3f} dorso {iou[1]:.3f} nocciolo {iou[2]:.3f} fianco {iou[3]:.3f}")
    torch.save(media.state_dict(), DATI / "occhio.pt")
    esporta(media.cpu())


def esporta(rete) -> None:
    """In un file che OpenCV sa leggere, coi pesi a mezza precisione: pesa la metà e risponde uguale."""
    import io

    import onnx
    import torch
    from onnx import TensorProto, helper, numpy_helper
    fuori, dove = io.BytesIO(), CASA / "incastro" / "occhio.onnx"
    torch.onnx.export(rete.eval(), torch.zeros(1, 3, 512, 512), fuori, input_names=["foto"], output_names=["strati"], opset_version=13,
                      dynamic_axes={"foto": {2: "alta", 3: "larga"}, "strati": {2: "alta", 3: "larga"}}, dynamo=False)
    m = onnx.load_from_string(fuori.getvalue())
    pesi, piene, nodi = [], [], list(m.graph.node)
    for t in m.graph.initializer:
        v = numpy_helper.to_array(t)
        if t.data_type == TensorProto.FLOAT and v.size > 64:
            piene.append(helper.make_node("Cast", [t.name + "_mezza"], [t.name], to=TensorProto.FLOAT))
            t = numpy_helper.from_array(v.astype(np.float16), t.name + "_mezza")
        pesi.append(t)
    del m.graph.initializer[:], m.graph.node[:]
    m.graph.initializer.extend(pesi)
    m.graph.node.extend(piene + nodi)
    onnx.save(m, str(dove))
    print(f"{dove.name}: {dove.stat().st_size / 1e6:.1f} MB")


def main() -> None:
    cosa = sys.argv[1]
    if cosa == "dati":
        from incastro import lavoro
        DATI.mkdir(parents=True, exist_ok=True)
        a, b = int(sys.argv[2]), int(sys.argv[3])
        t = time.time()
        tempi = lavoro.mappa(_scrivi, [s for s in range(a, b) if not (DATI / f"{s:05d}.npy").exists()])
        lavoro.chiudi()
        print(f"tavoli {a}-{b}: {time.time() - t:.0f}s, {np.mean(tempi or [0]):.1f}s l'uno")
    elif cosa == "rete":
        impara(float(sys.argv[2]))


if __name__ == "__main__":
    main()

"""Un puzzle finto fatto in casa: pezzi tagliati come da una fustella, sparsi sul tavolo e fotografati.

Serve alle prove, che così conoscono la risposta giusta, e a preparare il puzzle di esempio dell'app. Basta
un'immagine qualsiasi, e se manca se ne disegna una: niente dati esterni. Le foto hanno una vera prospettiva
(il cartone è spesso 2 mm e di sbieco se ne vede il fianco), ombre, luce di lampada e di finestra, grana, JPEG.

    python -m test.finto figura.jpg cartella --righe 28 --colonne 36 --foto 4x3

Misure in millimetri: sul puzzle finito da in alto a sinistra, sul tavolo lo stesso. Gli angoli sono in
radianti, positivi in senso orario a vedersi (y va in basso, come nelle immagini).
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

LATO = 18.7             # lato medio di una casella: 70 x 50 cm divisi in 36 x 28
SPESSORE = 2.0
PUNTI = 72              # punti di ogni lato
ORLO = 38.0             # tavolo inquadrato attorno ai pezzi
STRISCIA = 1024         # righe di tavolo preparate alla volta
FITTO = 3               # quante volte si ingrandisce una sagoma prima di riempirla: bordi senza scalini
CARTONE = (148, 158, 163)
CARTA = (232, 235, 236)
GAMMA = 1 / 2.2         # un'ombra che toglie metà della luce toglie molto meno di metà del valore di un punto


# --- il disegno -------------------------------------------------------------------------------------

def disegno(larghezza: int = 1800, altezza: int = 1350, seme: int = 0) -> np.ndarray:
    """Un paesaggio inventato: un cielo quasi vuoto, dove i pezzi si somigliano, e zone fitte di cose."""
    rng = np.random.default_rng(seme)
    w, h = larghezza, altezza
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    x, y = x / w, y / h

    def rumore(cella: float, forza: float = 1.0) -> np.ndarray:
        g = rng.standard_normal((max(2, int(h / cella)) + 1, max(2, int(w / cella)) + 1)).astype(np.float32)
        return forza * cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC)

    alto = np.clip(y / 0.62, 0, 1)[..., None]
    img = (np.array([196, 128, 62], np.float32) * (1 - alto) + np.array([168, 200, 246], np.float32) * alto)
    img += (rumore(w / 5, 7) + rumore(w / 14, 3))[..., None]
    sole = np.hypot(x - 0.73, (y - 0.27) * h / w)
    img += np.exp(-(sole / 0.16) ** 2)[..., None] * np.array([30, 75, 110], np.float32)
    img[sole < 0.055] = (150, 228, 255)
    for quota, ampio, colore in ((0.47, 0.10, (150, 120, 112)), (0.55, 0.07, (112, 92, 70)), (0.62, 0.05, (72, 84, 48))):
        onda = np.zeros(w, np.float32)
        for k in range(1, 9):
            onda += rng.normal(0, ampio / k) * np.sin(2 * np.pi * (k * x[0] + rng.uniform()))
        dentro = y > quota + onda
        roccia = (rumore(w / 60, 11) + rumore(w / 200, 9))[..., None] + np.array(colore, np.float32)
        img[dentro] = roccia[dentro]
    # il prato a strisce, poi i fiori
    prato = y > 0.72 + 0.03 * np.sin(6 * x)
    righe = 0.5 + 0.5 * np.sin(2 * np.pi * (x - 0.5) * 13 / np.maximum(y - 0.45, 0.1))
    verde = np.stack([48 + 20 * righe, 118 + 62 * righe, 74 + 58 * righe], -1) + rumore(w / 260, 13)[..., None]
    img[prato] = verde[prato]
    img = np.ascontiguousarray(np.clip(img, 0, 255).astype(np.uint8))
    tinte = [(60, 50, 225), (40, 190, 250), (235, 235, 240), (210, 70, 170), (230, 120, 60), (60, 130, 250)]
    for _ in range(170):
        fy = rng.uniform(0.76, 1.0)
        c, r = (int(rng.uniform(0, w)), int(fy * h)), w * 0.013 * (0.35 + 2.6 * (fy - 0.74)) * rng.uniform(0.7, 1.4)
        tinta = tinte[rng.integers(len(tinte))]
        for a in np.arange(5) * 2 * np.pi / 5 + rng.uniform(0, 6):
            p = (int(c[0] + r * np.cos(a)), int(c[1] + r * np.sin(a)))
            cv2.circle(img, p, max(2, int(0.62 * r)), tinta, -1, cv2.LINE_AA)
        cv2.circle(img, c, max(2, int(0.45 * r)), (40, 90, 120), -1, cv2.LINE_AA)
    # il borgo: muri, tetti, finestre
    qx = 0.05 * w
    while qx < 0.62 * w:
        largo, alto_casa, base = int(rng.uniform(0.035, 0.075) * w), int(rng.uniform(0.08, 0.22) * h), int(0.735 * h)
        muro = tuple(int(v) for v in rng.uniform((120, 160, 180), (200, 225, 245)))
        a, b = (int(qx), base - alto_casa), (int(qx) + largo, base)
        cv2.rectangle(img, a, b, muro, -1)
        cv2.fillPoly(img, [np.array([[a[0] - 6, a[1]], [b[0] + 6, a[1]], [(a[0] + b[0]) // 2, a[1] - largo // 2]])],
                     tuple(int(v) for v in rng.uniform((30, 40, 120), (80, 90, 210))), cv2.LINE_AA)
        f = max(4, largo // 6)
        for fy in range(a[1] + f, b[1] - 2 * f, int(2.6 * f)):
            for fx in range(a[0] + f, b[0] - f, 2 * f):
                cv2.rectangle(img, (fx, fy), (fx + f, fy + int(1.4 * f)), (70, 45, 35) if rng.random() < 0.7 else
                              (90, 210, 250), -1)
        qx += largo * rng.uniform(1.0, 1.25)
    # la mongolfiera e qualche uccello: poche cose in mezzo al cielo
    c, r = (int(0.24 * w), int(0.22 * h)), int(0.075 * w)
    for k in range(5):
        cv2.ellipse(img, c, (int(r * np.cos(k * np.pi / 11)), int(1.15 * r)), 0, 0, 360,
                    ((50, 60, 215), (235, 240, 245))[k % 2], -1, cv2.LINE_AA)
    cv2.rectangle(img, (c[0] - r // 6, c[1] + int(1.45 * r)), (c[0] + r // 6, c[1] + int(1.7 * r)), (40, 80, 130), -1)
    for s in (-1, 1):
        cv2.line(img, (c[0] + s * r // 2, c[1] + r), (c[0] + s * r // 6, c[1] + int(1.45 * r)), (40, 60, 80), 2)
    for _ in range(9):
        p, a = (int(rng.uniform(0.35, 0.95) * w), int(rng.uniform(0.05, 0.4) * h)), int(rng.uniform(0.008, 0.016) * w)
        for s in (-1, 1):
            cv2.ellipse(img, (p[0] + s * a, p[1]), (a, a // 2), 0, 180, 360, (60, 50, 50), 2, cv2.LINE_AA)
    return img


# --- la fustella ------------------------------------------------------------------------------------

@dataclass
class Taglio:
    """I pezzi come escono dalla scatola. Tutto per casella, contando per righe da in alto a sinistra."""
    righe: int
    colonne: int
    larghezza: float
    altezza: float
    contorni: list[np.ndarray]      # sagoma sul puzzle finito, in senso orario
    angoli: np.ndarray              # (caselle, 4, 2): alto-sinistra, alto-destra, basso-destra, basso-sinistra
    tipi: np.ndarray                # (caselle, 4): 1 sporgenza, -1 incavo, 0 dritto; su, destra, giù, sinistra

    @property
    def centri(self) -> np.ndarray:
        return self.angoli.mean(1)


def _curva(P: np.ndarray, esce: np.ndarray, entra: np.ndarray, m: int = 26) -> np.ndarray:
    """Linee lisce per i punti P (n, k, 2), date le direzioni in uscita e in entrata da ogni tratto."""
    u = np.linspace(0, 1, m)[:, None]
    base = np.hstack([2 * u ** 3 - 3 * u ** 2 + 1, u ** 3 - 2 * u ** 2 + u, -2 * u ** 3 + 3 * u ** 2, u ** 3 - u ** 2])
    dati = np.stack([P[:, :-1], esce, P[:, 1:], entra], 2)          # (n, tratti, 4, 2)
    q = np.einsum("mb,ntbx->ntmx", base, dati)
    return np.concatenate([q[:, :, :-1].reshape(len(P), -1, 2), P[:, -1:]], 1)


def _linguette(n: int, a0: np.ndarray, a1: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """n lati con la linguetta, dal punto (0, 0) a (1, 0), sporgenti verso y > 0.

    Le misure (collo stretto vicino alla base, testa tonda larga il doppio) vengono da puzzle veri; nessuna
    linguetta è uguale a un'altra. `a0`, `a1`: direzione della linea di taglio nei due nodi.
    """
    def caso(media, scarto, basso, alto):
        return np.clip(rng.normal(media, scarto, n), basso, alto)

    c, collo, alta = caso(0.5, 0.055, 0.38, 0.62), caso(0.185, 0.022, 0.14, 0.24), caso(0.325, 0.028, 0.26, 0.40)
    testa = np.clip(collo + caso(0.145, 0.022, 0.09, 0.2), 0.27, 0.42)
    sinistra, destra = collo / 2 * caso(1, 0.08, 0.8, 1.2), collo / 2 * caso(1, 0.08, 0.8, 1.2)
    q0, q1 = caso(0.062, 0.013, 0.035, 0.095), caso(0.062, 0.013, 0.035, 0.095)
    cb = c + caso(0, 0.018, -0.045, 0.045)
    b0, b1 = testa / 2 * caso(1, 0.07, 0.84, 1.16), testa / 2 * caso(1, 0.07, 0.84, 1.16)
    h0, h1 = q0 + (alta - q0) * caso(0.5, 0.045, 0.4, 0.6), q1 + (alta - q1) * caso(0.5, 0.045, 0.4, 0.6)
    cima = cb + caso(0, 0.015, -0.03, 0.03)
    z = np.zeros(n)

    def punti(*coppie):
        return np.stack([np.stack(np.broadcast_arrays(x, y), -1) for x, y in coppie], 1).astype(float)

    P = punti((z, z), (c - sinistra, q0), (cb - b0, h0), (cima, alta), (cb + b1, h1), (c + destra, q1), (z + 1, z))
    m0, m1 = 2 * (c - sinistra) * caso(1, 0.1, 0.8, 1.2), 2 * (1 - c - destra) * caso(1, 0.1, 0.8, 1.2)
    k0, k1 = caso(0.35, 0.05, 0.24, 0.46), caso(0.35, 0.05, 0.24, 0.46)
    esce = punti((m0 * np.cos(a0), m0 * np.sin(a0)), (z, 1.5 * (h0 - q0)), (z, 1.657 * (alta - h0)),
                 (1.657 * (cb + b1 - cima), z), (z, -1.3 * (h1 - q1)), (z, -k1))
    entra = punti((z, k0), (z, 1.3 * (h0 - q0)), (1.657 * (cima - cb + b0), z), (z, -1.657 * (alta - h1)),
                  (z, -1.5 * (h1 - q1)), (m1 * np.cos(a1), m1 * np.sin(a1)))
    # la linguetta intera un po' storta sul suo collo
    t = caso(0, 0.08, -0.2, 0.2)
    R = np.stack([np.stack([np.cos(t), np.sin(t)], -1), np.stack([-np.sin(t), np.cos(t)], -1)], 1)
    perno = np.stack([c, z], -1)[:, None]
    P[:, 1:6] = (P[:, 1:6] - perno) @ R + perno
    esce[:, 1:], entra[:, :-1] = esce[:, 1:] @ R, entra[:, :-1] @ R
    linee = _curva(P, esce, entra)
    # la lama non è perfetta: una lieve irregolarità, che si spegne sui nodi
    s = np.linspace(0, 1, linee.shape[1])
    onda = sum(rng.normal(0, 0.0032, (n, 1)) * np.sin(2 * np.pi * k * s + rng.uniform(0, 6.28, (n, 1))) for k in range(2, 6))
    d = np.gradient(linee, axis=1)
    d /= np.maximum(np.hypot(d[..., 0], d[..., 1]), 1e-9)[..., None]
    return linee + np.stack([-d[..., 1], d[..., 0]], -1) * (onda * np.sin(np.pi * s) ** 0.7)[..., None]


def _uniformi(linea: np.ndarray, n: int) -> np.ndarray:
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(linea, axis=0).T))])
    t = np.linspace(0, s[-1], n)
    return np.stack([np.interp(t, s, linea[:, 0]), np.interp(t, s, linea[:, 1])], 1)


def taglia(righe: int, colonne: int, rapporto: float, rng: np.random.Generator) -> Taglio:
    """Taglia il puzzle. `rapporto`: larghezza su altezza di una casella."""
    cw, ch = LATO * np.sqrt(rapporto), LATO / np.sqrt(rapporto)

    def fila(n, passo):         # colonne e righe mai tutte uguali
        s = np.concatenate([[0], np.cumsum(np.clip(rng.normal(1, 0.03, n), 0.92, 1.08))])
        return s * n * passo / s[-1]

    W, H = colonne * cw, righe * ch
    nodi = np.stack(np.meshgrid(fila(colonne, cw), fila(righe, ch)), -1)
    storti = np.clip(rng.normal(0, 0.033, nodi.shape), -0.07, 0.07) * (cw, ch)
    storti[[0, -1], :, 1] = 0
    storti[:, [0, -1], 0] = 0
    storti[[0, 0, -1, -1], [0, -1, 0, -1]] = 0
    nodi += storti

    def linee(N):
        """Dove vanno le linee di taglio nei nodi, per tutti i lati che corrono lungo il secondo asse di N."""
        a, b = N[:, :-1], N[:, 1:]
        verso = np.empty_like(N)
        verso[:, 1:-1] = N[:, 2:] - N[:, :-2]
        verso[:, 0], verso[:, -1] = N[:, 1] - N[:, 0], N[:, -1] - N[:, -2]
        ang = np.arctan2(verso[..., 1], verso[..., 0]) + np.clip(rng.normal(0, 0.05, N.shape[:2]), -0.12, 0.12)
        d = b - a
        corda = np.arctan2(d[..., 1], d[..., 0])
        return a.reshape(-1, 2), d.reshape(-1, 2), (ang[:, :-1] - corda).ravel(), (ang[:, 1:] - corda).ravel()

    a, d, t0, t1 = (np.concatenate(v) for v in zip(linee(nodi), linee(nodi.transpose(1, 0, 2)), strict=True))
    n_oriz = (righe + 1) * colonne
    verso = np.where(rng.random(len(a)) < 0.5, 1, -1)
    lati = np.empty((len(a), PUNTI, 2))

    def rifai(quali):
        v = verso[quali]
        for k, l in zip(quali, _linguette(len(quali), v * t0[quali], v * t1[quali], rng), strict=True):
            q = _uniformi(l, PUNTI)
            u, f = d[k], np.array([-d[k][1], d[k][0]]) * verso[k]
            lati[k] = a[k] + q[:, :1] * u + q[:, 1:] * f

    rifai(np.arange(len(a)))
    oriz = np.arange(n_oriz).reshape(righe + 1, colonne)
    vert = n_oriz + np.arange((colonne + 1) * righe).reshape(colonne + 1, righe).T
    bordo = np.concatenate([oriz[0], oriz[-1], vert[:, 0], vert[:, -1]])
    lati[bordo] = a[bordo, None] + np.linspace(0, 1, PUNTI)[None, :, None] * d[bordo, None]
    # i quattro lati di ogni pezzo: su, destra, giù, sinistra
    quattro = np.stack([oriz[:-1], vert[:, 1:], oriz[1:], vert[:, :-1]], -1).reshape(-1, 4)
    for _ in range(60):
        rifare = np.setdiff1d(_troppo_vicini(lati[quattro], quattro), bordo)
        if not len(rifare):
            break
        rifai(rifare)
    contorni = []
    for s, e, g, o in quattro:
        giro = np.vstack([lati[s][:-1], lati[e][:-1], lati[g][:0:-1], lati[o][:0:-1]])
        contorni.append(_rifila(giro))
    # la linguetta va dalla parte di `verso`: per il pezzo sotto o a destra è un incavo, e viceversa
    fuori = verso[quattro] * np.array([-1, -1, 1, 1])
    fuori[np.isin(quattro, bordo)] = 0
    # sopra, il lato orizzontale sporge verso il basso se `verso` vale 1; quello verticale verso sinistra
    tipi = np.stack([fuori[:, 0], fuori[:, 1], fuori[:, 2], fuori[:, 3]], 1).astype(int)
    n = nodi
    angoli = np.stack([n[:-1, :-1], n[:-1, 1:], n[1:, 1:], n[1:, :-1]], 2).reshape(-1, 4, 2)
    return Taglio(righe, colonne, W, H, contorni, angoli, tipi)


def _troppo_vicini(P: np.ndarray, nomi: np.ndarray, stretto: float = 0.115) -> np.ndarray:
    """I lati da ritagliare: due linguette dello stesso pezzo che quasi si toccano lo spezzerebbero."""
    q = P[:, :, 2:-2:3]
    capo, coda = P[:, :, :1], P[:, :, -1:]
    lontano = np.minimum(np.hypot(*np.moveaxis(q - capo, -1, 0)), np.hypot(*np.moveaxis(q - coda, -1, 0))) > 0.24 * LATO
    fuori = []
    for i in range(4):
        for j in range(i + 1, 4):
            d = np.hypot(*np.moveaxis(q[:, i, :, None] - q[:, j, None], -1, 0))
            brutti = ((d < stretto * LATO) & lontano[:, i, :, None] & lontano[:, j, None]).any((1, 2))
            fuori.append(nomi[brutti, j])
    return np.unique(np.concatenate(fuori))


def _rifila(c: np.ndarray, gioco: float = 0.05, smusso: float = 0.22) -> np.ndarray:
    """Angoli appena arrotondati e il gioco che lascia la lama."""
    n = 4 * PUNTI
    c = _uniformi(np.vstack([c, c[:1]]), n + 1)[:-1]
    passo = np.hypot(*(c[1] - c[0]))
    f = np.fft.fftfreq(n, passo)
    c = np.fft.ifft(np.fft.fft(c, axis=0) * np.exp(-2 * (np.pi * smusso * f) ** 2)[:, None], axis=0).real
    t = np.roll(c, -1, 0) - np.roll(c, 1, 0)
    t /= np.hypot(*t.T)[:, None]
    return c - np.stack([t[:, 1], -t[:, 0]], 1) * gioco


# --- il tavolo --------------------------------------------------------------------------------------

def gira(p: np.ndarray, angolo: float) -> np.ndarray:
    c, s = np.cos(angolo), np.sin(angolo)
    return np.asarray(p, float) @ np.array([[c, s], [-s, c]])


def sparpaglia(pezzi: list[np.ndarray], colonne: int, passo: float, rng: np.random.Generator,
               distacco: float = 1.8) -> tuple[np.ndarray, np.ndarray]:
    """File alla buona, come le fa una persona, ognuno girato a caso: (centri, angoli). Nessuno si tocca.

    `pezzi`: sagome attorno al proprio centro, nell'ordine in cui vanno posate.
    """
    xy, ang, posati = np.zeros((len(pezzi), 2)), np.zeros(len(pezzi)), []
    fase = rng.uniform(0, 6.28, 3)
    for k, sagoma in enumerate(pezzi):
        r, c = divmod(k, colonne)
        meta = np.array([c + 0.5, r + 0.5]) * passo
        meta += 0.06 * passo * np.array([np.sin(r * 1.7 + fase[0]), np.sin(c * 0.35 + fase[1]) + np.sin(c * 0.9 + fase[2])])
        vicini = [posati[j] for j in (k - 1, k - colonne - 1, k - colonne, k - colonne + 1)
                  if j >= 0 and abs(j % colonne - c) < 2]
        for prova in range(400):
            a = rng.uniform(0, 2 * np.pi)
            p = meta + rng.normal(0, 0.07, 2) * passo * max(0.0, 1 - prova / 200)
            q = gira(sagoma[::4], a) + p
            if all(np.hypot(*np.moveaxis(q[:, None] - v, -1, 0)).min() > distacco for v in vicini):
                break
        else:
            raise ValueError("I pezzi non ci stanno: serve un passo più largo.")
        xy[k], ang[k] = p, a
        posati.append(q)
    return xy, ang


def _onde(h: int, w: int, celle: tuple[float, float], rng: np.random.Generator) -> np.ndarray:
    g = rng.standard_normal((max(2, int(h / celle[0])) + 2, max(2, int(w / celle[1])) + 2)).astype(np.float32)
    return cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC)


def _ingrandisci(piccola: np.ndarray, p: int, da: int, h: int, w: int) -> np.ndarray:
    """Una striscia a grandezza piena, dalla riga `da`, di una mappa calcolata un punto ogni `p`."""
    A = np.array([[1 / p, 0, 0], [0, 1 / p, da / p]])
    return cv2.warpAffine(piccola, A, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)


# Le superfici danno scarti attorno a zero, a strisce: un tavolo intero passa i cento milioni di punti.

def _legno(h: int, w: int, q: float, rng: np.random.Generator, soglia: float, forza: float, lungo: float,
           largo: float) -> Iterator[np.ndarray]:
    """Fasce larghe appena accennate e pori: trattini scuri e netti, più fitti fra un anello e l'altro, con un filo
    di luce sul bordo. `lungo` e `largo` in millimetri; `soglia`: più è alta e meno sono."""
    p = max(1, round(q))
    H, W, u = h // p + 2, w // p + 2, q / p
    v = np.arange(H, dtype=np.float32)[:, None] / u + 9 * _onde(H, W, (110 * u, 420 * u), rng) + 1.3 * _onde(H, W, (24 * u, 130 * u), rng)
    anelli = np.sin(v * 0.85 + 2.2 * np.sin(v * 0.21))
    fasce = 0.09 * anelli + 0.20 * _onde(H, W, (34 * u, 300 * u), rng)
    filo = max(1, round(0.28 * q))
    for da in range(0, h, STRISCIA):
        n = min(STRISCIA, h - da)
        fuori = _ingrandisci(fasce, p, da, n, w) + 0.10 * _onde(n, w, (1.1 * q, 60 * q), rng)
        g = rng.standard_normal((n, w), dtype=np.float32)
        fuori += 0.10 * g
        g = cv2.GaussianBlur(g, (0, 0), sigmaX=0.45 * q, sigmaY=max(0.5, largo * q))
        pori = cv2.GaussianBlur(g, (2 * int(3 * lungo * q) + 1, 1), lungo * q)
        pori = pori / float(pori.std()) + 0.4 / float(g.std()) * g + 0.5 * _ingrandisci(anelli, p, da, n, w)
        pori = np.clip((pori - soglia) * 1.4, 0, 1)
        fuori -= forza * pori
        fuori[filo:] += 0.45 * pori[:-filo] * (1 - pori[filo:])
        yield fuori


def _panno(h: int, w: int, q: float, rng: np.random.Generator) -> Iterator[np.ndarray]:
    p = max(1, round(q))
    macchie = 0.5 * _onde(h // p + 2, w // p + 2, (55 * q / p, 80 * q / p), rng)
    for da in range(0, h, STRISCIA):
        n = min(STRISCIA, h - da)
        pelo = cv2.GaussianBlur(rng.standard_normal((n, w), dtype=np.float32), (0, 0), max(0.5, 0.16 * q))
        yield 0.42 / float(pelo.std()) * pelo + _ingrandisci(macchie, p, da, n, w)


# colore di base (BGR), quanto pesano le venature, superficie, quanto è lucido
TAVOLI = {
    "rovere nero": ((50, 53, 58), 0.42, partial(_legno, soglia=1.1, forza=2.1, lungo=1.9, largo=0.12), 1.0),
    "noce": ((58, 82, 118), 0.30, partial(_legno, soglia=1.3, forza=1.5, lungo=3.0, largo=0.06), 0.55),
    "rovere": ((112, 158, 196), 0.17, partial(_legno, soglia=1.2, forza=1.7, lungo=3.5, largo=0.06), 0.5),
    "panno grigio": ((104, 102, 98), 0.13, _panno, 0.0),
    "panno verde": ((66, 98, 38), 0.16, _panno, 0.0),
    "cartoncino": ((206, 212, 214), 0.025, _panno, 0.15),
}


@dataclass
class Piano:
    """La superficie del tavolo: una mappa di chiari e scuri, e la tabella che ne fa colori."""
    mappa: np.ndarray
    q: float                        # punti per millimetro
    tabella: np.ndarray             # (1, 256, 3)
    lucido: float


def _piano(tipo: str, w: float, h: float, q: float, rng: np.random.Generator) -> Piano:
    base, forza, superficie, lucido = TAVOLI[tipo]
    mappa, y = np.empty((int(h * q), int(w * q)), np.uint8), 0
    for s in superficie(*mappa.shape, q, rng):
        mappa[y:y + len(s)] = np.clip(s * 60 + 150, 0, 255)
        y += len(s)
    livelli = (np.arange(256, dtype=np.float32) - 150) / 60
    # nel legno lo scuro è anche più caldo
    colori = np.array(base, np.float32) * np.exp(forza * livelli[:, None] * np.array([1.12, 1.0, 0.92], np.float32))
    return Piano(mappa, q, np.clip(colori, 0, 255).astype(np.uint8)[None], lucido)


# --- il telefono ------------------------------------------------------------------------------------

@dataclass
class Telefono:
    """Da dove è stata scattata una foto. Il tavolo è a quota 0, la faccia dei pezzi a quota SPESSORE."""
    larghezza: int
    altezza: int
    f: float
    k1: float
    R: np.ndarray                   # dal tavolo al telefono; il terzo asse va dal telefono al tavolo
    C: np.ndarray                   # posizione, con z verso il basso (quindi negativa)

    @property
    def mezzo(self) -> np.ndarray:
        return np.array([(self.larghezza - 1) / 2, (self.altezza - 1) / 2])

    def proietta(self, xy: np.ndarray, quota: float = SPESSORE) -> np.ndarray:
        """Dai millimetri del tavolo ai punti della foto."""
        xy = np.asarray(xy, float)
        p = (np.concatenate([xy, np.full((*xy.shape[:-1], 1), -quota)], -1) - self.C) @ self.R.T
        u = p[..., :2] / p[..., 2:]
        return u * (1 + self.k1 * (u ** 2).sum(-1, keepdims=True)) * self.f + self.mezzo

    def riporta(self, p: np.ndarray, quota: float = SPESSORE) -> np.ndarray:
        d = (np.asarray(p, float) - self.mezzo) / self.f
        u = d
        for _ in range(5):
            u = d / (1 + self.k1 * (u ** 2).sum(-1, keepdims=True))
        v = np.concatenate([u, np.ones((*u.shape[:-1], 1))], -1) @ self.R
        return self.C[:2] + v[..., :2] * (-quota - self.C[2]) / v[..., 2:]

    def densita(self, xy: np.ndarray) -> float:
        """Punti della foto per millimetro attorno a un punto del tavolo."""
        q = self.proietta(np.asarray(xy, float) + np.array([[0, 0], [1, 0], [0, 1]]))
        return float(np.sqrt(abs(np.linalg.det(q[1:] - q[0]))))


def _punta(mira: np.ndarray, inquadra: float, dim: tuple[int, int], f: float, storto: np.ndarray) -> Telefono:
    """Il telefono tenuto a mano verso un punto del tavolo. `storto`: beccheggio, rollio, giro (gradi)."""
    ax, ay, az = np.radians(storto)
    Rx = np.array([[1, 0, 0], [0, np.cos(ax), -np.sin(ax)], [0, np.sin(ax), np.cos(ax)]])
    Ry = np.array([[np.cos(ay), 0, np.sin(ay)], [0, 1, 0], [-np.sin(ay), 0, np.cos(ay)]])
    Rz = np.array([[np.cos(az), -np.sin(az), 0], [np.sin(az), np.cos(az), 0], [0, 0, 1]])
    R = Rx @ Ry @ Rz
    C = np.array([*mira, 0.0]) - R[2] * inquadra * f / dim[0]
    return Telefono(*dim, f, -0.012, R, C)


@dataclass
class Luce:
    """La stanza: una lampada che fa ombra, la finestra che schiarisce da un lato, i riflessi sul tavolo."""
    lampada: np.ndarray             # di quanto si sposta l'ombra, in mm per mm di altezza
    forza: float                    # quanta della luce viene da lei: il resto arriva da tutta la stanza
    macchie: list[tuple]            # (x, y, raggio, (b, g, r)): dove la luce cambia, e di quanto
    riflessi: list[tuple]           # (x, y, raggio, (b, g, r)): la lampada e la finestra viste nel lucido


def _luce(w: float, h: float, lampada: float | None, rng: np.random.Generator) -> Luce:
    calda, fredda = np.array([-0.07, 0.0, 0.05]), np.array([0.05, 0.0, -0.05])
    macchie = [(rng.uniform(-0.2, 1.2) * w, rng.uniform(-0.2, 1.2) * h, rng.uniform(0.5, 0.9) * max(w, h),
                tuple(rng.uniform(-0.13, 0.13) + tinta)) for tinta in (calda, fredda, 0 * calda)]
    riflessi = [(rng.uniform(0, w), rng.uniform(0, h), rng.uniform(90, 210),
                 tuple(rng.uniform(20, 60) * tinta)) for tinta in (np.array([0.62, 0.86, 1.0]), np.array([1.0, 0.8, 0.55]))]
    a, forza = rng.uniform(0, 2 * np.pi), rng.uniform(0.3, 0.55)
    return Luce(np.array([np.cos(a), np.sin(a)]) * rng.uniform(0.5, 1.0), forza if lampada is None else lampada, macchie,
                riflessi)


# --- lo scatto --------------------------------------------------------------------------------------

@dataclass
class Foto:
    """Una foto e la verità su quello che ci si vede."""
    file: Path
    telefono: Telefono
    centri: np.ndarray              # (pezzi, 2) centro della faccia nella foto, anche fuori dai margini
    interi: np.ndarray              # (pezzi,) si vede tutto
    visti: np.ndarray               # (pezzi,) se ne vede almeno un pezzetto


@dataclass
class Studio:
    """Il tavolo pronto per le foto: resta da parte, così se ne possono scattare altre."""
    piano: Piano
    luce: Luce
    stampa: np.ndarray              # la figura stampata
    densita: float                  # punti della stampa per millimetro


@dataclass
class Finto:
    """Il puzzle finto. I pezzi si contano nell'ordine in cui stanno sul tavolo, per file."""
    cartella: Path
    taglio: Taglio
    casella: np.ndarray             # dove va ogni pezzo
    centro: np.ndarray              # (pezzi, 2) dove sta sul tavolo
    angolo: np.ndarray              # di quanto è girato, rispetto a come sta nel puzzle finito
    foto: list[Foto] = field(default_factory=list)
    figura: Path | None = None      # la foto della scatola
    angoli: np.ndarray | None = None        # dove sta la figura in quella foto, da in alto a sinistra
    studio: Studio | None = field(default=None, repr=False)

    @property
    def righe(self) -> int:
        return self.taglio.righe

    @property
    def colonne(self) -> int:
        return self.taglio.colonne

    def sul_tavolo(self, k: int, punti: np.ndarray | None = None) -> np.ndarray:
        """La sagoma del pezzo k dove sta sul tavolo (o altri suoi punti, dati sul puzzle finito)."""
        c = self.casella[k]
        p = self.taglio.contorni[c] if punti is None else punti
        return gira(p - self.taglio.centri[c], self.angolo[k]) + self.centro[k]

    def in_foto(self, k: int, f: int, quota: float = SPESSORE) -> np.ndarray:
        """La stessa sagoma nella foto f: a quota SPESSORE il bordo della stampa, a 0 quello che tocca il tavolo."""
        return self.foto[f].telefono.proietta(self.sul_tavolo(k), quota)

    def angoli_in_foto(self, k: int, f: int) -> np.ndarray:
        """Gli angoli del pezzo nella foto, a partire da quello che nel puzzle finito sta in alto a sinistra."""
        return self.foto[f].telefono.proietta(self.sul_tavolo(k, self.taglio.angoli[self.casella[k]]))

    def verita(self) -> dict:
        return {"righe": self.righe, "colonne": self.colonne, "casella": self.casella.tolist(),
                "centro": self.centro.round(2).tolist(), "angolo": self.angolo.round(5).tolist(),
                "figura": self.figura and self.figura.name,
                "angoli": None if self.angoli is None else self.angoli.round(2).tolist(),
                "foto": [{"file": f.file.name, "centri": f.centri.round(1).tolist(), "interi": f.interi.tolist()}
                         for f in self.foto]}


def _riempi(tela: np.ndarray, p: np.ndarray, valore: int, fitto: int) -> None:
    """Riempie una sagoma su una tela `fitto` volte più grande, con precisione di un sedicesimo di punto."""
    cv2.fillPoly(tela, [np.round(((p + 0.5) * fitto - 0.5) * 16).astype(np.int32)], valore, cv2.LINE_8, 4)


def _tinta(luci: list[tuple], xy: np.ndarray) -> np.ndarray:
    """Somma di macchie di luce nei punti dati del tavolo: (..., 3)."""
    somma = np.zeros((*xy.shape[:-1], 3), np.float32)
    for x, y, raggio, colore in luci:
        g = np.exp(-((xy[..., 0] - x) ** 2 + (xy[..., 1] - y) ** 2) / (2 * raggio ** 2))
        somma += (g[..., None] * np.array(colore)).astype(np.float32)
    return somma


def _scatta(finto: Finto, tel: Telefono, rng: np.random.Generator) -> np.ndarray:
    W, H = tel.larghezza, tel.altezza
    piano, luce = finto.studio.piano, finto.studio.luce
    # il tavolo: la prospettiva è liscia, si calcola ogni 16 punti
    passo = 16
    maglia = np.stack(np.meshgrid(np.arange(0, W + passo, passo), np.arange(0, H + passo, passo)), -1)
    a_terra = tel.riporta(maglia, 0.0)
    mx, my = np.meshgrid(np.arange(W, dtype=np.float32) / passo, np.arange(H, dtype=np.float32) / passo)
    m = cv2.remap(((a_terra + ORLO * 3) * piano.q).astype(np.float32), mx, my, cv2.INTER_LINEAR)
    grigio = cv2.remap(piano.mappa, m, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    img = cv2.LUT(cv2.merge([grigio] * 3), piano.tabella)
    # i riflessi stanno sulla vernice, non nei pori, e si vedono dove il telefono li guarda
    if piano.lucido:
        r = np.clip(piano.lucido * _tinta(luce.riflessi, _specchio(a_terra, tel)), 0, 255)
        r = cv2.remap(r, mx, my, cv2.INTER_LINEAR).astype(np.uint8)
        img = cv2.add(img, cv2.multiply(r, cv2.merge([grigio] * 3), scale=1 / 150))
    del m, mx, my, grigio

    vicini = np.nonzero([((c > -90) & (c < (W + 90, H + 90))).all() for c in tel.proietta(finto.centro)])[0]
    base = {k: tel.proietta(finto.sul_tavolo(k), 0.0) for k in vicini}
    # le ombre a metà risoluzione: quella larga della stanza e quella netta della lampada
    ombra = np.zeros((H // 2 + 1, W // 2 + 1), np.uint8)
    netta = ombra.copy()
    px = tel.densita(finto.centro.mean(0))
    for k in vicini:
        _riempi(ombra, (base[k] - 0.5) / 2, 255, 1)
        for t in (0.35, 0.7, 1.0):
            q = tel.proietta(finto.sul_tavolo(k) + luce.lampada * SPESSORE * t, 0.0)
            _riempi(netta, (q - 0.5) / 2, 255, 1)
    ombra = cv2.GaussianBlur(ombra, (0, 0), max(0.6, 1.5 * px / 2)).astype(np.float32) / 255
    netta = cv2.GaussianBlur(netta, (0, 0), max(0.5, 0.42 * px / 2)).astype(np.float32) / 255
    resta = (1 - luce.forza) * (1 - ombra) + luce.forza * (1 - netta)
    resta = cv2.resize((255 * resta ** GAMMA).astype(np.uint8), (W, H), interpolation=cv2.INTER_LINEAR)
    img = cv2.multiply(img, cv2.merge([resta] * 3), scale=1 / 255)
    for k in vicini:
        _posa(img, finto, k, base[k], tel, rng)
    return _sviluppa(img, tel, a_terra, passo, luce, rng)


def _specchio(xy: np.ndarray, tel: Telefono) -> np.ndarray:
    """Un riflesso non sta fermo: spostando il telefono si sposta anche lui, un po' meno."""
    return xy + (tel.C[:2] - xy) * 0.35


def _posa(img: np.ndarray, finto: Finto, k: int, base: np.ndarray, tel: Telefono, rng: np.random.Generator) -> None:
    """Disegna un pezzo: il fianco di cartone, la faccia stampata, l'orlo bianco della carta tagliata."""
    luce, stampa, densita = finto.studio.luce, finto.studio.stampa, finto.studio.densita
    faccia = tel.proietta(finto.sul_tavolo(k))
    chiaro, orlo, lucido = rng.normal(1, 0.018), rng.uniform(0.25, 0.75), rng.uniform(0.5, 1.0)
    tutti = np.vstack([base, faccia])
    a = np.maximum(np.floor(tutti.min(0)).astype(int) - 5, 0)
    b = np.minimum(np.ceil(tutti.max(0)).astype(int) + 6, img.shape[1::-1])
    if (b - a < 4).any():
        return
    w, h = (b - a).tolist()
    px = tel.densita(finto.centro[k])
    # il fianco: la sagoma dal tavolo alla faccia, più scura in basso
    fianco = np.zeros((h * FITTO, w * FITTO), np.uint8)
    sporge = float(np.hypot(*(faccia - base).mean(0)))
    strati = max(2, int(np.ceil(sporge / 1.2)))
    for i in range(strati):
        t = i / strati
        _riempi(fianco, base + (faccia - base) * t - a, int(150 + 90 * t), FITTO)
    piccola = (w, h)
    pieno = cv2.resize((fianco > 0).astype(np.uint8) * 255, piccola, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    tono = cv2.resize(fianco, piccola, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    alto = np.zeros_like(fianco)
    _riempi(alto, faccia - a, 255, FITTO)
    alto = cv2.resize(alto, piccola, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    # la stampa, presa dal disegno e messa al suo posto
    q4 = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], float)
    c = finto.casella[k]
    sul_puzzle = gira(tel.riporta(q4 + a) - finto.centro[k], -finto.angolo[k]) + finto.taglio.centri[c]
    A = cv2.getPerspectiveTransform((sul_puzzle * densita - 0.5).astype(np.float32), q4.astype(np.float32))
    col = cv2.warpPerspective(stampa, A, piccola, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    # verso l'orlo la carta si piega in giù: un filo bianco, e un lato prende luce
    s = max(0.7, 0.20 * px)
    vicino = np.clip(2 * (1 - cv2.GaussianBlur(alto, (0, 0), s)), 0, 1)[..., None]
    dolce = cv2.GaussianBlur(alto, (0, 0), max(0.8, 0.32 * px))
    verso = -luce.lampada / max(np.hypot(*luce.lampada), 1e-6)
    pende = -(cv2.Sobel(dolce, cv2.CV_32F, 1, 0) * verso[0] + cv2.Sobel(dolce, cv2.CV_32F, 0, 1) * verso[1])[..., None]
    pende *= 0.32 * px / 2.4
    col = (col * chiaro) * (1 - orlo * vicino ** 2) + np.array(CARTA, np.float32) * orlo * vicino ** 2
    velo = 0.4 * lucido * _tinta(luce.riflessi, _specchio(finto.centro[k], tel))
    col = col * (1 + 0.24 * pende) + 120 * lucido * np.clip(pende - 0.42, 0, 1) + velo
    cartone = np.array(CARTONE, np.float32) * (tono[..., None] * (1 + 0.22 * pende))
    zona = img[a[1]:b[1], a[0]:b[0]]
    fuori = zona * (1 - pieno[..., None]) + cartone
    fuori = fuori * (1 - alto[..., None]) + col * alto[..., None]
    np.copyto(zona, np.clip(fuori, 0, 255).astype(np.uint8))


def _sviluppa(img: np.ndarray, tel: Telefono, a_terra: np.ndarray, passo: int, luce: Luce,
              rng: np.random.Generator) -> np.ndarray:
    """Luce della stanza, obiettivo, grana del sensore e i ritocchi che fa ogni telefono."""
    W, H = tel.larghezza, tel.altezza
    gx, gy = np.meshgrid(np.arange(a_terra.shape[1]) * passo, np.arange(a_terra.shape[0]) * passo)
    r2 = ((gx - W / 2) ** 2 + (gy - H / 2) ** 2) / (0.25 * (W * W + H * H))
    g = (1 + _tinta(luce.macchie, a_terra)) * (1 - 0.16 * r2 ** 1.3)[..., None]
    g = (g * rng.normal(1, 0.03) * rng.normal(1, 0.014, 3)).astype(np.float32)
    img = cv2.GaussianBlur(img, (0, 0), 0.62)
    nitida = cv2.addWeighted(img, 1.35, cv2.GaussianBlur(img, (0, 0), 1.6), -0.35, 0)
    # la curva del telefono: più contrasto in mezzo, neri appena alzati
    v = np.arange(256, dtype=np.float32) / 255
    curva = np.clip(255 * (0.015 + 0.985 * (v + 0.09 * np.sin(2 * np.pi * (v - 0.5)) / 2)), 0, 255)
    mx = np.arange(W, dtype=np.float32) / passo
    for y in range(0, H, 256):      # a strisce, per non tenere in memoria la foto intera in virgola mobile
        s = nitida[y:y + 256]
        qx, qy = np.meshgrid(mx, np.arange(y, y + len(s), dtype=np.float32) / passo)
        t = s.astype(np.float32) * cv2.remap(g, qx, qy, cv2.INTER_LINEAR)
        fine = rng.standard_normal((len(s), W), dtype=np.float32)
        larga = cv2.resize(rng.standard_normal((len(s) // 2 + 1, W // 2 + 1, 3), dtype=np.float32), (W, len(s)))
        t += (0.6 * fine[..., None] + 0.8 * larga) * (0.9 + 0.075 * np.sqrt(np.maximum(t, 0)))
        s[:] = np.interp(np.clip(t, 0, 255), np.arange(256), curva).astype(np.uint8)
    return nitida


# --- la scatola -------------------------------------------------------------------------------------

def scatola(immagine: np.ndarray, seme: int = 0, storta: float = 0.03) -> tuple[np.ndarray, np.ndarray]:
    """La foto della scatola: la figura coi colori un po' carichi, il marchio sopra, presa a mano.

    Restituisce la foto e i quattro angoli della figura, da in alto a sinistra in senso orario.
    """
    rng = np.random.default_rng(seme + 77)
    s = 1500 / max(immagine.shape[:2])
    im = cv2.resize(immagine, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    lab = cv2.cvtColor(im.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
    lab = lab * (1.03, 1.14, 1.14) + (-1.0, 1.5, -2.0)
    im = np.clip(cv2.cvtColor(lab.astype(np.float32), cv2.COLOR_LAB2BGR) * 255, 0, 255).astype(np.uint8)
    h, w = im.shape[:2]
    cv2.rectangle(im, (int(0.02 * w), int(0.03 * h)), (int(0.15 * w), int(0.11 * h)), (150, 40, 30), -1)
    cv2.putText(im, "PROVA", (int(0.03 * w), int(0.09 * h)), cv2.FONT_HERSHEY_DUPLEX, w / 1100, (255, 255, 255), 2, cv2.LINE_AA)
    m = int(0.09 * w)
    W, H = w + 2 * m, h + 2 * m
    q = np.array([[m, m], [m + w, m], [m + w, m + h], [m, m + h]], float) + rng.uniform(-storta, storta, (4, 2)) * w
    A = cv2.getPerspectiveTransform(np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32) - 0.5, q.astype(np.float32))
    fuori = cv2.warpPerspective(im, A, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                                borderValue=(52, 40, 120)).astype(np.float32)
    luce = np.linspace(0.92, 1.07, W, dtype=np.float32)[None, :, None]
    fuori = fuori * luce + rng.standard_normal(fuori.shape, dtype=np.float32) * 2
    return np.clip(fuori, 0, 255).astype(np.uint8), q + 0.5


# --- tutto insieme ----------------------------------------------------------------------------------

def genera(cartella: Path | str, immagine: np.ndarray | None = None, righe: int = 8, colonne: int = 10,
           foto: tuple[int, int] = (2, 1), dimensioni: tuple[int, int] = (1500, 2000), tavolo: str = "noce",
           sormonto: float = 0.34, focale: float = 26, inclinazione: float = 3.5, passo: float = 36.5,
           lampada: float | None = None, seme: int = 0, qualita: int = 93, insieme: int = 3) -> Finto:
    """Taglia l'immagine, sparge i pezzi, fa `foto[0]` x `foto[1]` fotografie. Tutto finisce in `cartella`.

    `dimensioni`: larghezza e altezza delle foto in punti. `focale`: equivalente 35 mm (26 è la fotocamera
    normale di un telefono, 52 lo zoom 2x). `sormonto`: quota di ogni foto ripetuta in quella accanto.
    `lampada`: quanta luce viene da una lampada sola (0..1): di solito una via di mezzo, sopra 0,7 le ombre
    sono nere. `insieme`: quante foto si preparano alla volta; ognuna da 12 milioni di punti tiene circa 300 MB.
    """
    cartella = Path(cartella)
    cartella.mkdir(parents=True, exist_ok=True)
    semi = np.random.SeedSequence(seme).spawn(4)
    rng = np.random.default_rng(semi[0])
    immagine = disegno(180 * colonne, round(180 * righe * 0.96), seme) if immagine is None else immagine
    # caselle quasi quadrate: quello che avanza dell'immagine si rifila ai lati
    h, w = immagine.shape[:2]
    rapporto = float(np.clip(w * righe / (h * colonne), 0.88, 1.14))
    w1, h1 = min(w, round(h * rapporto * colonne / righe)), min(h, round(w * righe / (rapporto * colonne)))
    immagine = immagine[(h - h1) // 2:(h + h1) // 2, (w - w1) // 2:(w + w1) // 2]
    t = taglia(righe, colonne, rapporto, rng)
    n = righe * colonne
    casella = rng.permutation(n)

    # quante file di pezzi conviene fare perché il tavolo abbia la forma delle foto messe insieme
    cx, cy = _campo(foto, sormonto, dimensioni)
    per_fila = min(range(1, n + 1), key=lambda c: max((c * passo + 2 * ORLO) / cx, (-(-n // c) * passo + 2 * ORLO) / cy))
    finto = Finto(cartella, t, casella, *sparpaglia([t.contorni[c] - t.centri[c] for c in casella], per_fila, passo, rng))
    telefoni, interi = _telefoni(finto, foto, dimensioni, sormonto, focale, inclinazione, rng)

    tw, th = per_fila * passo + 6 * ORLO, -(-n // per_fila) * passo + 6 * ORLO
    densita = max(tel.densita(tel.riporta(tel.mezzo)) for tel in telefoni)
    piano = _piano(tavolo, tw, th, min(densita, float(np.sqrt(1.1e8 / (tw * th)))), np.random.default_rng(semi[1]))
    luce = _luce(tw - 6 * ORLO, th - 6 * ORLO, lampada, rng)
    stampa = _stampa(immagine, t, 1.1 * densita, np.random.default_rng(semi[2]))
    finto.studio = Studio(piano, luce, stampa, stampa.shape[1] / t.larghezza)
    finto.foto = _fotografa(finto, telefoni, interi, focale, qualita, insieme, semi[3])
    im, finto.angoli = scatola(immagine, seme)
    finto.figura = cartella / "scatola.jpg"
    Image.fromarray(im[..., ::-1]).save(finto.figura, quality=92)
    (cartella / "verita.json").write_text(json.dumps(finto.verita()), encoding="utf-8")
    return finto


def mucchio(finto: Finto, quali: list[int], cartella: Path | str, dimensioni: tuple[int, int] = (1500, 2000),
            focale: float = 26, inclinazione: float = 9.0, passo: float = 42.0, seme: int = 0, qualita: int = 93) -> Finto:
    """Alcuni pezzi ripresi in mano, posati altrove girati come capita, e fotografati tutti in una foto.

    È la domanda «che pezzo è?». Nel risultato i pezzi si contano nell'ordine di `quali`.
    """
    cartella = Path(cartella)
    cartella.mkdir(parents=True, exist_ok=True)
    semi = np.random.SeedSequence([seme, 1]).spawn(2)
    rng = np.random.default_rng(semi[0])
    t, casella = finto.taglio, finto.casella[quali]
    per_fila = max(1, round(np.sqrt(len(quali) * dimensioni[0] / dimensioni[1])))
    xy, ang = sparpaglia([t.contorni[c] - t.centri[c] for c in casella], per_fila, passo, rng)
    nuovo = Finto(cartella, t, casella, xy, ang, studio=finto.studio)
    telefoni, interi = _telefoni(nuovo, (1, 1), dimensioni, 0.0, focale, inclinazione, rng)
    nuovo.foto = _fotografa(nuovo, telefoni, interi, focale, qualita, 1, semi[1])
    return nuovo


def _campo(foto: tuple[int, int], sormonto: float, dimensioni: tuple[int, int]) -> tuple[float, float]:
    """Quanto coprono in tutto le foto, se ognuna è larga 1."""
    return (foto[0] - (foto[0] - 1) * sormonto, (foto[1] - (foto[1] - 1) * sormonto) * dimensioni[1] / dimensioni[0])


def _telefoni(finto: Finto, foto: tuple[int, int], dimensioni: tuple[int, int], sormonto: float, focale: float,
              inclinazione: float, rng: np.random.Generator) -> tuple[list[Telefono], np.ndarray]:
    """Da dove si scatta. La mano trema: si riprova finché ogni pezzo sta intero in almeno una foto.

    Restituisce anche (foto, pezzi) con chi si vede intero.
    """
    nx, ny = foto
    cx, cy = _campo(foto, sormonto, dimensioni)
    f = focale / 43.27 * float(np.hypot(*dimensioni))
    sagome = [finto.sul_tavolo(k) for k in range(len(finto.casella))]
    a, b = np.min([s.min(0) for s in sagome], 0), np.max([s.max(0) for s in sagome], 0)
    inquadra = float(((b - a + 2 * ORLO) / (cx, cy)).max()) * 1.02
    for _ in range(40):
        telefoni = []
        for j in range(ny):
            for i in range(nx):
                passo = inquadra * (1 - sormonto) * np.array([1, dimensioni[1] / dimensioni[0]])
                mira = (a + b) / 2 + (np.array([i, j]) - (np.array(foto) - 1) / 2) * passo + rng.normal(0, 0.012, 2) * inquadra
                telefoni.append(_punta(mira, inquadra * rng.uniform(0.985, 1.03), dimensioni, f,
                                       rng.uniform(-1, 1, 3) * inclinazione))
        interi = np.array([[_dentro(tel.proietta(s, 0.0), tel) and _dentro(tel.proietta(s), tel) for s in sagome]
                           for tel in telefoni])
        if interi.any(0).all():
            return telefoni, interi
        inquadra *= 1.006
    raise ValueError("Non tutti i pezzi entrano nelle foto: servono più foto o più sormonto.")


def _fotografa(finto: Finto, telefoni: list[Telefono], interi: np.ndarray, focale: float, qualita: int, insieme: int,
               seme: np.random.SeedSequence) -> list[Foto]:
    sagome = [finto.sul_tavolo(k) for k in range(len(finto.casella))]

    def una(lavoro):
        k, tel, seme_foto = lavoro
        im = _scatta(finto, tel, np.random.default_rng(seme_foto))
        pil = Image.fromarray(im[..., ::-1])
        exif = pil.getexif()
        exif[0x010F], exif[0x0110] = "Incastro", "Telefono finto"
        scatto = exif.get_ifd(0x8769)
        scatto[0xA405] = round(focale)
        scatto[0x9003] = f"2026:12:28 18:{k // 60:02d}:{k % 60:02d}"
        file = finto.cartella / f"foto_{k + 1:02d}.jpg"
        pil.save(file, quality=qualita, exif=exif)
        fuori = (tel.larghezza, tel.altezza)
        visti = np.array([((s := tel.proietta(c)) > 0).all(1).any() and (s < fuori).all(1).any() for c in sagome])
        return Foto(file, tel, tel.proietta(np.array([c.mean(0) for c in sagome])), interi[k], visti)

    with ThreadPoolExecutor(insieme) as ex:
        return list(ex.map(una, [(k, tel, s) for k, (tel, s) in enumerate(
            zip(telefoni, seme.spawn(len(telefoni)), strict=True))]))


def _dentro(p: np.ndarray, tel: Telefono, margine: float = 10) -> bool:
    return bool((p > margine).all() and (p < (tel.larghezza - margine, tel.altezza - margine)).all())


def _stampa(immagine: np.ndarray, t: Taglio, densita: float, rng: np.random.Generator) -> np.ndarray:
    """La figura stampata e incollata sul cartone: colori meno accesi della scatola e trama della carta."""
    w, h = round(t.larghezza * densita), round(t.altezza * densita)
    im = cv2.resize(immagine, (w, h), interpolation=cv2.INTER_AREA if w < immagine.shape[1] else cv2.INTER_CUBIC)
    im = cv2.addWeighted(im, 0.90, cv2.cvtColor(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR), 0.06, 9)
    x, y = np.arange(w) / densita, np.arange(h) / densita
    trama = np.add.outer(np.sin(2 * np.pi * y / 0.62), np.sin(2 * np.pi * x / 0.58)).astype(np.float32) * 1.1
    trama += cv2.GaussianBlur(rng.standard_normal((h, w), dtype=np.float32), (0, 0), 0.8) * 3.2
    return cv2.multiply(im, cv2.merge([np.clip(200 + trama, 0, 255).astype(np.uint8)] * 3), scale=1 / 200)


def main() -> None:
    ap = argparse.ArgumentParser(description="Prepara un puzzle finto: foto dei pezzi, scatola, risposta giusta.")
    ap.add_argument("immagine", help="la figura del puzzle, oppure - per un disegno inventato")
    ap.add_argument("cartella")
    ap.add_argument("--righe", type=int, default=28)
    ap.add_argument("--colonne", type=int, default=36)
    ap.add_argument("--foto", default="4x3")
    ap.add_argument("--dimensioni", default="4032x3024")
    ap.add_argument("--tavolo", default="noce", choices=list(TAVOLI))
    ap.add_argument("--focale", type=float, default=26)
    ap.add_argument("--sormonto", type=float, default=0.34)
    ap.add_argument("--seme", type=int, default=0)
    a = ap.parse_args()
    inizio = time.time()
    im = None if a.immagine == "-" else cv2.imdecode(np.fromfile(a.immagine, np.uint8), cv2.IMREAD_COLOR)
    if im is None and a.immagine != "-":
        ap.error(f"non riesco ad aprire {a.immagine}")
    f = genera(a.cartella, im, a.righe, a.colonne, tuple(map(int, a.foto.split("x"))),
               tuple(map(int, a.dimensioni.split("x"))), a.tavolo, a.sormonto, a.focale, seme=a.seme)
    px = np.median([t.telefono.densita(f.centro.mean(0)) for t in f.foto]) * LATO
    print(f"{len(f.casella)} pezzi in {len(f.foto)} foto, {px:.0f} punti a casella, {time.time() - inizio:.1f} s")


if __name__ == "__main__":
    main()

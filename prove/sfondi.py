"""Piani d'appoggio finti ma difficili: legni venati, panni, carta, laminati, tovaglie, pavimenti.

Uno sfondo troppo facile non insegna niente: qui ci sono le cose che ingannano davvero, cioè venature larghe
come una sporgenza, pieghe, pelucchi, grani di pietra, riquadri, riflessi con il bordo netto.
Ogni funzione prende larghezza e altezza in millimetri e restituisce (immagine BGR float32, pixel per millimetro).
"""

from __future__ import annotations

import cv2
import numpy as np

Q = 6       # pixel per millimetro


def macchie(forma: tuple[int, int], alto: float, largo: float, rng) -> np.ndarray:
    """Rumore morbido con macchie di circa `alto` x `largo` millimetri: media 0, scarto 1."""
    h, w = forma
    n = (int(h / max(alto * Q, 1)) + 4, int(w / max(largo * Q, 1)) + 4)
    g = cv2.resize(rng.standard_normal(n).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    return g / max(float(g.std()), 1e-6)


def _peli(img: np.ndarray, quanti: int, lungo: tuple[float, float], toni: tuple[float, float], rng,
          spesso: int = 1) -> None:
    """Fili e pelucchi: archi sottili più chiari o più scuri del fondo."""
    h, w = img.shape[:2]
    velo = np.zeros((h, w), np.float32)
    for _ in range(quanti):
        a, L, curva = rng.uniform(0, 2 * np.pi), rng.uniform(*lungo) * Q, rng.normal(0, 0.9)
        t = np.linspace(0, 1, 14)
        dire = a + curva * t
        p = rng.uniform((0, 0), (w, h)) + np.cumsum(np.stack([np.cos(dire), np.sin(dire)], 1), 0) * L / 14
        cv2.polylines(velo, [np.round(p * 8).astype(np.int32)], False, float(rng.uniform(*toni)), spesso, cv2.LINE_AA, 3)
    img *= 1 + cv2.GaussianBlur(velo, (0, 0), 0.6)[..., None]


def legno(w, h, rng, chiaro=(150, 190, 214), scuro=(82, 122, 160), forza=1.0, tavola=(95, 170), pori=1.0,
          lucido=0.0):
    """Assi tagliate da un tronco: anelli ad arco, pori, nodi, fughe. `forza`: quanto staccano le venature."""
    n = (int(h * Q), int(w * Q))
    mescola, a = np.empty(n, np.float32), 0
    u = np.arange(n[1], dtype=np.float32)[None] / Q
    while a < n[0]:
        b = min(n[0], a + int(rng.uniform(*tavola) * Q))
        v = np.arange(b - a, dtype=np.float32)[:, None] / Q - (b - a) / Q / 2
        f = (b - a, n[1])
        onda = 5 * macchie(f, 45, 260, rng) + 0.8 * macchie(f, 9, 60, rng)
        nodo = np.zeros(f, np.float32)
        for _ in range(rng.poisson(0.5)):       # le vene girano attorno ai nodi
            r0, c = rng.uniform(4, 9), rng.uniform((0, v.min()), (w, v.max()))
            d = np.hypot((u - c[0]) * 0.45, v - c[1])
            onda += 2.2 * r0 * np.exp(-(d / (3 * r0)) ** 2) * np.sign(v - c[1] + 1e-3)
            nodo += np.exp(-(d / r0) ** 4) * (0.75 + 0.25 * np.cos(d * 4))
        fondo, storto = rng.uniform(6, 70), rng.uniform(0.02, 0.09) * rng.choice([-1, 1])
        r = np.sqrt((v - rng.uniform(-25, 25) + onda) ** 2 + (fondo + storto * (u - w / 2)) ** 2)
        fase = r / rng.uniform(3.2, 7.5) + 0.25 * macchie(f, 5, 90, rng)
        anello = (fase - np.floor(fase)) ** 2.2
        m = 0.30 + 0.62 * (cv2.GaussianBlur(anello, (0, 0), 1.2) - 0.31)
        m += 0.07 * macchie(f, 0.35, 45, rng) + 0.06 * macchie(f, 1.6, 170, rng) + 0.10 * rng.standard_normal()
        riga = macchie(f, 0.22, 5.5, rng) + 0.5 * (anello - 0.4)
        m += pori * 0.35 * np.clip(riga - 1.75, 0, 1)
        m = 0.42 + (m - 0.42) * forza + 0.55 * nodo
        bordo = np.minimum(np.arange(b - a), np.arange(b - a)[::-1])[:, None] / Q
        mescola[a:b] = m + 0.9 * np.exp(-(bordo / 0.35) ** 2)
        a = b
    mescola = np.clip(mescola, -0.12, 1.35)[..., None]
    img = np.array(chiaro, np.float32) * (1 - mescola) + np.array(scuro, np.float32) * mescola
    img *= 1 + 0.012 * rng.standard_normal(n).astype(np.float32)[..., None]
    return np.clip(img, 2, 255), Q


def panno(w, h, rng, base, pelo=1.0, pieghe=0.06, trama=0.0):
    """Stoffa: pelo, pelucchi, pieghe con un lato in luce e uno in ombra."""
    n = (int(h * Q), int(w * Q))
    g = pelo * (0.045 * cv2.GaussianBlur(rng.standard_normal(n).astype(np.float32), (0, 0), 0.8) / 0.35
                + 0.022 * macchie(n, 1.1, 1.1, rng) + 0.022 * macchie(n, 9, 9, rng)) + 0.03 * macchie(n, 70, 70, rng)
    yy, xx = np.mgrid[0:n[0], 0:n[1]].astype(np.float32) / Q
    if trama:
        g += trama * (np.sin(xx * 2 * np.pi / 1.1) * np.sin(yy * 2 * np.pi / 1.1))
    for _ in range(int(pieghe > 0) * 6):
        t, largo = rng.uniform(0, np.pi), rng.uniform(4, 13)
        d = (xx - rng.uniform(0, w)) * np.sin(t) - (yy - rng.uniform(0, h)) * np.cos(t)
        d += 6 * np.sin((xx * np.cos(t) + yy * np.sin(t)) / rng.uniform(40, 110) + rng.uniform(0, 6))
        g += pieghe * rng.uniform(0.5, 1.4) * -1.65 * (d / largo) * np.exp(-0.5 * (d / largo) ** 2)
    img = np.array(base, np.float32) * (1 + g[..., None])
    _peli(img, int(w * h / 100 * 0.6 * pelo), (3, 14), (-0.16, 0.30), rng)
    return np.clip(img, 1, 255), Q


def carta(w, h, rng, base=(219, 226, 229), foglio=None):
    """Foglio bianco, liscio, con una piega appena visibile. `foglio`: (larghezza, altezza) in mm, sotto c'è legno."""
    n = (int(h * Q), int(w * Q))
    g = 0.005 * rng.standard_normal(n).astype(np.float32) + 0.006 * macchie(n, 4, 4, rng) + 0.012 * macchie(n, 60, 60, rng)
    x = np.arange(n[1], dtype=np.float32)[None] / Q - w * rng.uniform(0.35, 0.65)
    g = g - 0.045 * (x / 1.2) * np.exp(-0.5 * (x / 1.2) ** 2)
    img = np.array(base, np.float32) * (1 + g[..., None])
    if foglio:
        sotto, _ = legno(w, h, rng)
        a = np.array([w - foglio[0], h - foglio[1]]) / 2 + rng.uniform(-12, 12, 2)
        q = np.array([[0, 0], [foglio[0], 0], [foglio[0], foglio[1]], [0, foglio[1]]]) + a
        t = np.radians(rng.uniform(-3, 3))
        c = q.mean(0)
        q = (q - c) @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]]) + c
        m = np.zeros(n, np.float32)
        cv2.fillPoly(m, [np.round(q * Q * 8).astype(np.int32)], 1.0, cv2.LINE_AA, 3)
        ombra = cv2.GaussianBlur(np.roll(m, (5, 4), (0, 1)), (0, 0), 3)
        sotto *= 1 - 0.35 * ombra[..., None]
        img = img * m[..., None] + sotto * (1 - m[..., None])
    return np.clip(img, 1, 255), Q


def nero(w, h, rng, base=(31, 30, 30), polvere=1.0):
    """Piano nero opaco: si vedono la polvere, i pelucchi e gli aloni dello straccio."""
    n = (int(h * Q), int(w * Q))
    t = rng.uniform(0, np.pi)
    yy, xx = np.mgrid[0:n[0], 0:n[1]].astype(np.float32) / Q
    g = 0.03 * rng.standard_normal(n).astype(np.float32) + 0.05 * macchie(n, 80, 80, rng) + 0.03 * macchie(n, 3, 3, rng)
    g += 0.04 * np.sin((xx * np.sin(t) - yy * np.cos(t)) / 9 + 1.5 * macchie(n, 60, 60, rng)) * (macchie(n, 90, 90, rng) > 0.3)
    img = np.array(base, np.float32) * (1 + g[..., None])
    p = np.zeros(n, np.float32)
    k = int(w * h / 100 * 1.6 * polvere)
    p[rng.integers(0, n[0], k), rng.integers(0, n[1], k)] = rng.uniform(40, 330, k)
    img += cv2.GaussianBlur(p, (0, 0), 0.75)[..., None]
    _peli(img, int(w * h / 100 * 0.10 * polvere), (4, 22), (0.4, 1.7), rng)
    return np.clip(img, 1, 255), Q


def pietra(w, h, rng, base=(151, 153, 154), grani=0.0):
    """Grigio da cucina. `grani` = 0: laminato quasi liscio; 1: granito con grani neri, bianchi e rosati."""
    n = (int(h * Q), int(w * Q))
    g = 0.030 * macchie(n, 30, 30, rng) + 0.018 * macchie(n, 5, 5, rng) + 0.022 * rng.standard_normal(n).astype(np.float32)
    img = np.array(base, np.float32) * (1 + g[..., None])
    if grani:
        fino = 0.75 * macchie(n, 1.1, 1.1, rng) + 0.65 * macchie(n, 2.6, 2.6, rng)
        altro = 0.8 * macchie(n, 1.3, 1.3, rng) + 0.6 * macchie(n, 3.5, 3.5, rng)
        for campo, soglia, colore in ((fino, 0.95, (52, 50, 52)), (-fino, 1.0, (214, 219, 221)), (altro, 1.25, (118, 136, 171)),
                                      (-altro, 1.4, (92, 94, 98))):
            m = np.clip((campo - soglia) * 6, 0, 1)[..., None] * grani
            img = img * (1 - m) + np.array(colore, np.float32) * m
    return np.clip(img, 1, 255), Q


def tovaglia(w, h, rng, disegno="quadretti", base=(222, 226, 228), forza=1.0):
    """Tovaglia chiara a fantasia leggera: quadretti azzurri oppure fiorellini a tinte tenui."""
    img, _ = panno(w, h, rng, base, pelo=0.35, pieghe=0.035, trama=0.02)
    n = img.shape[:2]
    yy, xx = np.mgrid[0:n[0], 0:n[1]].astype(np.float32) / Q
    t = np.radians(rng.uniform(-8, 8))
    x, y = xx * np.cos(t) + yy * np.sin(t), -xx * np.sin(t) + yy * np.cos(t)
    if disegno == "quadretti":
        p = 11.0
        a = np.clip(np.sin(x * np.pi / p) * 6, 0, 1) + np.clip(np.sin(y * np.pi / p) * 6, 0, 1)
        img *= 1 - forza * a[..., None] * np.array([0.045, 0.12, 0.17], np.float32)
        return np.clip(img, 1, 255), Q
    p = 46.0
    riga = np.floor(y / p)
    cx = np.floor(x / p + 0.5 * (riga % 2))
    dx, dy = x - (cx + 0.5 - 0.5 * (riga % 2)) * p, y - (riga + 0.5) * p
    r, giro = np.hypot(dx, dy), np.arctan2(dy, dx)
    petalo = np.clip((9.0 * (0.72 + 0.28 * np.cos(5 * giro + cx)) - r) * 1.2, 0, 1)
    cuore = np.clip((2.8 - r) * 1.5, 0, 1)
    foglia = np.clip((1 - ((np.abs(dx) - 13) / 5.0) ** 2 - ((dy - 0.35 * np.abs(dx)) / 1.9) ** 2) * 2, 0, 1)
    tinte = np.where((cx % 2 == 0)[..., None], np.array([0.20, 0.30, 0.05], np.float32), np.array([0.05, 0.16, 0.26], np.float32))
    img *= 1 - forza * petalo[..., None] * tinte
    img *= 1 - forza * foglia[..., None] * np.array([0.24, 0.07, 0.24], np.float32)
    img *= 1 - forza * cuore[..., None] * np.array([0.42, 0.10, 0.02], np.float32)
    return np.clip(img, 1, 255), Q


SFONDI = {
    "legno-chiaro": legno,
    "legno-venato": lambda w, h, r: legno(w, h, r, (66, 92, 122), (19, 26, 38), 1.25),
    "wenge": lambda w, h, r: legno(w, h, r, (74, 96, 118), (24, 28, 36), 1.5, tavola=(600, 800), pori=1.6),
    "panno-verde2": lambda w, h, r: panno(w, h, r, (74, 118, 44)),
    "panno-blu": lambda w, h, r: panno(w, h, r, (128, 78, 40)),
    "carta": carta,
    "foglio": lambda w, h, r: carta(w, h, r, foglio=(420, 297)),
    "nero-opaco": nero,
    "nero-lucido": lambda w, h, r: nero(w, h, r, (17, 16, 16), 0.5),
    "nero-legno": lambda w, h, r: legno(w, h, r, (36, 36, 38), (13, 13, 14), 0.8, tavola=(600, 800), pori=2.0),
    "grigio": pietra,
    "granito": lambda w, h, r: pietra(w, h, r, grani=1.0),
    "quadretti": tovaglia,
    "fiori": lambda w, h, r: tovaglia(w, h, r, "fiori"),
    "beige": lambda w, h, r: panno(w, h, r, (168, 193, 208), pelo=0.25, pieghe=0.0),
    "parquet": lambda w, h, r: legno(w, h, r, (112, 158, 190), (62, 98, 134), 1.0, tavola=(60, 80)),
    "tappeto": lambda w, h, r: panno(w, h, r, (104, 100, 98), pelo=3.0, pieghe=0.0, trama=0.12),
}


# --- cose appoggiate sul tavolo o che entrano nella foto ---------------------------------------

def finestra(H0: np.ndarray, forma: tuple[int, int], rng, tavolo: tuple[float, float]) -> np.ndarray:
    """Il riflesso di una finestra e di una lampada su un piano lucido: luce che si somma, col bordo netto."""
    h, w = forma
    out = np.zeros((h, w, 3), np.float32)
    c = np.array([tavolo[0] * rng.uniform(0.2, 0.45), tavolo[1] * rng.uniform(0.3, 0.7)])
    lati, t = np.array([rng.uniform(70, 110), rng.uniform(110, 170)]), rng.uniform(-0.5, 0.5)
    R = np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]])
    m = np.zeros((h, w), np.float32)
    for ix in (0, 1):
        for iy in (0, 1, 2):                    # sei vetri divisi dai listelli
            q = np.array([[ix, iy], [ix + 0.94, iy], [ix + 0.94, iy + 0.95], [ix, iy + 0.95]]) / (2, 3) * lati - lati / 2
            p = np.c_[q @ R + c, np.ones(4)] @ H0.T
            cv2.fillPoly(m, [np.round(p[:, :2] / p[:, 2:] * 8).astype(np.int32)], 1.0, cv2.LINE_AA, 3)
    out += cv2.GaussianBlur(m, (0, 0), 5)[..., None] * np.array([118, 104, 92], np.float32)
    lampada = np.array([tavolo[0] * rng.uniform(0.6, 0.8), tavolo[1] * rng.uniform(0.2, 0.8), 1]) @ H0.T
    yy, xx = np.mgrid[0:h:8, 0:w:8].astype(np.float32)
    s = abs(np.linalg.det(H0[:2, :2])) ** 0.5 / lampada[2]
    d = np.hypot(xx - lampada[0] / lampada[2], yy - lampada[1] / lampada[2]) / s
    alone = 190 / (1 + (d / 15) ** 4) + 34 * np.exp(-(d / 75) ** 2)
    out += cv2.resize(alone.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)[..., None] * np.array([0.72, 0.9, 1.0], np.float32)
    return out


def briciole(quante: int, tavolo: tuple[float, float], rng) -> list[tuple[np.ndarray, tuple]]:
    """Pezzetti di cartone, briciole di pane, granelli: poligoni irregolari in millimetri col loro colore."""
    fuori = []
    for _ in range(quante):
        r = min(np.exp(rng.normal(-0.2, 0.6)), 3.2)
        t = np.sort(rng.uniform(0, 2 * np.pi, 9))
        p = np.stack([np.cos(t), np.sin(t)], 1) * r * rng.uniform(0.55, 1.1, (9, 1)) * (1, rng.uniform(0.5, 1))
        tinta = np.array([(120, 172, 208), (150, 158, 160), (176, 150, 120), (225, 228, 230), (60, 84, 120)][rng.integers(5)])
        fuori.append((p + rng.uniform((0, 0), tavolo), tuple(tinta * rng.uniform(0.8, 1.1))))
    return fuori


def dito(punta: np.ndarray, verso: float, lungo: float = 140, largo: float = 16.5) -> np.ndarray:
    """Sagoma di un dito in millimetri: `punta` e direzione da cui entra."""
    r = largo / 2
    t = np.linspace(-np.pi / 2, np.pi / 2, 24)
    capo = np.stack([-r * 1.15 * np.cos(t), r * np.sin(t)], 1)
    fianco = np.array([[25, r * 1.04], [45, r * 1.16], [lungo, r * 1.22], [lungo, -r * 1.22], [45, -r * 1.16], [25, -r * 1.04]])
    p = np.vstack([capo, fianco])
    R = np.array([[np.cos(verso), np.sin(verso)], [-np.sin(verso), np.cos(verso)]])
    return p @ R + punta

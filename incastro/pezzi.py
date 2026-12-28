"""Trova i pezzi in una foto del tavolo e ne segue il bordo con precisione sotto il pixel.

Il tavolo si impara dalla foto stessa: è il colore più diffuso, cambia piano con la luce e può avere
venature. Un punto è "pezzo" se si allontana da come il tavolo appare lì intorno. Le ombre hanno lo
stesso colore del tavolo, solo più scuro: per questo si lavora sui logaritmi dei colori, dove un'ombra
è uno spostamento lungo una sola direzione e si può perdonare.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy import ndimage

from .forma import _liscia, _normali, area, ricampiona

LAVORO = 1400       # lato lungo della copia ridotta su cui si cercano i pezzi
OMBRA = 0.55        # quanto può scurire un'ombra (logaritmo)


@dataclass
class Trovato:
    """Un pezzo in una foto, nelle coordinate della foto."""
    contorno: np.ndarray            # (M, 2) bordo della sagoma, senso orario
    centro: np.ndarray              # (2,)
    area: float
    bordo_foto: bool = False        # tagliato dal bordo della foto
    attaccato: bool = False         # separato a forza da un vicino che lo toccava
    nitidezza: float = 0.0
    contrasto: float = 0.0          # stacco medio dal tavolo lungo il bordo


@dataclass
class Tavolo:
    """Com'è fatto il tavolo: media e variazioni locali del colore, nella copia ridotta."""
    media: np.ndarray               # (h, w, 3)
    inversa: np.ndarray             # (h, w, 3, 3) inversa della covarianza
    scala: float                    # copia ridotta = foto * scala
    quota: float = 0.0              # parte della foto occupata dal tavolo
    avvisi: list[str] = field(default_factory=list)


def spazio_colore(bgr: np.ndarray) -> np.ndarray:
    """(luminosità, rosso-verde, blu-verde) in logaritmi: un'ombra sposta solo la prima."""
    l = np.log(bgr.astype(np.float32) + 10.0)
    b, g, r = l[..., 0], l[..., 1], l[..., 2]
    return np.stack([(b + g + r) / 3, r - g, b - g], -1)


def _colore_dominante(x: np.ndarray) -> np.ndarray:
    """Maschera dei punti che appartengono alla nuvola di colore più affollata."""
    passo = np.array([0.07, 0.035, 0.035], np.float32)
    q = np.floor((x - x.reshape(-1, 3).min(0)) / passo).astype(int)
    dim = q.reshape(-1, 3).max(0) + 1
    piatto = np.ravel_multi_index(q.reshape(-1, 3).T, dim)
    h = np.bincount(piatto, minlength=int(np.prod(dim))).reshape(dim).astype(np.float32)
    h = ndimage.gaussian_filter(h, 0.9)
    picco = np.unravel_index(int(h.argmax()), h.shape)
    for soglia in (0.03, 0.06, 0.12, 0.2):
        gruppi, _ = ndimage.label(h > soglia * h.max())
        m = (gruppi == gruppi[picco]).ravel()[piatto].reshape(x.shape[:2])
        if m.mean() < 0.93:
            break
    return m


def _momenti(x: np.ndarray, m: np.ndarray, sigma: float) -> tuple[np.ndarray, np.ndarray]:
    """Media e covarianza dei colori del tavolo attorno a ogni punto."""
    rid = max(1, int(sigma / 6))
    h, w = m.shape
    d = (max(w // rid, 2), max(h // rid, 2))
    p = cv2.resize(m.astype(np.float32), d, interpolation=cv2.INTER_AREA)
    s = sigma / rid

    def sfuma(v):
        v = cv2.resize(v * m, d, interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(v, (0, 0), s) + 1e-3 * cv2.GaussianBlur(v, (0, 0), 5 * s)

    peso = cv2.GaussianBlur(p, (0, 0), s) + 1e-3 * cv2.GaussianBlur(p, (0, 0), 5 * s) + 1e-9
    media = np.stack([sfuma(x[..., i]) / peso for i in range(3)], -1)
    cov = np.empty((*media.shape[:2], 3, 3), np.float32)
    for i in range(3):
        for j in range(i, 3):
            cov[..., i, j] = cov[..., j, i] = sfuma(x[..., i] * x[..., j]) / peso - media[..., i] * media[..., j]
    return media, cov


def _distanza(x: np.ndarray, media: np.ndarray, inversa: np.ndarray, ombra: float = OMBRA) -> np.ndarray:
    """Quante "deviazioni" separano ogni punto dal tavolo, perdonando le ombre."""
    d = x - media
    if ombra:
        # un'ombra vale -t sulla luminosità, con 0 <= t <= ombra: si sceglie la t che avvicina di più
        a = inversa[..., 0, 0]
        b = inversa[..., 0, 1] * d[..., 1] + inversa[..., 0, 2] * d[..., 2]
        t = np.clip(-(d[..., 0] + b / np.maximum(a, 1e-6)), 0, ombra)
        d = d.copy()
        d[..., 0] += t
        extra = (t / ombra) ** 2 * 1.5
    else:
        extra = 0.0
    q = np.einsum("...i,...ij,...j->...", d, inversa, d)
    return np.sqrt(np.maximum(q, 0) + extra)


def impara_tavolo(bgr: np.ndarray) -> tuple[Tavolo, np.ndarray, np.ndarray]:
    """Restituisce il modello del tavolo, la copia ridotta nello spazio dei colori e la distanza."""
    h, w = bgr.shape[:2]
    scala = min(1.0, LAVORO / max(h, w))
    piccola = cv2.resize(bgr, None, fx=scala, fy=scala, interpolation=cv2.INTER_AREA) if scala < 1 else bgr
    x = spazio_colore(cv2.GaussianBlur(piccola, (0, 0), 0.8))
    m = _colore_dominante(x)
    m = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    sigma = LAVORO / 22
    piano = np.diag(np.array([0.035, 0.022, 0.022], np.float32) ** 2)
    for giro in range(5):
        media, cov = _momenti(x, m, sigma)
        inversa = np.linalg.inv(cov + piano)
        media = cv2.resize(media, x.shape[1::-1], interpolation=cv2.INTER_LINEAR)
        inversa = cv2.resize(inversa.reshape(*inversa.shape[:2], 9), x.shape[1::-1],
                             interpolation=cv2.INTER_LINEAR).reshape(*x.shape[:2], 3, 3)
        d = _distanza(x, media, inversa, ombra=0.0 if giro < 4 else OMBRA)
        if giro < 4:
            m = cv2.GaussianBlur(d, (0, 0), 1.0) < (3.2, 3.0, 2.8, 2.8)[giro]
    return Tavolo(media, inversa, scala, float(m.mean())), x, d


def _separa(m: np.ndarray, tipica: float) -> list[tuple[np.ndarray, bool]]:
    """Divide una macchia fatta di più pezzi che si toccano.

    Fra due pezzi c'è una strozzatura: due punti del bordo vicini fra loro ma lontani lungo il
    contorno, che lasciano da ogni parte un numero circa intero di pezzi.
    """
    quanti = m.sum() / tipica
    if quanti < 1.55:
        return [(m, False)]
    cont, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cont, key=cv2.contourArea)[:, 0, :].astype(np.float64)
    lato = np.sqrt(tipica)
    n = int(np.clip(np.hypot(*np.diff(c, axis=0).T).sum() / lato * 28, 60, 900))
    c = ricampiona(c, n, chiuso=True)
    if area(c) < 0:
        c = c[::-1]
    croce = 0.5 * (c[:, 0] * np.roll(c[:, 1], -1) - c[:, 1] * np.roll(c[:, 0], -1))
    cum = np.concatenate([[0], np.cumsum(croce)])
    i, j = np.triu_indices(n, 6)
    corda = np.hypot(c[i, 0] - c[j, 0], c[i, 1] - c[j, 1]) / lato
    vicini = corda < 0.75
    i, j, corda = i[vicini], j[vicini], corda[vicini]
    if not len(i):
        return [(m, True)]
    a = (cum[j] - cum[i] + 0.5 * (c[j, 0] * c[i, 1] - c[j, 1] * c[i, 0])) / tipica
    resto = cum[-1] / tipica - a
    ka, kb = np.maximum(np.round(a), 1), np.maximum(np.round(resto), 1)
    voto = corda + 1.6 * np.abs(a / ka - 1) + 1.6 * np.abs(resto / kb - 1)
    k = int(voto.argmin())
    if voto[k] > 1.3 or min(a[k], resto[k]) < 0.5:
        return [(m, True)]
    parte = np.zeros(m.shape, np.uint8)
    cv2.fillPoly(parte, [np.round(c[i[k]:j[k] + 1]).astype(np.int32)], 1)
    parte = (parte > 0) & m
    altra = m & ~parte
    out = []
    for x in (parte, altra):
        g, q = ndimage.label(x)
        if q > 1:
            x = g == 1 + int(np.argmax(np.bincount(g.ravel())[1:]))
        out += [(y, True) for y, _ in _separa(x, tipica)]
    return out


def _segui_bordo(bgr: np.ndarray, c: np.ndarray, raggio: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Sposta ogni punto del contorno dove il colore passa a metà fra dentro e fuori.

    Restituisce (contorno, stacco fra i due colori, ripidità del passaggio).
    """
    n = _normali(c)
    passi = np.arange(-raggio - 3, raggio + 3.01, 0.5, np.float32)
    mx = (c[:, 0, None] + n[:, 0, None] * passi).astype(np.float32)
    my = (c[:, 1, None] + n[:, 1, None] * passi).astype(np.float32)
    v = cv2.remap(bgr, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    v = np.log(v + 10.0)
    # medie lungo il bordo: tolgono il rumore senza spostarlo
    v = ndimage.gaussian_filter1d(v, 1.5, axis=0, mode="wrap")
    dentro = v[:, passi < -raggio + 0.1].mean(1)
    fuori = v[:, passi > raggio - 0.1].mean(1)
    asse = dentro - fuori
    stacco = np.sqrt((asse ** 2).sum(-1))
    q = ((v - fuori[:, None]) * asse[:, None]).sum(-1) / np.maximum(stacco ** 2, 1e-4)[:, None]
    # passaggio per 0,5 più vicino al punto di partenza
    sopra = q >= 0.5
    cambio = sopra[:, :-1] & ~sopra[:, 1:]
    pos = passi[:-1] + 0.5 * (q[:, :-1] - 0.5) / np.maximum(q[:, :-1] - q[:, 1:], 1e-6)
    lontano = np.where(cambio, np.abs(pos), 1e9)
    k = lontano.argmin(1)
    i = np.arange(len(c))
    buono = (lontano[i, k] < raggio) & (stacco > 0.05)
    sposta = np.where(buono, pos[i, k], 0.0)
    pesi = np.where(buono, np.minimum(stacco, 0.6), 1e-3)
    # si scartano i salti isolati, poi una media corta lungo il bordo
    mediana = ndimage.median_filter(sposta, 9, mode="wrap")
    fuori_riga = np.abs(sposta - mediana) > 1.0
    pesi[fuori_riga] = 1e-3
    num, den = _liscia((sposta * pesi)[:, None], 1.2), _liscia(pesi[:, None], 1.2)
    ripido = np.abs(np.diff(q, axis=1)).max(1) * 2
    return c + n * (num / np.maximum(den, 1e-6)), stacco, np.where(buono, ripido, 0)


def trova(bgr: np.ndarray, misura_px: float | None = None) -> tuple[list[Trovato], Tavolo]:
    """Tutti i pezzi di una foto. `misura_px`: lato tipico di un pezzo, se già noto da altre foto."""
    tav, x, d = impara_tavolo(bgr)
    h, w = d.shape
    ds = cv2.GaussianBlur(d, (0, 0), 0.9)
    forte, debole = ds > 4.2, ds > 2.9
    gruppi, n = ndimage.label(debole, np.ones((3, 3)))
    if n == 0:
        return [], tav
    ha_forte = np.zeros(n + 1, bool)
    ha_forte[np.unique(gruppi[forte])] = True
    ha_forte[0] = False
    m = ha_forte[gruppi]
    m = ndimage.binary_fill_holes(m)
    # le aperture sul bordo della foto non si chiudono da sole: niente riempimento lì
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) > 0
    gruppi, n = ndimage.label(m)
    if n == 0:
        return [], tav
    aree = np.bincount(gruppi.ravel())[1:]
    scatole = ndimage.find_objects(gruppi)
    if misura_px:
        tipica = (misura_px * tav.scala) ** 2
    else:
        tipica = _area_tipica(aree, scatole, (h, w))
    trovati: list[Trovato] = []
    for k in range(n):
        if aree[k] < 0.35 * tipica:
            continue
        sy, sx = scatole[k]
        y0, x0 = max(sy.start - 3, 0), max(sx.start - 3, 0)
        y1, x1 = min(sy.stop + 3, h), min(sx.stop + 3, w)
        locale = gruppi[y0:y1, x0:x1] == k + 1
        tocca = sy.start <= 1 or sx.start <= 1 or sy.stop >= h - 1 or sx.stop >= w - 1
        parti = _separa(locale, tipica) if aree[k] > 1.55 * tipica else [(locale, False)]
        for parte, forzato in parti:
            a = float(parte.sum())
            if a < 0.35 * tipica:
                continue
            t = _rifinisci(bgr, parte, (x0, y0), tav.scala, np.sqrt(tipica) / tav.scala)
            if t is None:
                continue
            t.attaccato = forzato
            t.bordo_foto = tocca and _al_bordo(t.contorno, bgr.shape)
            trovati.append(t)
    return trovati, tav


def _al_bordo(c: np.ndarray, forma: tuple) -> bool:
    h, w = forma[:2]
    return bool(c[:, 0].min() < 4 or c[:, 1].min() < 4 or c[:, 0].max() > w - 5 or c[:, 1].max() > h - 5)


def _area_tipica(aree: np.ndarray, scatole: list, forma: tuple) -> float:
    """L'area del pezzo normale: la più frequente fra le macchie intere, ignorando briciole e grumi."""
    h, w = forma
    intere = np.array([a for a, (sy, sx) in zip(aree, scatole, strict=True)
                       if sy.start > 1 and sx.start > 1 and sy.stop < h - 1 and sx.stop < w - 1 and a > 60], float)
    if not len(intere):
        return float(np.median(aree))
    l = np.log(intere)
    # densità pesata con l'area: mille briciole contano meno di cento pezzi
    griglia = np.linspace(l.min(), l.max() + 1e-6, 200)
    dens = (np.exp(-0.5 * ((griglia[:, None] - l) / 0.13) ** 2) * intere ** 0.75).sum(1)
    centro = griglia[int(dens.argmax())]
    vicine = l[np.abs(l - centro) < 0.35]
    return float(np.exp(np.median(vicine)))


def _rifinisci(bgr: np.ndarray, m: np.ndarray, origine: tuple[int, int], scala: float, lato: float) -> Trovato | None:
    """Dal contorno grezzo della copia ridotta a quello preciso sulla foto intera."""
    cont, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cont:
        return None
    c = max(cont, key=cv2.contourArea)[:, 0, :].astype(np.float64)
    if len(c) < 20:
        return None
    if area(c) < 0:
        c = c[::-1]
    c = (c + np.array(origine) + 0.5) / scala - 0.5
    y0, x0 = np.maximum(np.floor(c.min(0)[::-1]).astype(int) - 24, 0)
    y1, x1 = np.minimum(np.ceil(c.max(0)[::-1]).astype(int) + 25, bgr.shape[:2])
    ritaglio = bgr[y0:y1, x0:x1]
    c -= (x0, y0)
    giro = float(np.hypot(*np.diff(np.vstack([c, c[:1]]), axis=0).T).sum())
    n = max(int(giro / 1.5), 60)
    largo = max(2.0, 1.6 / scala)
    c = _liscia(ricampiona(c, n, chiuso=True), max(1.0, 1.0 / scala / 1.5))
    stacco = ripido = None
    for raggio in (largo + 2, max(3.0, largo * 0.8), 3.0):
        c, stacco, ripido = _segui_bordo(ritaglio, c, int(np.ceil(raggio)))
        c = ricampiona(c, n, chiuso=True)
    a = area(c)
    if a < (0.3 * lato) ** 2:
        return None
    c = c + (x0, y0)
    return Trovato(c, c.mean(0), float(a), nitidezza=float(np.median(ripido)), contrasto=float(np.median(stacco)))

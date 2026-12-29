"""Trova i pezzi in una foto del tavolo e ne segue il bordo con precisione sotto il pixel.

Il tavolo si impara dalla foto stessa: è il colore più diffuso, cambia piano con la luce e può avere
venature. Un punto è "pezzo" se si allontana da come il tavolo appare lì intorno. Le ombre hanno lo
stesso colore del tavolo, solo più scuro: per questo si lavora sui logaritmi dei colori, dove un'ombra
è uno spostamento lungo una sola direzione e si può perdonare.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from scipy import ndimage

from .forma import _liscia, _normali, analizza, area, ricampiona, senza_cappi

LAVORO = 1400       # lato lungo della copia ridotta su cui si cercano i pezzi
OMBRA = 0.55        # quanto può scurire un'ombra (logaritmo)
GRADINO = 0.6       # stacco di colore oltre il quale un passaggio vale come tutti gli altri
ZONA = 0.20         # peso, per pixel, di "qui c'è tavolo" e "qui c'è cartone"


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
    media: np.ndarray               # (h, w, 3) a maglia larga
    inversa: np.ndarray             # (h, w, 3, 3) inversa della covarianza
    scala: float                    # copia ridotta = foto * scala
    maglia: tuple[float, float]     # foto -> maglia larga (fattori x, y)
    quota: float = 0.0              # parte della foto occupata dal tavolo
    cartone: np.ndarray | None = None   # colore del fianco dei pezzi (luminosità, rosso-verde, blu-verde)

    def qui(self, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Com'è il tavolo attorno a un punto della foto."""
        i = int(np.clip(xy[1] * self.maglia[1], 0, self.media.shape[0] - 1))
        j = int(np.clip(xy[0] * self.maglia[0], 0, self.media.shape[1] - 1))
        return self.media[i, j], self.inversa[i, j]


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
        media_l, cov = _momenti(x, m, sigma)
        inversa_l = np.linalg.inv(cov + piano)
        media = cv2.resize(media_l, x.shape[1::-1], interpolation=cv2.INTER_LINEAR)
        inversa = cv2.resize(inversa_l.reshape(*inversa_l.shape[:2], 9), x.shape[1::-1],
                             interpolation=cv2.INTER_LINEAR).reshape(*x.shape[:2], 3, 3)
        d = _distanza(x, media, inversa, ombra=0.0 if giro < 4 else OMBRA)
        if giro < 4:
            m = cv2.GaussianBlur(d, (0, 0), 1.0) < (3.2, 3.0, 2.8, 2.8)[giro]
    maglia = (media_l.shape[1] / w, media_l.shape[0] / h)
    return Tavolo(media_l, inversa_l, scala, maglia, float(m.mean())), x, d


def _apri_incavi(m: np.ndarray, d: np.ndarray, tipica: float) -> np.ndarray:
    """Riapre gli incavi col collo stretto, che ombra e sfocatura avevano chiuso facendone un buco.

    Un buco è un incavo se dentro c'è tavolo, è grande e tondo come una sporgenza e sta subito dietro il
    bordo. Gli altri sono stampa dello stesso colore del tavolo e restano pieni.
    """
    gruppi, n = ndimage.label(m & (d < 4.4))
    if n == 0:
        return m
    lato = np.sqrt(tipica)
    da_fuori = cv2.distanceTransform(np.pad(m, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1]
    m = m.copy()
    for k in range(1, n + 1):
        buco = gruppi == k
        quanto = buco.sum() / tipica
        if not 0.010 < quanto < 0.16 or np.median(d[buco]) > 3.2:
            continue
        grosso = cv2.distanceTransform(np.pad(buco, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1]
        collo = da_fuori[buco].min()
        if collo > 0.20 * lato or np.pi * grosso.max() ** 2 < 0.30 * buco.sum():
            continue
        # il collo è la via più corta verso fuori fra quelle che somigliano di più al tavolo
        q = np.argwhere(buco)[int(da_fuori[buco].argmin())]
        yy, xx = np.ogrid[:m.shape[0], :m.shape[1]]
        intorno = (yy - q[0]) ** 2 + (xx - q[1]) ** 2 < (collo + 0.10 * lato) ** 2
        for soglia in np.arange(3.0, 12.1, 0.5):
            via, _ = ndimage.label(((d < soglia) & intorno) | buco | ~m, np.ones((3, 3)))
            unito = via[q[0], q[1]]
            if (via[~m] == unito).any():
                break
        else:
            y, x = np.unravel_index(int(np.where(~m & intorno, (yy - q[0]) ** 2 + (xx - q[1]) ** 2, 1 << 30).argmin()), m.shape)
            riga = np.zeros(m.shape, np.uint8)
            cv2.line(riga, (int(q[1]), int(q[0])), (int(x), int(y)), 1, max(2, round(0.05 * lato)))
            m &= ~((riga > 0) | buco)
            continue
        m &= ~((via == unito) & (intorno | buco))
    return m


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
    voto = corda + 1.2 * np.abs(a / ka - 1) + 1.2 * np.abs(resto / kb - 1)
    voto[np.minimum(a, resto) < 0.5] = 9
    # fra i tagli possibili vince quello che lascia pezzi con quattro angoli convincenti: tagliare il
    # collo di una sporgenza costa poco come lunghezza, ma lascia un pezzo mal fatto
    scelti: list[int] = []
    for k in np.argsort(voto)[:4000]:
        if voto[k] > 1.4 or len(scelti) >= 14:
            break
        if all(max(abs(i[k] - i[t]), abs(j[k] - j[t])) > 5 for t in scelti):
            scelti.append(int(k))
    if not scelti:
        return [(m, True)]

    def bonta(p, superficie):
        if superficie > 1.55:
            return -1.0
        f = analizza(p)
        return -6.0 if f is None else float(np.log(max(f.qualita, 1e-3)))

    k = min(scelti, key=lambda k: voto[k] - 0.6 * bonta(c[i[k]:j[k] + 1], a[k])
            - 0.6 * bonta(np.vstack([c[j[k]:], c[:i[k] + 1]]), resto[k]))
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
    m = ndimage.binary_fill_holes(ha_forte[gruppi])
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
        locale = _apri_incavi(locale, ds[y0:y1, x0:x1], tipica)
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


def _tre(v: np.ndarray) -> np.ndarray:
    """Da logaritmi BGR a (luminosità, rosso-verde, blu-verde)."""
    return np.stack([v.mean(-1), v[..., 2] - v[..., 1], v[..., 0] - v[..., 1]], -1)


def faccia(bgr: np.ndarray, contorno: np.ndarray, sporge: np.ndarray, tav: Tavolo) -> tuple[np.ndarray, np.ndarray]:
    """Il bordo della faccia stampata, sapendo quanto cartone si deve vedere su ogni lato.

    `contorno`: sagoma trovata nella foto; `sporge`: spostamento (pixel) della base verso il telefono.
    Lungo ogni normale si cercano insieme i due passaggi stampa-cartone e cartone-tavolo, che devono
    distare esattamente quanto dice la geometria. Restituisce (bordo, larghezza del cartone in ogni punto).
    """
    n = len(contorno)
    norm = _normali(contorno)
    c = contorno - norm * np.maximum(norm @ sporge, 0)[:, None]
    largo = float(np.hypot(*sporge))
    x0, y0 = np.maximum(np.floor(contorno.min(0)).astype(int) - 24, 0)
    x1, y1 = np.minimum(np.ceil(contorno.max(0)).astype(int) + 25, bgr.shape[1::-1])
    ritaglio = bgr[y0:y1, x0:x1]
    media, inversa = tav.qui(contorno.mean(0))
    q = 0.5
    i = np.arange(n)[:, None]

    def leggi(a, k):
        b = np.clip(np.floor(k).astype(int), 0, a.shape[1] - 2)
        f = np.clip(k - b, 0, 1)
        return a[i, b] * (1 - f) + a[i, b + 1] * f

    def somma(a):
        return np.concatenate([np.zeros((n, 1)), np.cumsum(a, 1)], 1) * q

    for raggio, liscio in ((6.0, 4.0), (3.5, 2.5), (2.5, 1.5)):
        c = _liscia(c, 1.0)
        norm = _normali(c)
        w = _liscia(np.maximum(norm @ sporge, 0)[:, None], 2.0)[:, 0]
        passi = np.arange(-raggio - 4, raggio + largo + 6, q, np.float32)
        mx = (c[:, 0, None] - x0 + norm[:, 0, None] * passi).astype(np.float32)
        my = (c[:, 1, None] - y0 + norm[:, 1, None] * passi).astype(np.float32)
        v = cv2.remap(ritaglio, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        v = ndimage.gaussian_filter1d(np.log(v.astype(np.float32) + 10.0), 1.2, axis=0, mode="wrap")
        # passaggi di colore
        g = np.zeros(v.shape[:2], np.float32)
        # oltre un certo stacco i passaggi valgono tutti uguale: la riga bianca della carta tagliata
        # stacca più dalla stampa scura che dal tavolo, ma il bordo è quello di fuori
        g[:, 2:-2] = np.sqrt(((v[:, 4:] - v[:, :-4]) ** 2).sum(-1))
        g = GRADINO * np.tanh(g / GRADINO)
        tre = _tre(v)
        # quanto ogni punto sembra tavolo, e quanto sembra cartone (fra -1 e 1)
        z = tre - media
        t = np.clip(-z[..., 0], 0, OMBRA)
        z[..., 0] += t
        d = np.sqrt(np.maximum(np.einsum("...i,ij,...j->...", z, inversa, z), 0) + 1.5 * (t / OMBRA) ** 2)
        tavolo = np.clip((3.0 - d) / 3.0, -1, 1)
        if tav.cartone is not None:
            e = (tre - tav.cartone) / np.array([0.22, 0.045, 0.045], np.float32)
            cartone = np.clip((2.5 - np.sqrt((e ** 2).sum(-1))) / 2.5, -1, 1)
        else:
            cartone = np.zeros_like(tavolo)
        prove = np.arange(-raggio, raggio + 0.01, q)
        k0 = np.broadcast_to((prove - passi[0]) / q, (n, len(prove)))
        k1 = k0 + w[:, None] / q
        costo = -(leggi(g, k0) + leggi(g, k1))
        # dentro la stampa non c'è né tavolo né cartone, nella striscia c'è cartone, oltre c'è tavolo
        St, Sc = somma(tavolo), somma(cartone)
        fine = np.minimum(k1 + 5 / q, v.shape[1])
        costo -= ZONA * (leggi(St, fine) - leggi(St, k1))
        costo += ZONA * (leggi(St, k0) - leggi(St, k0 - 3 / q))
        costo -= ZONA * (leggi(Sc, k1) - leggi(Sc, k0))
        costo += 0.75 * ZONA * (leggi(Sc, k0) - leggi(Sc, k0 - 3 / q)) * np.minimum(w, 3)[:, None] / 3
        costo += 0.010 * prove ** 2
        costo = ndimage.gaussian_filter1d(costo, liscio, axis=0, mode="wrap")
        k = np.clip(costo.argmin(1), 1, len(prove) - 2)
        ii = np.arange(n)
        a, b, e = costo[ii, k - 1], costo[ii, k], costo[ii, k + 1]
        sposta = prove[k] + q * np.clip(0.5 * (a - e) / np.maximum(a - 2 * b + e, 1e-6), -0.5, 0.5)
        mediana = ndimage.median_filter(sposta, 15, mode="wrap")
        sposta = np.where(np.abs(sposta - mediana) > 1.2, mediana, sposta)
        c = ricampiona(senza_cappi(c + norm * _liscia(sposta[:, None], 1.0)), n, chiuso=True)
    return c, np.maximum(_normali(c) @ sporge, 0)


def impara_cartone(bgr: np.ndarray, tav: Tavolo, viste: list[tuple[np.ndarray, np.ndarray]]) -> None:
    """Il colore del fianco dei pezzi, preso dove la geometria dice che se ne vede di più.

    `viste`: (sagoma, sporge) di alcuni pezzi visti molto di sbieco.
    """
    campioni = []
    for contorno, sporge in viste:
        c, w = faccia(bgr, contorno, sporge, tav)
        k = w > 0.55 * max(np.hypot(*sporge), 1e-6)
        if k.sum() < 8:
            continue
        for f in (0.35, 0.5, 0.65):
            p = (c + _normali(c) * (w * f)[:, None])[k].astype(np.float32)
            v = cv2.remap(bgr, p[:, 0][None], p[:, 1][None], cv2.INTER_LINEAR)[0]
            campioni.append(_tre(np.log(v.astype(np.float32) + 10.0)))
    if campioni:
        x = np.concatenate(campioni)
        m = np.median(x, 0)
        for _ in range(8):  # verso il punto più affollato
            d = ((x - m) / (0.25, 0.06, 0.06)) ** 2
            p = np.exp(-0.5 * d.sum(1))
            m = (x * p[:, None]).sum(0) / max(p.sum(), 1e-6)
        tav.cartone = m.astype(np.float32)

"""La figura di riferimento: dagli angoli segnati a occhio alla griglia esatta delle caselle.

La foto della scatola è storta, ha i loghi sopra e spesso mostra un po' più o un po' meno del puzzle.
Alcuni pezzi però si riconoscono in un punto solo della figura: le loro posizioni devono cadere su una
griglia regolare, e questo dice dove cadono davvero le caselle e quante sono.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from . import confronto as cf
from .forma import DRITTO, Forma


@dataclass
class Allineamento:
    angoli: np.ndarray          # (4, 2) nell'immagine: alto-sx, alto-dx, basso-dx, basso-sx
    righe: int
    colonne: int
    ancore: int                 # pezzi che hanno deciso la griglia
    errore: float               # scarto mediano dalla griglia, in caselle
    voto: float                 # quanto la griglia è convincente (confrontabile fra dimensioni diverse)
    pezzi: list[tuple[int, int, int]] = field(default_factory=list)  # (pezzo, casella, giro) riconosciuti


def _verso(H: np.ndarray, p: np.ndarray) -> np.ndarray:
    q = np.asarray(p, float) @ H[:, :2].T + H[:, 2]
    return q[..., :2] / q[..., 2:]


def allinea(immagine: np.ndarray, angoli: np.ndarray, righe: int, colonne: int, T: np.ndarray, M: np.ndarray,
            forme: list[Forma | None], quanti: int = 170) -> Allineamento | None:
    """Corregge gli angoli della figura con i pezzi più riconoscibili. T e M vengono da `impronte()`.

    Primo giro: ogni pezzo si cerca ovunque nella figura. Secondo: attorno alla griglia appena trovata.
    """
    TL = cf.in_lab(T)
    prima = _giro(immagine, np.asarray(angoli, float), righe, colonne, TL, M, forme, quanti, largo=True)
    if prima is None:
        return None
    dopo = _giro(immagine, prima.angoli, righe, colonne, TL, M, forme, quanti, largo=False)
    return dopo if dopo is not None and dopo.ancore >= 0.8 * prima.ancore else prima


def _regolari(p: np.ndarray, q: np.ndarray, forza: np.ndarray) -> np.ndarray:
    """Coordinate raddrizzate in modo che i pezzi cadano su numeri interi (a meno di un salto comune).

    Gli angoli dati a mano sbagliano larghezza e inclinazione: si cercano la scala e la pendenza che
    mettono i pezzi al passo. A parità di regolarità vincono le correzioni piccole.
    """
    scale, pendenze = np.linspace(-0.07, 0.07, 141), np.linspace(-0.05, 0.05, 101)
    m = q.mean()
    A = np.exp(2j * np.pi * np.outer(1 + scale, p)) * forza
    B = np.exp(2j * np.pi * np.outer(pendenze, q - m))
    z = A @ B.T / forza.sum()
    voto = np.abs(z) - 0.8 * np.abs(scale)[:, None] - 0.8 * np.abs(pendenze)[None]
    i, j = np.unravel_index(int(voto.argmax()), voto.shape)
    return p * (1 + scale[i]) + (q - m) * pendenze[j] - np.angle(z[i, j]) / (2 * np.pi)


def _trasforma(pos: np.ndarray, intero: np.ndarray) -> tuple[np.ndarray | None, np.ndarray]:
    """La trasformazione che porta i punti trovati sulle caselle, scartando chi non ci sta."""
    a, b = (pos + 0.5).astype(np.float32), (intero + 0.5).astype(np.float32)
    H = vivi = None
    if len(pos) >= 16:
        H, vivi = cv2.findHomography(a, b, cv2.RANSAC, 0.22, maxIters=3000)
    if H is None or vivi.sum() < 12:
        B, vivi = cv2.estimateAffine2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=0.22)
        if B is None:
            return None, np.zeros(len(pos), bool)
        H = np.vstack([B, [0, 0, 1]])
    return H, vivi.ravel() > 0


def _salto(u: np.ndarray, H: np.ndarray, tipi: list, righe: int, colonne: int, extra: int, largo: int = 4):
    """Di quante caselle va spostata la griglia: i lati dritti devono finire sul bordo, e solo quelli.

    `u` è l'energia (pezzi, righe, colonne, giri) sulla griglia provvisoria, più larga di `extra` caselle.
    Ogni pezzo dice quanto gli costa ciascun salto: la sua casella migliore fra quelle permesse.
    """
    n = len(u)
    yy, xx = np.mgrid[:righe, :colonne]
    cella = (yy == 0) + 2 * (xx == colonne - 1) + 4 * (yy == righe - 1) + 8 * (xx == 0)
    dritti = np.array([[t == DRITTO for t in tt] for tt in tipi])
    pezzo = sum(dritti[:, [(d + g) % 4 for g in range(4)]] * (1 << d) for d in range(4))
    permesse = pezzo[:, None, :] == cella.reshape(1, -1, 1)
    minimo = u.reshape(n, -1).min(1)
    Hi = np.linalg.inv(H)
    voti = {}
    for ty in range(-largo, largo + 1):
        for tx in range(-largo, largo + 1):
            q = np.round(_verso(Hi, np.stack([xx - tx, yy - ty], -1).reshape(-1, 2) + 0.5) - 0.5 + extra).astype(int)
            fuori = ((q < 0) | (q >= [u.shape[2], u.shape[1]])).any(1)
            q = np.clip(q, 0, [u.shape[2] - 1, u.shape[1] - 1])
            w = np.where(permesse, u[:, q[:, 1], q[:, 0]], np.inf)
            w[:, fuori] = np.inf
            voti[tx, ty] = float(np.minimum(w.reshape(n, -1).min(1) - minimo, 8).sum())
    return np.array(min(voti, key=voti.get), float)


def _giro(immagine, angoli, righe, colonne, TL, M, forme, quanti, largo: bool) -> Allineamento | None:
    R, extra = cf.R, 2 if largo else 0
    base = np.array([[0, 0], [colonne, 0], [colonne, righe], [0, righe]], np.float32)
    H0 = cv2.getPerspectiveTransform(base, np.asarray(angoli, np.float32))     # caselle -> immagine
    larga = _verso(H0, base + np.array([[-extra, -extra], [extra, -extra], [extra, extra], [-extra, extra]]))
    fig = cf.raddrizza(immagine, larga, righe + 2 * extra, colonne + 2 * extra)
    FL = cf.in_lab(fig.bgr)
    m = slice(cf.BORDO + R * extra, -cf.BORDO - R * extra)
    W = cf.colori_iniziali(TL, M, FL[m, m], np.ones(FL[m, m].shape[:2], np.float32))
    TC = cf.cambia_colori(TL, W)
    # i pezzi più disegnati dicono il passo della griglia, quelli di bordo dove comincia
    var = cf.disegno(TC, M)
    buoni = np.array([f is not None and f.qualita > 0.3 for f in forme]) & (M[:, 0].sum((1, 2)) > 100)
    bordo = np.array([f is not None and f.n_dritti > 0 for f in forme])
    ordine = np.argsort(-np.where(buoni, var, -1))[:int(buoni.sum())]
    scelti = np.concatenate([ordine[:quanti], [p for p in ordine[quanti:] if bordo[p]][:quanti] if largo else []])
    scelti = scelti.astype(int)
    if len(scelti) < 8:
        return None
    sposta = range(-6, 6, 2) if largo else range(-3, 4)
    c0 = colonne + 2 * extra
    d, quale = cf.distanze(cf.dimezza(TC[scelti]), cf.dimezza(M[scelti]), cf.dimezza(FL), righe + 2 * extra, c0,
                           sposta, cf.KAPPA, R // 2)
    n = len(scelti)
    u = (d / (cf.S0 + cf.B0 * var[scelti])[:, None, None]).reshape(n, -1)
    k = u.argmin(1)
    cas, giro = np.divmod(k, 4)
    r, c = np.divmod(cas, c0)
    sy, sx = np.divmod(quale.reshape(n, -1)[np.arange(n), k], len(sposta))
    # posizione della casella del pezzo sulla griglia provvisoria (in caselle)
    v = np.array(sposta) * 2 / R
    pos = np.stack([c + v[sx], r + v[sy]], 1) - extra
    # quanto la prima scelta batte la migliore altrove
    rr, cc = np.divmod(np.arange(u.shape[1]) // 4, c0)
    lontano = (np.abs(rr[None] - r[:, None]) > 1) | (np.abs(cc[None] - c[:, None]) > 1) | \
              (np.arange(u.shape[1])[None] % 4 != giro[:, None])
    netto = np.where(lontano, u, np.inf).min(1) - u[np.arange(n), k]
    ok = netto > 4
    if ok.sum() < 6:
        return None
    pos, giro, chi, forza = pos[ok], giro[ok], scelti[ok], np.minimum(netto[ok], 15)
    if largo:
        piano = np.stack([_regolari(pos[:, 0], pos[:, 1], forza), _regolari(pos[:, 1], pos[:, 0], forza)], 1)
        intero = np.round(piano)
        # finché non si sa dove comincia, la griglia trovata vale a meno di un salto di caselle intere
        H, vivi = _trasforma(pos, intero)
        if H is None:
            return None
        intero += _salto(u.reshape(n, righe + 2 * extra, c0, 4), H, [forme[p].tipi for p in scelti], righe, colonne,
                         extra)
    else:
        intero = np.round(pos)
    dentro = ((intero >= 0) & (intero < [colonne, righe])).all(1)
    if dentro.sum() < 6:
        return None
    pos, intero, giro, chi, forza = pos[dentro], intero[dentro], giro[dentro], chi[dentro], forza[dentro]
    H, vivi = _trasforma(pos, intero)
    if H is None:
        return None
    e = np.hypot(*(_verso(H, pos[vivi] + 0.5) - intero[vivi] - 0.5).T)
    nuovi = _verso(H0, _verso(np.linalg.inv(H), base))
    casella = (intero[:, 1] * colonne + intero[:, 0]).astype(int)
    trovati = [(int(p), int(c), int(g)) for p, c, g, v in zip(chi, casella, giro, vivi, strict=True) if v]
    return Allineamento(nuovi, righe, colonne, int(vivi.sum()), float(np.median(e)),
                        float(forza[vivi].sum() * (1 - np.median(e) / 0.25)), trovati)


def scegli_griglia(immagine: np.ndarray, angoli: np.ndarray, candidate: list[tuple[int, int, float]], T: np.ndarray,
                   M: np.ndarray, forme: list[Forma | None]) -> Allineamento | None:
    """Prova le griglie possibili (colonne, righe, penalità) e tiene quella su cui i pezzi cadono meglio."""
    migliore = None
    for c, r, pena in candidate:
        a = allinea(immagine, angoli, r, c, T, M, forme)
        if a is None:
            continue
        a.voto -= 12 * pena
        if migliore is None or a.voto > migliore.voto:
            migliore = a
    return migliore


def raddrizzata(immagine: np.ndarray, angoli: np.ndarray, righe: int, colonne: int, massimo: int = 2400) -> np.ndarray:
    """La figura dritta e ben tagliata, da mostrare: caselle quadrate alla buona, grande quanto serve."""
    lati = np.hypot(*(np.roll(angoli, -1, 0) - angoli).T)
    w = float(max(lati[0], lati[2]))
    h = float(max(lati[1], lati[3]))
    s = min(massimo / max(w, h), max(1.0, 1400 / max(w, h)))
    d = (max(int(w * s), 8), max(int(h * s), 8))
    M = cv2.getPerspectiveTransform(np.asarray(angoli, np.float32),
                                    np.array([[0, 0], [d[0], 0], [d[0], d[1]], [0, d[1]]], np.float32) - 0.5)
    im = cv2.GaussianBlur(immagine, (0, 0), 0.4 / s) if s < 0.75 else immagine
    return cv2.warpPerspective(im, M, d, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

"""La figura di riferimento: dagli angoli segnati a occhio alla griglia esatta delle caselle.

La foto della scatola è storta, ha i loghi sopra e spesso mostra un po' più o un po' meno del puzzle.
Alcuni pezzi però si riconoscono in un punto solo della figura: le loro posizioni devono cadere su una
griglia regolare, e questo misura quanto è grande una casella, anche se manca metà dei pezzi. Dove la
griglia comincia e finisce lo dicono i pezzi con un lato dritto.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import cv2
import numpy as np

from . import confronto as cf
from .forma import DRITTO, IGNOTO, Forma


@dataclass
class Allineamento:
    """Dove cadono le caselle nella figura."""
    angoli: np.ndarray          # (4, 2) nell'immagine: alto-sx, alto-dx, basso-dx, basso-sx
    righe: int
    colonne: int
    ancore: int                 # pezzi riconosciuti nella figura che cadono sulla griglia
    quota: float                # che parte sono di quelli riconosciuti: a caso uno su quattro, se è giusta quasi tutti
    errore: float               # il loro scarto mediano dalla griglia, in caselle

    @property
    def convince(self) -> bool:
        return self.ancore >= 10 and self.quota > 0.5


def _verso(H: np.ndarray, p: np.ndarray) -> np.ndarray:
    q = np.asarray(p, float) @ H[:, :2].T + H[:, 2]
    return q[..., :2] / q[..., 2:]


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


# --- dove comincia e dove finisce ---------------------------------------------------------------

STORTO = 3.0        # quanto pesa un pezzo che smentisce il bordo: due bastano a spostarlo di una fila
# le più comuni; servono solo a scegliere fra due che tornano uguale
DI_FABBRICA = {500: {(28, 18), (27, 19), (25, 20)}, 1000: {(36, 28), (38, 27), (37, 27), (40, 25)},
               1500: {(45, 34), (50, 30)}, 2000: {(48, 42), (50, 40), (53, 38), (54, 37)}}


def quante(caselle: np.ndarray, pezzi: int, dichiarati: int | None = None) -> np.ndarray:
    """Quanto è strano, in nat, un puzzle con tante caselle se si sono trovati tanti pezzi.

    Che qualche pezzo manchi è normale (perso, coperto, tagliato dal bordo di una foto), e può mancarne metà se
    si è fotografata una parte sola. Che ce ne siano in più no: succede con un pezzo contato due volte.
    """
    caselle = np.asarray(caselle, float)
    mancano = 1 - pezzi / caselle
    pena = np.where(mancano >= 0, np.minimum(mancano / 0.02, 4.0), np.minimum(2 - mancano / 0.005, 9.0))
    if dichiarati:
        pena = pena + np.interp(np.abs(caselle / dichiarati - 1), [0.02, 0.06, 0.08], [0.0, 1.0, 2.5])
    return pena


def confini(posti: np.ndarray, tipi: np.ndarray, previsti: np.ndarray, pezzi: int, dichiarati: int | None = None,
            fisse: tuple[int, int] | None = None, piene: np.ndarray | None = None, largo: int = 4
            ) -> tuple[int, int, int, int]:
    """La prima e l'ultima colonna, la prima e l'ultima riga: i lati dritti devono finire sul bordo, e solo quelli.

    `posti`: (k, 2) colonna e riga di ogni pezzo, contate da un punto qualsiasi; `tipi`: (k, 4) che lato mostra
    verso su, destra, giù e sinistra. `previsti`: prima e ultima colonna, prima e ultima riga secondo gli angoli
    segnati (con la virgola). `fisse`: (colonne, righe) se si sanno già. `piene`: (m, 2) colonna e riga di tutte le
    caselle con un pezzo, se il puzzle è montato: una fila intera senza pezzi vuol dire che lì è già finito.
    """
    costi, dove = [], []
    for k, (asse, prima, lato) in enumerate(((0, True, 3), (0, False, 1), (1, True, 0), (1, False, 2))):
        prove = round(float(previsti[k])) + np.arange(-largo, largo + 1)
        oltre = (posti[:, asse, None] - prove) * (-1 if prima else 1)       # quanto il pezzo sta oltre quella fila
        dritto, ignoto = tipi[:, lato, None] == DRITTO, tipi[:, lato, None] == IGNOTO
        c = np.where(oltre > 0, STORTO, np.where(oltre == 0, np.where(dritto, 0, np.where(ignoto, 0.3, STORTO)),
                                                 np.where(dritto, STORTO, 0)))
        costi.append(c.sum(0) + 1.5 * np.log1p(((prove - previsti[k]) / 0.5) ** 2))
        dove.append(prove)
    x0, x1, y0, y1 = np.meshgrid(*dove, indexing="ij", sparse=True)
    colonne, righe = x1 - x0 + 1, y1 - y0 + 1
    buone = (colonne >= 2) & (righe >= 2) if fisse is None else (colonne == fisse[0]) & (righe == fisse[1])
    totale = sum(c.reshape([-1 if i == k else 1 for i in range(4)]) for k, c in enumerate(costi))
    caselle = np.maximum(colonne, 1) * np.maximum(righe, 1)
    totale = totale + quante(caselle, pezzi, dichiarati)
    if piene is not None:
        da = np.array([dove[0][0], dove[2][0]])
        largh, alt = dove[1][-1] - da[0] + 1, dove[3][-1] - da[1] + 1
        q = piene - da
        q = q[((q >= 0) & (q < (largh, alt))).all(1)]
        somma = np.zeros((alt + 1, largh + 1), int)
        np.add.at(somma, (q[:, 1] + 1, q[:, 0] + 1), 1)
        somma = somma.cumsum(0).cumsum(1)
        a, b, c, d = y0 - da[1], y1 - da[1] + 1, x0 - da[0], x1 - da[0] + 1
        dentro = somma[b, d] - somma[a, d] - somma[b, c] + somma[a, c]
        costa = np.minimum(-0.5 * np.log1p(-np.minimum(pezzi / caselle, 0.99)), 1.0)
        totale = totale + costa * np.maximum(caselle - dentro, 0)
    for quanti, note in DI_FABBRICA.items():
        if dichiarati and abs(dichiarati / quanti - 1) < 0.03:
            totale = totale + 0.7 * ~np.any([(np.maximum(colonne, righe) == a) & (np.minimum(colonne, righe) == b)
                                            for a, b in note], axis=0)
    totale = np.where(buone, totale, np.inf)
    k = np.unravel_index(int(totale.argmin()), totale.shape)
    return tuple(int(d[i]) for d, i in zip(dove, k, strict=True)) if np.isfinite(totale[k]) else (
        0, fisse[0] - 1, 0, fisse[1] - 1)


# --- le prove -------------------------------------------------------------------------------------

@dataclass
class _Passo:
    """Una prova: i pezzi riconosciuti nella figura e la griglia su cui cadono, a meno di un salto di file intere."""
    H: np.ndarray           # dalla griglia di prova a quella trovata
    posti: np.ndarray       # (k, 2) colonna e riga di ogni pezzo riconosciuto
    chi: np.ndarray         # (k,) che pezzo è
    giro: np.ndarray        # (k,) che lato ha in alto
    vivi: np.ndarray        # (k,) chi cade davvero su una casella
    errore: float
    angoli: np.ndarray      # la griglia di prova
    righe: int
    colonne: int

    @property
    def quota(self) -> float:
        return float(self.vivi.mean())

    @property
    def voto(self) -> float:
        return float(self.vivi.sum()) * self.quota

    @property
    def misura(self) -> tuple[int, int]:
        """Quante colonne e quante righe stanno nella figura segnata, contate da una casella all'altra."""
        c, r = self.colonne, self.righe
        a, b = misure(_verso(self.H, np.array([[0, 0], [c, 0], [c, r], [0, r]], float)))
        return max(2, round(a)), max(2, round(b))


class _Riconosci:
    """I pezzi cercati nella figura. Colori e pezzi da guardare non cambiano da una griglia di prova all'altra."""

    EXTRA = 3       # caselle in più tutto attorno: gli angoli segnati a mano possono stare troppo in dentro

    def __init__(self, immagine: np.ndarray, angoli: np.ndarray, TL: np.ndarray, M: np.ndarray, forme: list[Forma | None]):
        self.immagine, self.angoli, self.TL, self.M = immagine, angoli, TL, M
        a, b = misure(angoli)
        dim = max(4, round(28 * np.sqrt(b / a))), max(4, round(28 * np.sqrt(a / b)))
        FL = cf.in_lab(cf.raddrizza(immagine, angoli, *dim).bgr)
        self.W = cf.colori_iniziali(TL, M, FL, np.ones(FL.shape[:2], np.float32))
        self.disegno = cf.disegno(cf.cambia_colori(TL[:, :1], self.W), M)
        self.tipi = np.array([f.tipi if f is not None else (IGNOTO,) * 4 for f in forme])
        buoni = np.array([f is not None and f.qualita > 0.3 for f in forme]) & (M[:, 0].sum((1, 2)) > 100)
        self.ordine = np.argsort(-np.where(buoni, self.disegno, -1))[:int(buoni.sum())]     # dai più disegnati

    def prova(self, angoli: np.ndarray, righe: int, colonne: int, quanti: int, bordi: int = 0,
              largo: bool = True) -> _Passo | None:
        """Cerca i `quanti` pezzi più riconoscibili (e fino a `bordi` pezzi di bordo) su questa griglia."""
        R, extra = cf.R, self.EXTRA
        base = np.array([[0, 0], [colonne, 0], [colonne, righe], [0, righe]], np.float32)
        H0 = cv2.getPerspectiveTransform(base, np.asarray(angoli, np.float32))     # caselle -> immagine
        larga = _verso(H0, base + np.array([[-extra, -extra], [extra, -extra], [extra, extra], [-extra, extra]]))
        FL = cf.in_lab(cf.raddrizza(self.immagine, larga, righe + 2 * extra, colonne + 2 * extra).bgr)
        resto = self.ordine[quanti:]
        scelti = np.concatenate([self.ordine[:quanti], resto[(self.tipi[resto] == DRITTO).any(1)][:bordi]])
        if len(scelti) < 8:
            return None
        TC = cf.cambia_pezzi(self.TL[scelti], self.W)
        # con gli angoli segnati a mano la casella può essere spostata di mezza; dopo, di poco
        sposta = range(-6, 6, 2) if largo else range(-2, 3)
        c0 = colonne + 2 * extra
        d, quale = cf.distanze(cf.dimezza(TC), cf.dimezza(self.M[scelti]), cf.dimezza(FL), righe + 2 * extra, c0,
                               sposta, cf.KAPPA, R // 2)
        n = len(scelti)
        u = (d / (cf.S0 + cf.B0 * self.disegno[scelti])[:, None, None]).reshape(n, -1)
        k = u.argmin(1)
        cas, giro = np.divmod(k, 4)
        r, c = np.divmod(cas, c0)
        sy, sx = np.divmod(quale.reshape(n, -1)[np.arange(n), k], len(sposta))
        # posizione della casella del pezzo sulla griglia di prova (in caselle)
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
        pos, forza = pos[ok], np.minimum(netto[ok], 15)
        piano = np.stack([_regolari(pos[:, 0], pos[:, 1], forza), _regolari(pos[:, 1], pos[:, 0], forza)], 1) \
            if largo else pos
        intero = np.round(piano)
        H, vivi = _trasforma(pos, intero)
        for _ in range(5):      # chi era lontano dal centro può essere stato arrotondato alla casella accanto
            if H is None:
                return None
            nuovo = np.round(_verso(H, pos + 0.5) - 0.5)
            if (nuovo == intero).all():
                break
            intero = nuovo
            H, vivi = _trasforma(pos, intero)
        if H is None or vivi.sum() < 6:
            return None
        e = np.hypot(*(_verso(H, pos[vivi] + 0.5) - intero[vivi] - 0.5).T)
        return _Passo(H, intero.astype(int), scelti[ok], giro[ok], vivi, float(np.median(e)), np.asarray(angoli, float),
                      righe, colonne)

    def allinea(self, p: _Passo, pezzi: int, dichiarati: int | None = None, fisse: tuple[int, int] | None = None
                ) -> Allineamento:
        """Dalla griglia trovata a quella intera: dove comincia e dove finisce."""
        H0 = cv2.getPerspectiveTransform(np.array([[0, 0], [p.colonne, 0], [p.colonne, p.righe], [0, p.righe]], np.float32),
                                         p.angoli.astype(np.float32))
        s = _verso(p.H, _verso(np.linalg.inv(H0), self.angoli))     # gli angoli segnati a mano, sulla griglia trovata
        previsti = np.array([s[[0, 3], 0].mean(), s[[1, 2], 0].mean() - 1, s[[0, 1], 1].mean(), s[[2, 3], 1].mean() - 1])
        lati = np.take_along_axis(self.tipi[p.chi], (np.arange(4) + p.giro[:, None]) % 4, 1)
        x0, x1, y0, y1 = confini(p.posti[p.vivi], lati[p.vivi], previsti, pezzi, dichiarati, fisse)
        fuori = np.array([[x0, y0], [x1 + 1, y0], [x1 + 1, y1 + 1], [x0, y1 + 1]], float)
        return Allineamento(_verso(H0, _verso(np.linalg.inv(p.H), fuori)), y1 - y0 + 1, x1 - x0 + 1, int(p.vivi.sum()),
                            p.quota, p.errore)


def trova_griglia(immagine: np.ndarray, angoli: np.ndarray, prove: list[tuple[int, int]], TL: np.ndarray, M: np.ndarray,
                  forme: list[Forma | None], pezzi: int, dichiarati: int | None = None,
                  fisse: tuple[int, int] | None = None, avanza: Callable[[float], None] | None = None
                  ) -> Allineamento | None:
    """Quante colonne e quante righe ha la figura, e dove cadono di preciso.

    `prove`: griglie (colonne, righe) da cui partire, dalla più plausibile. Una prova vicina a quella vera, anche
    sbagliata di due file, misura già quanto è larga una casella: la griglia si conta, non si indovina.
    """
    angoli = np.asarray(angoli, float)
    r = _Riconosci(immagine, angoli, TL, M, forme)
    meglio: _Passo | None = None
    for k, (c, g) in enumerate(prove):
        p = r.prova(angoli, g, c, 90)
        for _ in range(2):      # la misura si affina ripartendo da lì
            if p is None or p.quota < 0.3 or p.misura == (p.colonne, p.righe):
                break
            q = r.prova(angoli, p.misura[1], p.misura[0], 90)
            if q is None or q.voto < p.voto:
                break
            p = q
        if p is not None and (meglio is None or p.voto > meglio.voto):
            meglio = p
        if avanza:
            avanza((k + 1) / (len(prove) + 2))
        if meglio is not None and meglio.quota > 0.6 and meglio.vivi.sum() >= 12:
            break
    if meglio is None:
        return None
    # con più pezzi, e quelli di bordo: dove comincia e dove finisce
    esito = r.allinea(meglio, pezzi, dichiarati, fisse)
    p = r.prova(esito.angoli, esito.righe, esito.colonne, 170, 170, largo=False)
    return esito if p is None or p.voto < 0.8 * meglio.voto else r.allinea(p, pezzi, dichiarati, fisse)


def sposta(angoli: np.ndarray, righe: int, colonne: int, x0: int, x1: int, y0: int, y1: int) -> np.ndarray:
    """Gli angoli della stessa griglia fatta andare dalla colonna x0 alla x1 e dalla riga y0 alla y1."""
    base = np.array([[0, 0], [colonne, 0], [colonne, righe], [0, righe]], np.float32)
    return _verso(cv2.getPerspectiveTransform(base, np.asarray(angoli, np.float32)),
                  np.array([[x0, y0], [x1 + 1, y0], [x1 + 1, y1 + 1], [x0, y1 + 1]], float))


def riallinea(TC: np.ndarray, M: np.ndarray, FL: np.ndarray, angoli: np.ndarray, righe: int, colonne: int,
              pezzo: np.ndarray, giro: np.ndarray, raggio: int = 5) -> np.ndarray | None:
    """Con i pezzi già a posto si misura di quanto ognuno è spostato rispetto alla figura, e la si corregge."""
    casella = np.nonzero(pezzo >= 0)[0]
    var = cf.disegno(TC, M)
    casella = casella[var[pezzo[casella]] > 25]
    if len(casella) < 12:
        return None
    t, m = cf.dimezza(TC[pezzo[casella], giro[casella]]), cf.dimezza(M[pezzo[casella], giro[casella]])
    F = cv2.copyMakeBorder(cf.dimezza(FL), raggio, raggio, raggio, raggio, cv2.BORDER_REPLICATE)
    r, c = np.divmod(casella, colonne)
    passo, d = cf.R // 2, t.shape[1]
    peso = m / np.maximum(m.sum((1, 2), keepdims=True), 1e-3)
    n = 2 * raggio + 1
    e = np.empty((len(casella), n, n), np.float32)
    finestre = np.lib.stride_tricks.sliding_window_view(F, (d, d), axis=(0, 1))
    for i in range(n):
        for j in range(n):
            diff = t - finestre[r * passo + i, c * passo + j].transpose(0, 2, 3, 1)
            media = (diff * peso[..., None]).sum((1, 2))
            e[:, i, j] = ((diff ** 2).sum(-1) * peso).sum((1, 2)) - cf.KAPPA * (media ** 2).sum(-1)
    k = e.reshape(len(e), -1).argmin(1)
    i, j = np.divmod(k, n)
    dentro = (i > 0) & (i < n - 1) & (j > 0) & (j < n - 1)
    if dentro.sum() < 12:
        return None
    e, i, j, r, c = e[dentro], i[dentro], j[dentro], r[dentro], c[dentro]
    q = np.arange(len(e))

    def fine(a, b, z):      # il minimo della parabola per tre punti: precisione sotto il pixel
        return 0.5 * (a - z) / np.maximum(a + z - 2 * b, 1e-3)

    dy = i + fine(e[q, i - 1, j], e[q, i, j], e[q, i + 1, j]) - raggio
    dx = j + fine(e[q, i, j - 1], e[q, i, j], e[q, i, j + 1]) - raggio
    giuste = np.stack([c + 0.5, r + 0.5], 1)
    H, vivi = cv2.findHomography(giuste.astype(np.float32), (giuste + np.stack([dx, dy], 1) / passo).astype(np.float32),
                                 cv2.RANSAC, 0.10, maxIters=3000)
    if H is None or vivi.sum() < max(12, 0.4 * len(e)):
        return None
    base = np.array([[0, 0], [colonne, 0], [colonne, righe], [0, righe]], np.float32)
    H0 = cv2.getPerspectiveTransform(base, np.asarray(angoli, np.float32))
    return _verso(H0, _verso(H, base))


def misure(angoli: np.ndarray) -> np.ndarray:
    lati = np.hypot(*(np.roll(angoli, -1, 0) - angoli).T)
    return np.array([(lati[0] + lati[2]) / 2, (lati[1] + lati[3]) / 2])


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

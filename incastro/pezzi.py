"""Trova i pezzi in una foto del tavolo e ne segue il bordo con precisione sotto il pixel.

Il tavolo può essere qualsiasi cosa: legno, stoffa, vetro, un foglio con sopra ombre e riflessi. Per
questo i pezzi non si cercano dal colore ma con una piccola rete neurale, «l'occhio», che ha imparato su
tavoli finti di ogni genere (prove/allena.py). Guarda una copia ridotta della foto e dice, punto per punto,
quanto c'è di faccia stampata, di dorso, di nocciolo (il pezzo senza l'orlo: due pezzi che si toccano hanno
noccioli staccati) e di fianco di cartone. Da lì si separano i pezzi; il bordo poi si segue sulla foto
intera, dove cambia il colore.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from scipy import ndimage

from .forma import _liscia, _normali, analizza, area, ricampiona, senza_cappi

PRIMA_COPIA = 704   # lato lungo della prima occhiata, che serve a sapere quanto sono grandi i pezzi
COPIA = 1600        # lato lungo massimo della copia su cui si lavora
LATO = 58           # quanto deve essere grande un pezzo nella copia, in punti
ENORME = 110        # oltre questi punti l'occhio non riconosce più un pezzo
OMBRA = 0.55        # quanto può scurire un'ombra (logaritmo)
GRADINO = 0.6       # stacco di colore oltre il quale un passaggio vale come tutti gli altri
ZONA = 0.20         # peso, per pixel, di "qui c'è tavolo" e "qui c'è cartone"
FIDUCIA = 2250      # quanto costa allontanarsi di un lato dal contorno dell'occhio (cresce col quadrato)
SPINTA = 3.0        # quanto conta il colore, dove l'occhio esita
LONTANO, VICINO = 6.0, 2.5     # di quante deviazioni un colore è di sicuro altro dal tavolo, e di quante è di sicuro tavolo
POCO = 0.3          # sotto questa quota il fianco di cartone non c'è
FACCIA, DORSO, NOCCIOLO, FIANCO = range(4)


@dataclass
class Trovato:
    """Un pezzo in una foto, nelle coordinate della foto."""
    contorno: np.ndarray            # (M, 2) bordo della faccia, senso orario
    centro: np.ndarray              # (2,)
    area: float
    bordo_foto: bool = False        # tagliato dal bordo della foto
    attaccato: bool = False         # toccava un vicino
    nitidezza: float = 0.0
    contrasto: float = 0.0          # stacco medio dal tavolo lungo il bordo
    rovescio: bool = False          # si vede il dorso
    dubbio: str = ""                # perché non ci si può fidare: "uniti", "bordo", "forma"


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


# --- che cosa vede l'occhio --------------------------------------------------------------------

_rete = None
_uno_alla_volta = threading.Lock()


def _guarda(piccola: np.ndarray) -> np.ndarray:
    """Per ogni punto della copia, quanto c'è (0..1) di faccia, dorso, nocciolo e fianco."""
    global _rete
    h, w = piccola.shape[:2]
    x = np.log(piccola.astype(np.float32) + 10.0)
    x = np.clip((x - np.median(x.reshape(-1, 3)[::17], 0)) / 0.6, -4, 4)
    x = np.pad(x, ((0, -h % 32), (0, -w % 32), (0, 0)), "edge").transpose(2, 0, 1)[None]
    with _uno_alla_volta:
        if _rete is None:
            _rete = cv2.dnn.readNetFromONNX(np.fromfile(Path(__file__).with_name("occhio.onnx"), np.uint8))
        _rete.setInput(x.astype(np.float32))
        y = _rete.forward()[0]
    n, hh, ww = y.shape
    y = y.reshape(n // 4, 2, 2, hh, ww).transpose(0, 3, 1, 4, 2).reshape(n // 4, hh * 2, ww * 2)[:, :h, :w]
    return 1 / (1 + np.exp(-np.clip(y, -30, 30)))


def _riduci(bgr: np.ndarray, scala: float) -> np.ndarray:
    return cv2.resize(bgr, None, fx=scala, fy=scala, interpolation=cv2.INTER_AREA) if scala < 1 else bgr


def _occhiata(bgr: np.ndarray, misura_px: float | None) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Copia ridotta alla grandezza giusta, strati, scala, e quanto è grande lì un pezzo. Se la misura dei pezzi non è nota si guarda
    prima da lontano; pezzi enormi non si riconoscono, e allora si guarda da più lontano ancora."""
    lungo = max(bgr.shape[:2])
    for prima in () if misura_px else (PRIMA_COPIA, PRIMA_COPIA // 2):
        s = min(1.0, prima / lungo)
        strati = _guarda(_riduci(bgr, s))
        gruppi, _, aree, scatole = _macchie(strati)
        if len(aree):
            misura_px = float(np.sqrt(_area_tipica(aree, scatole, gruppi.shape))) / s
            if misura_px * s < ENORME:
                break
    scala = min(1.0, COPIA / lungo, max(LATO / misura_px, 0.5 * PRIMA_COPIA / lungo) if misura_px else 1.0)
    piccola = _riduci(bgr, scala)
    return piccola, _guarda(piccola), scala, misura_px * scala if misura_px else LATO


def _macchie(strati: np.ndarray, soglia: float = 0.5) -> tuple[np.ndarray, int, np.ndarray, list]:
    """Un'etichetta per ogni pezzo: i noccioli, allargati fino al bordo. Con aree e riquadri."""
    pieno = np.minimum(strati[FACCIA] + strati[DORSO], 1)
    gruppi, n = ndimage.label((strati[NOCCIOLO] > soglia) & (pieno > 0.5))
    aree = np.bincount(gruppi.ravel(), minlength=n + 1)
    vero = aree >= 8
    vero[0] = False
    # ogni punto rimasto va al nocciolo che ci arriva per primo, senza uscire dal pezzo
    gruppi = _allarga((np.cumsum(vero) * vero)[gruppi], pieno > 0.5, 40)
    n = int(vero.sum())
    return gruppi, n, np.bincount(gruppi.ravel(), minlength=n + 1)[1:], ndimage.find_objects(gruppi, n)


def _allarga(gruppi: np.ndarray, libero: np.ndarray, giri: int) -> np.ndarray:
    """Le etichette crescono nei punti liberi: ognuno va a quella che ci arriva per prima."""
    gruppi = gruppi.astype(np.float32)
    croce = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    for _ in range(giri):
        nuovo = cv2.dilate(gruppi, croce)
        cambia = (gruppi == 0) & libero & (nuovo > 0)
        if not cambia.any():
            break
        gruppi[cambia] = nuovo[cambia]
    return gruppi.astype(np.int32)


def _ricuci(gruppi: np.ndarray, attese: np.ndarray, pieno: np.ndarray) -> np.ndarray:
    """I frammenti di uno stesso pezzo tornano insieme: una stampa a zone nette lo fa sembrare diviso.

    Si uniscono i vicini che anche in due non fanno più di un pezzo, e si riempie la riga sottile che li
    separa. `attese`: per ogni etichetta, quanto è grande lì un pezzo intero.
    """
    larghi = _allarga(gruppi, gruppi == 0, 2)
    contatti: dict[tuple[int, int], int] = {}
    for a, b in ((larghi[:, :-1], larghi[:, 1:]), (larghi[:-1], larghi[1:])):
        k = (a != b) & (a > 0) & (b > 0)
        for coppia in zip(np.minimum(a, b)[k].tolist(), np.maximum(a, b)[k].tolist(), strict=True):
            contatti[coppia] = contatti.get(coppia, 0) + 1
    capo, aree = np.arange(len(attese)), np.bincount(gruppi.ravel(), minlength=len(attese)).astype(float)
    scatole = ndimage.find_objects(gruppi)
    ponti = []
    for (i, j), lungo in sorted(contatti.items(), key=lambda x: -x[1]):
        a, b = sorted((capo[i], capo[j]))
        insieme = aree[a] + aree[b]
        if a != b and (insieme > 1.35 * attese[a] or lungo < 0.15 * np.sqrt(min(aree[a], aree[b]))):
            continue
        ponti.append((i, j))
        if a != b:
            capo[capo == b] = a
            aree[a], aree[b] = insieme, 0
    fuori = capo[gruppi]
    quadro = np.ones((5, 5), np.uint8)
    for i, j in ponti:
        (ya, xa), (yb, xb) = scatole[i - 1], scatole[j - 1]
        z = np.s_[max(min(ya.start, yb.start) - 3, 0):max(ya.stop, yb.stop) + 3,
                  max(min(xa.start, xb.start) - 3, 0):max(xa.stop, xb.stop) + 3]
        a, b = ((gruppi[z] == k).astype(np.uint8) for k in (i, j))
        riga = cv2.morphologyEx(a | b, cv2.MORPH_CLOSE, quadro) & cv2.dilate(a, quadro) & cv2.dilate(b, quadro)
        riga = (riga > 0) & (gruppi[z] == 0)
        fuori[z][riga] = capo[i]
        pieno[z][riga] = np.maximum(pieno[z][riga], 0.9)
    return fuori


def _ai_margini(scatola: tuple, forma: tuple) -> bool:
    sy, sx = scatola
    return sy.start <= 1 or sx.start <= 1 or sy.stop >= forma[0] - 1 or sx.stop >= forma[1] - 1


def _area_tipica(aree: np.ndarray, scatole: list, forma: tuple) -> float:
    """L'area del pezzo normale: la più frequente fra le macchie intere, ignorando briciole e grumi."""
    coppie = zip(aree, scatole, strict=True)
    intere = np.array([a for a, z in coppie if a > 60 and not _ai_margini(z, forma)], float)
    if not len(intere):
        return float(np.median(aree))
    l = np.log(intere)
    # densità pesata con l'area: mille briciole contano meno di cento pezzi
    griglia = np.linspace(l.min(), l.max() + 1e-6, 200)
    dens = (np.exp(-0.5 * ((griglia[:, None] - l) / 0.13) ** 2) * intere ** 0.75).sum(1)
    centro = griglia[int(dens.argmax())]
    vicine = l[np.abs(l - centro) < 0.35]
    return float(np.exp(np.median(vicine)))


def _area_attesa(c: np.ndarray, aree: np.ndarray, interi: np.ndarray, tipica: float) -> np.ndarray:
    """Quanto dovrebbe essere grande un pezzo in ogni punto: a telefono inclinato i lontani sono più piccoli."""
    if interi.sum() < 4:
        return np.full(len(c), tipica)
    X = np.column_stack([np.ones(len(c)), (c - c.mean(0)) / max(np.ptp(c, 0).max(), 1.0)])
    A, l, peso = X[interi], np.log(aree[interi]), aree[interi] ** 0.75
    rng = np.random.default_rng(0)
    i = rng.integers(0, len(A), (400, 3))
    piani = np.linalg.solve(A[i] + 1e-3 * np.eye(3), l[i][..., None])[..., 0]
    piani = np.vstack([piani[np.abs(piani[:, 1:]).max(1) < 3], [np.log(tipica), 0, 0]])
    voti = (np.exp(-0.5 * ((piani @ A.T - l) / 0.13) ** 2) * peso).sum(1)
    voti *= 1 - 0.05 * np.abs(piani[:, 1:]).sum(1)
    b = piani[int(voti.argmax())]
    for _ in range(4):
        ok = np.abs(A @ b - l) < 0.35
        b = np.linalg.solve(A[ok].T @ A[ok] + 1e-3 * np.eye(3), A[ok].T @ (l[ok] - A[ok] @ b)) + b
    return np.exp(X @ b)


def _dividi(strati: np.ndarray, pieno: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, list]:
    """Le etichette dei pezzi, con per ognuna l'area che ci si aspetterebbe lì."""
    gruppi, n, _, _ = _macchie(strati)
    if n == 0:
        return gruppi, np.zeros(0, int), np.zeros(0), []
    vivi, _, attese, _ = _pesa(gruppi)
    giuste = np.zeros(n + 1)
    giuste[vivi] = attese
    gruppi = _ricuci(gruppi, giuste, pieno)
    vivi, aree, attese, scatole = _pesa(gruppi)
    for k, a, attesa, z in zip(vivi, aree, attese, scatole, strict=True):
        if a > 1.55 * attesa:       # più pezzi in uno: si riprova con noccioli più stretti
            n = _spezza(gruppi, k, z, strati, attesa, n)
    vivi, _, attese, scatole = _pesa(gruppi)
    return gruppi, vivi, attese, scatole


def _pesa(gruppi: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, list]:
    """Le etichette in uso, con area, area che ci si aspetterebbe lì e riquadro."""
    aree, scatole = np.bincount(gruppi.ravel())[1:], ndimage.find_objects(gruppi)
    vivi = np.nonzero(aree)[0]
    aree, scatole = aree[vivi].astype(float), [scatole[k] for k in vivi]
    centri = np.array([[sx.start + sx.stop, sy.start + sy.stop] for sy, sx in scatole]) / 2
    coppie = zip(aree, scatole, strict=True)
    interi = np.array([a > 40 and not _ai_margini(z, gruppi.shape) for a, z in coppie])
    return vivi + 1, aree, _area_attesa(centri, aree, interi, _area_tipica(aree, scatole, gruppi.shape)), scatole


def _spezza(gruppi: np.ndarray, k: int, scatola: tuple, strati: np.ndarray, attesa: float, n: int) -> int:
    qui = gruppi[scatola] == k
    zona = strati[(slice(None), *scatola)] * qui
    for soglia in (0.7, 0.85, 0.95):
        g, m, aree, _ = _macchie(zona, soglia)
        if m > 1 and np.sort(aree)[-2] > 0.35 * attesa:
            g = _ricuci(g, np.full(m + 1, attesa), zona[FACCIA])
            for j in np.unique(g[g > 0])[1:]:
                n += 1
                gruppi[scatola][g == j] = n
            return n
    return n


# --- il contorno -------------------------------------------------------------------------------

FITTO = 4           # quanto si ingrandiscono gli strati per disegnare il contorno


def _sagoma(pieno: np.ndarray, attesa: float) -> np.ndarray | None:
    """Il contorno dove il pezzo copre metà del punto, nella copia ridotta. `pieno`: un pezzo solo."""
    g = cv2.resize(np.pad(pieno, 2), None, fx=FITTO, fy=FITTO, interpolation=cv2.INTER_CUBIC)
    m = (g > 0.5).astype(np.uint8)
    cont, albero = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if not cont:
        return None
    grande = max((i for i in range(len(cont)) if albero[0][i][3] < 0), key=lambda i: cv2.contourArea(cont[i]))
    buchi = [i for i in range(len(cont))
             if albero[0][i][3] == grande and cv2.contourArea(cont[i]) > 0.008 * attesa * FITTO ** 2]
    if buchi:
        solo = np.zeros_like(m)
        cv2.drawContours(solo, cont, grande, 1, -1)
        for i in buchi:
            _apri_incavo(solo, cont[i][:, 0], g, np.sqrt(attesa) * FITTO)
        cont, _ = cv2.findContours(solo, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        grande = int(np.argmax([cv2.contourArea(c) for c in cont]))
    c = cont[grande][:, 0].astype(np.float64)
    if len(c) < 20:
        return None
    c = c[::-1] if area(c) < 0 else c
    giro = float(np.hypot(*np.diff(np.vstack([c, c[:1]]), axis=0).T).sum())
    c = _liscia(ricampiona(c, max(60, int(giro / 2)), chiuso=True), 1.0)
    # il contorno passa per i centri dell'ultima fila di punti interni: il bordo è mezzo punto più in là
    return (c + 0.5 * _normali(c) + 0.5) / FITTO - 2.5


def _apri_incavo(m: np.ndarray, buco: np.ndarray, g: np.ndarray, lato: float) -> None:
    """Riapre un incavo col collo così stretto che da ridotto si era chiuso: un buco non esiste, nei pezzi."""
    fuori = cv2.distanceTransform(np.pad(m, 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
    d = fuori[buco[:, 1], buco[:, 0]]
    k = int(d.argmin())
    if d[k] > 0.25 * lato:
        return
    dentro = np.zeros_like(m)
    cv2.fillPoly(dentro, [buco], 1)
    q, r = buco[k], int(d[k] + 0.12 * lato)
    y0, x0 = np.maximum(q[::-1] - r, 0)
    z = np.s_[y0:q[1] + r + 1, x0:q[0] + r + 1]
    aperto, vero = m[z] == 0, dentro[z] > 0
    for soglia in np.arange(0.55, 1.0, 0.05):       # la via per uscire è quella dove il pezzo è meno sicuro
        via, _ = ndimage.label((g[z] < soglia) | aperto | vero)
        unito = np.intersect1d(via[vero], via[aperto])
        unito = unito[unito > 0]
        if len(unito):
            m[z][np.isin(via, unito)] = 0
            break
    else:
        yy, xx = np.nonzero(aperto)
        if not len(yy):
            return
        j = int(((yy + y0 - q[1]) ** 2 + (xx + x0 - q[0]) ** 2).argmin())
        cv2.line(m, tuple(map(int, q)), (int(xx[j] + x0), int(yy[j] + y0)), 0, max(2, round(0.03 * lato)))
    m[dentro > 0] = 0


def _stacco(bgr: np.ndarray, c: np.ndarray, largo: float) -> tuple[float, float]:
    """Quanto il pezzo stacca da quel che ha intorno, e quanto è ripido il passaggio (1 = in un punto)."""
    n = _normali(c)
    q = 0.5
    passi = np.arange(-largo, largo + 0.01, q, np.float32)
    mx = (c[:, 0, None] + n[:, 0, None] * passi).astype(np.float32)
    my = (c[:, 1, None] + n[:, 1, None] * passi).astype(np.float32)
    v = cv2.remap(bgr, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    v = ndimage.gaussian_filter1d(np.log(v.astype(np.float32) + 10.0), 1.5, axis=0, mode="wrap")
    asse = v[:, 0] - v[:, -1]
    quanto = np.sqrt((asse ** 2).sum(-1))
    lungo = (v * (asse / np.maximum(quanto, 1e-6)[:, None])[:, None]).sum(-1)
    ripido = np.abs(np.diff(lungo, axis=1)).max(1) / np.maximum(quanto, 1e-6) / q
    forti = quanto > 0.25
    return float(np.median(quanto)), float(np.median(ripido[forti])) if forti.sum() > 0.1 * len(c) else 0.0


def trova(bgr: np.ndarray, misura_px: float | None = None) -> tuple[list[Trovato], Tavolo]:
    """Tutti i pezzi di una foto. `misura_px`: lato tipico di un pezzo, se già noto da altre foto."""
    piccola, strati, scala, lato = _occhiata(bgr, misura_px)
    x = spazio_colore(piccola)
    tav = _impara_tavolo(x, scala, strati, lato)
    _rafforza(strati, _distanza(x, tav), lato)
    pieno = np.minimum(strati[FACCIA] + strati[DORSO], 1)
    gruppi, vivi, attese, scatole = _dividi(strati, pieno)
    h, w = gruppi.shape
    vicini = _si_toccano(gruppi, pieno)
    trovati: list[Trovato] = []
    for k, attesa, (sy, sx) in zip(vivi, attese, scatole, strict=True):
        y0, x0 = max(sy.start - 3, 0), max(sx.start - 3, 0)
        zona = np.s_[y0:min(sy.stop + 3, h), x0:min(sx.stop + 3, w)]
        qui = gruppi[zona]
        # fuori dal pezzo ma non di un altro: lì la sfumatura del bordo è sua
        solo = np.where((qui == k) | (qui == 0), pieno[zona], 0)
        quanto = float((qui == k).sum()) / attesa
        tocca = _ai_margini((sy, sx), gruppi.shape)
        if quanto < (0.25 if tocca else 0.45):
            continue
        c = _sagoma(solo, attesa)
        if c is None:
            continue
        t = _misura(bgr, (c + (x0, y0) + 0.5) / scala - 0.5, scala)
        if t is None:
            continue
        t.bordo_foto = tocca and _al_bordo(t.contorno, bgr.shape)
        t.attaccato = k in vicini
        d, f = strati[DORSO][zona][qui == k].mean(), strati[FACCIA][zona][qui == k].mean()
        t.rovescio = bool(d > 0.7 and f < 0.3)
        if not t.bordo_foto:
            t.dubbio = "uniti" if quanto > 1.6 else _che_non_va(solo, c, t.contorno)
        trovati.append(t)
    return trovati, tav


def _che_non_va(pieno: np.ndarray, c: np.ndarray, contorno: np.ndarray) -> str:
    """Perché di questo contorno non ci si può fidare: "" se sembra buono."""
    n = 1.5 * _normali(c)
    pieno = pieno.astype(np.float32)
    dentro, fuori = (cv2.remap(pieno, *p.astype(np.float32).T[..., None], cv2.INTER_LINEAR) for p in (c - n, c + n))
    if np.mean(dentro - fuori < 0.5) > 0.12:
        return "bordo"
    f = analizza(contorno)
    return "forma" if f is None or f.qualita < 0.05 else ""


def _si_toccano(gruppi: np.ndarray, pieno: np.ndarray) -> set[int]:
    """I pezzi attaccati a un altro, almeno per un tratto."""
    conta: dict[tuple[int, int], int] = {}
    for a, b, p in ((gruppi[:, :-1], gruppi[:, 1:], np.minimum(pieno[:, :-1], pieno[:, 1:])),
                    (gruppi[:-1], gruppi[1:], np.minimum(pieno[:-1], pieno[1:]))):
        k = (a != b) & (a > 0) & (b > 0) & (p > 0.5)
        for i, j in zip(a[k].tolist(), b[k].tolist(), strict=True):
            conta[min(i, j), max(i, j)] = conta.get((min(i, j), max(i, j)), 0) + 1
    return {x for coppia, v in conta.items() if v >= 2 for x in coppia}


def _al_bordo(c: np.ndarray, forma: tuple) -> bool:
    h, w = forma[:2]
    return bool(c[:, 0].min() < 4 or c[:, 1].min() < 4 or c[:, 0].max() > w - 5 or c[:, 1].max() > h - 5)


def _misura(bgr: np.ndarray, c: np.ndarray, scala: float) -> Trovato | None:
    """Il pezzo nelle coordinate della foto intera, con quanto è nitido e quanto stacca dal tavolo."""
    giro = float(np.hypot(*np.diff(np.vstack([c, c[:1]]), axis=0).T).sum())
    c = ricampiona(c, max(int(giro / 1.5), 60), chiuso=True)
    a = area(c)
    if a < 64:
        return None
    y0, x0 = np.maximum(np.floor(c.min(0)[::-1]).astype(int) - 12, 0)
    y1, x1 = np.minimum(np.ceil(c.max(0)[::-1]).astype(int) + 13, bgr.shape[:2])
    contrasto, nitidezza = _stacco(bgr[y0:y1, x0:x1], c - (x0, y0), max(4.0, 1.5 / scala))
    return Trovato(c, c.mean(0), float(a), nitidezza=nitidezza, contrasto=contrasto)


# --- il tavolo ---------------------------------------------------------------------------------

def spazio_colore(bgr: np.ndarray) -> np.ndarray:
    """(luminosità, rosso-verde, blu-verde) in logaritmi: un'ombra sposta quasi solo la prima."""
    return _tre(np.log(bgr.astype(np.float32) + 10.0))


def _tre(v: np.ndarray) -> np.ndarray:
    """Da logaritmi BGR a (luminosità, rosso-verde, blu-verde)."""
    return np.stack([v.mean(-1), v[..., 2] - v[..., 1], v[..., 0] - v[..., 1]], -1)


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
            v = sfuma(x[..., i] * x[..., j]) / peso - media[..., i] * media[..., j]
            cov[..., i, j] = cov[..., j, i] = v
    return media, cov


def _impara_tavolo(x: np.ndarray, scala: float, strati: np.ndarray, lato: float) -> Tavolo:
    """Com'è il tavolo attorno a ogni pezzo: i colori dei punti dove l'occhio non vede né pezzi né cartone."""
    pieno = strati[FACCIA] + strati[DORSO]
    m = cv2.erode(((pieno < 0.1) & (strati[FIANCO] < 0.3)).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    piano = np.diag(np.array([0.035, 0.022, 0.022], np.float32) ** 2)
    for giro in range(2):       # la seconda volta senza le macchie strane, che del tavolo non sono
        media, cov = _momenti(x, m, 0.9 * lato)
        maglia = (media.shape[1] / m.shape[1] * scala, media.shape[0] / m.shape[0] * scala)
        tav = Tavolo(media, np.linalg.inv(cov + piano), scala, maglia, float(m.mean()))
        if giro == 0:
            m &= _distanza(x, tav) < 4
    return tav


def _distanza(x: np.ndarray, tav: Tavolo) -> np.ndarray:
    """Quante "deviazioni" separano ogni punto (nello spazio dei colori) dal tavolo che ha intorno, ombre perdonate."""
    d = x.shape[1::-1]
    z = x - cv2.resize(tav.media, d, interpolation=cv2.INTER_LINEAR)
    i = tav.inversa.reshape(*tav.inversa.shape[:2], 9)[..., [0, 1, 2, 4, 5, 8]]
    aa, ab, ac, bb, bc, cc = cv2.split(cv2.resize(i[..., :3], d)) + cv2.split(cv2.resize(i[..., 3:], d))
    a, b, c = cv2.split(z)
    # un'ombra vale -t sulla luminosità, con 0 <= t <= OMBRA: si sceglie la t che avvicina di più
    t = np.clip(-(a + (ab * b + ac * c) / np.maximum(aa, 1e-6)), 0, OMBRA)
    a = a + t
    q = aa * a * a + bb * b * b + cc * c * c + 2 * (ab * a * b + ac * a * c + bc * b * c)
    return np.sqrt(np.maximum(q, 0) + 1.5 * (t / OMBRA) ** 2)


def _rafforza(strati: np.ndarray, distanza: np.ndarray, lato: float) -> None:
    """Corregge l'occhio dove il colore non lascia dubbi: succede sulle illustrazioni a zone nette.

    Solo a macchie larghe: sull'orlo dei pezzi c'è il fianco, che del tavolo non ha il colore ma non è faccia.
    """
    pieno = np.clip(strati[FACCIA] + strati[DORSO], 0.002, 0.998)
    # dove l'occhio esita e il colore non è quello del tavolo, c'è un pezzo
    sicuro = 1 / (1 + (1 - pieno) / pieno * np.exp(-SPINTA * np.clip((distanza - 3) / 2, 0, 1)))
    esita = (sicuro > 0.5) & (pieno < 0.5)
    k = _chiazze(esita & (strati[FIANCO] < 0.5), max(3, round(0.1 * lato) | 1))
    # nelle fessure strette ci vuole di più: un colore che col tavolo non c'entra niente, e nessun cartone attorno
    k |= _chiazze(esita & (distanza > LONTANO) & (strati[FIANCO] < POCO), 3)
    strati[FACCIA][k] = np.maximum(strati[FACCIA], sicuro - strati[DORSO])[k]
    # dove il colore è quello del tavolo in mezzo a una stampa tutta diversa, c'è un incavo
    dentro = (strati[NOCCIOLO] > 0.9).astype(np.float32)
    s = 0.25 * lato
    peso = cv2.GaussianBlur(dentro, (0, 0), s) + 1e-6
    tipica = cv2.GaussianBlur(dentro * np.minimum(distanza, 12), (0, 0), s) / peso
    diversa = cv2.GaussianBlur(dentro * (distanza > 4), (0, 0), s) / peso
    quota = distanza / np.maximum(tipica, 1)
    k = _chiazze((quota < 0.35) & (distanza < VICINO) & (diversa > 0.94) & (pieno > 0.5), 3)
    strati[:3, k] *= np.clip(quota[k], 0, 1)


def _chiazze(m: np.ndarray, r: int) -> np.ndarray:
    """Le parti di una maschera larghe almeno r punti, con un punto o due di margine."""
    aperta = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
    return cv2.dilate(aperta, np.ones((3, 3), np.uint8), iterations=2) > 0


def faccia(bgr: np.ndarray, contorno: np.ndarray, sporge: np.ndarray, tav: Tavolo
           ) -> tuple[np.ndarray, np.ndarray]:
    """Il bordo della faccia stampata, sapendo quanto cartone si deve vedere su ogni lato.

    `contorno`: il bordo trovato nella foto; `sporge`: spostamento (pixel) della base verso il telefono.
    Lungo ogni normale si cercano insieme i due passaggi stampa-cartone e cartone-tavolo, che devono
    distare esattamente quanto dice la geometria. L'occhio sbaglia in proporzione al pezzo: anche quanto
    lontano si cerca, e la fiducia nel punto di partenza, sono in proporzione. Restituisce (bordo,
    larghezza del cartone in ogni punto).
    """
    lato = float(np.sqrt(abs(area(contorno))))
    n = max(len(contorno), 700)
    c = ricampiona(contorno, n, chiuso=True)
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

    for raggio, liscio in ((np.clip(0.024 * lato, 1.2, 3.5), 2.5), (np.clip(0.017 * lato, 0.8, 2.5), 1.5)):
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
        costo += FIDUCIA * (prove / lato) ** 2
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

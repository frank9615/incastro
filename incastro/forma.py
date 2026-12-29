"""La forma dei pezzi: contorno, quattro angoli, quattro lati, e quanto due lati combaciano.

Convenzioni. Le coordinate sono quelle dell'immagine (x a destra, y in basso). Il contorno gira
in senso orario a vedersi, quindi l'interno del pezzo sta a destra di chi lo percorre. I lati
seguono lo stesso giro: il lato i va dall'angolo i all'angolo i+1. Nel riferimento di un lato
l'asse x va da un angolo all'altro e y è positivo verso l'esterno: una sporgenza ha y > 0.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations

import cv2
import numpy as np

from .lavoro import mappa

DRITTO, SPORGENZA, INCAVO = 0, 1, -1
IGNOTO = 9          # lato che la foto non mostra intero, o letto male
PUNTI_LATO = 64
PASSO = 0.01  # passo del contorno ricampionato, in unità di "lato" = radice dell'area
# Quanto un lato si scosta dalla retta fra i suoi angoli. Uno dritto quasi niente, una sporgenza o un incavo
# almeno 0,2. In mezzo c'è quello che resta di un incavo che la foto ha chiuso o di una sporgenza tagliata via.
PIATTO, VERO = 0.045, 0.13


@dataclass
class Forma:
    contorno: np.ndarray  # (M, 2) ricampionato, senso orario
    angoli: np.ndarray    # (4, 2)
    tipi: np.ndarray      # (4,) DRITTO / SPORGENZA / INCAVO / IGNOTO
    lunghezze: np.ndarray  # (4,) distanza fra gli angoli di ogni lato
    profili: np.ndarray   # (4, PUNTI_LATO, 2) nel riferimento "della sporgenza"
    qualita: float        # 0..1, quanto i quattro angoli sono convincenti
    lato: float           # radice dell'area del pezzo

    @property
    def n_dritti(self) -> int:
        return int((self.tipi == DRITTO).sum())


def ricampiona(punti: np.ndarray, n: int, chiuso: bool = False) -> np.ndarray:
    """n punti a distanza costante lungo una linea (o un contorno chiuso)."""
    p = np.vstack([punti, punti[:1]]) if chiuso else punti
    d = np.hypot(*np.diff(p, axis=0).T)
    s = np.concatenate([[0], np.cumsum(d)])
    t = np.linspace(0, s[-1], n + 1)[:-1] if chiuso else np.linspace(0, s[-1], n)
    return np.stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])], axis=1)


def area(punti: np.ndarray) -> float:
    """Area con segno: positiva se il giro è orario a vedersi (y in basso)."""
    x, y = punti[:, 0], punti[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def contorno_da_maschera(maschera: np.ndarray, alfa: np.ndarray | None = None) -> np.ndarray | None:
    """Il contorno esterno più grande, in senso orario.

    Con `alfa` (0..1, sfumata sul bordo) ogni punto viene spostato lungo la normale fino a dove
    alfa vale 0,5: precisione sotto il pixel.
    """
    contorni, _ = cv2.findContours(maschera.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contorni:
        return None
    c = max(contorni, key=cv2.contourArea)[:, 0, :].astype(np.float64)
    if len(c) < 24:
        return None
    if area(c) < 0:
        c = c[::-1]
    if alfa is None:
        return c
    lunghezza = np.hypot(*np.diff(np.vstack([c, c[:1]]), axis=0).T).sum()
    c = _liscia(ricampiona(c, max(int(lunghezza), 24), chiuso=True), 1.2)
    n = _normali(c)
    passi = np.arange(-2.5, 2.51, 0.5)
    mx = (c[:, 0, None] + n[:, 0, None] * passi).astype(np.float32)
    my = (c[:, 1, None] + n[:, 1, None] * passi).astype(np.float32)
    v = cv2.remap(alfa.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    sotto = v < 0.5
    primo = np.where(sotto.any(1), sotto.argmax(1), len(passi) - 1)
    spostamento = np.zeros(len(c))
    ok = sotto.any(1) & (primo > 0)
    i = np.nonzero(ok)[0]
    a, b = v[i, primo[i] - 1], v[i, primo[i]]
    spostamento[i] = passi[primo[i] - 1] + 0.5 * (a - 0.5) / np.maximum(a - b, 1e-6)
    return c + n * _liscia(spostamento[:, None], 1.0)


def _liscia(p: np.ndarray, sigma: float) -> np.ndarray:
    r = int(np.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    q = np.concatenate([p[-r:], p, p[:r]])
    return np.stack([np.convolve(q[:, j], k, "valid") for j in range(p.shape[1])], axis=1)


def _normali(p: np.ndarray, chiuso: bool = True) -> np.ndarray:
    """Normali verso l'esterno di un contorno orario."""
    t = np.roll(p, -1, 0) - np.roll(p, 1, 0) if chiuso else np.gradient(p, axis=0)
    t /= np.maximum(np.hypot(t[:, 0], t[:, 1]), 1e-9)[:, None]
    return np.stack([t[:, 1], -t[:, 0]], axis=1)


def _retta(p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per ogni gruppo di punti (..., k, 2): centro, direzione principale, scarto dalla retta."""
    m = p.mean(-2)
    q = p - m[..., None, :]
    sxx, syy, sxy = (q[..., 0] ** 2).mean(-1), (q[..., 1] ** 2).mean(-1), (q[..., 0] * q[..., 1]).mean(-1)
    ang = 0.5 * np.arctan2(2 * sxy, sxx - syy)
    minore = 0.5 * (sxx + syy) - np.sqrt((0.5 * (sxx - syy)) ** 2 + sxy ** 2)
    return m, np.stack([np.cos(ang), np.sin(ang)], -1), np.sqrt(np.maximum(minore, 0))


def _candidati(c: np.ndarray, quanti: int = 22):
    """Punti del contorno che sembrano angoli: due bracci dritti a circa 90 gradi, convessi."""
    n = len(c)
    idx = np.arange(n)[:, None]
    dopo = c[(idx + np.arange(2, 14)) % n]
    prima = c[(idx - np.arange(2, 14)) % n]
    ma, da, ra = _retta(dopo)
    mb, db, rb = _retta(prima)
    da *= np.sign(((dopo[:, -1] - dopo[:, 0]) * da).sum(-1, keepdims=True) + 1e-12)
    db *= np.sign(((prima[:, -1] - prima[:, 0]) * db).sum(-1, keepdims=True) + 1e-12)
    cos = np.clip((da * db).sum(-1), -1, 1)
    # giro orario: a un angolo convesso si svolta a destra
    convesso = (-db[:, 0]) * da[:, 1] - (-db[:, 1]) * da[:, 0]
    ang = np.degrees(np.arccos(cos))
    scarto = np.sqrt((ra ** 2 + rb ** 2) / 2) / PASSO  # in passi del contorno
    # dal bordo di un incavo parte un braccio che curva subito; da un angolo vero, due bracci lunghi
    lungo = np.maximum(_retta(c[(idx + np.arange(2, 25)) % n])[2], _retta(c[(idx - np.arange(2, 25)) % n])[2]) / PASSO
    voto = -0.5 * ((ang - 90) / 17) ** 2 - 0.5 * (scarto / 0.9) ** 2 - 0.5 * (lungo / 1.8) ** 2
    voto[convesso <= 0] = -1e6
    ordine, scelti = np.argsort(-voto), []
    for i in ordine:
        if voto[i] < -30 or len(scelti) >= quanti:
            break
        if all(min(abs(i - j), n - abs(i - j)) > 7 for j in scelti):
            scelti.append(int(i))
    # incrocio delle due rette: l'angolo vero, senza lo smusso
    punti = []
    for i in scelti:
        d = da[i, 0] * db[i, 1] - da[i, 1] * db[i, 0]
        w = mb[i] - ma[i]
        t = (w[0] * db[i, 1] - w[1] * db[i, 0]) / d if abs(d) > 1e-6 else 0
        x = ma[i] + t * da[i]
        punti.append(x if np.hypot(*(x - c[i])) < 0.06 else c[i])
    return np.array(scelti), np.array(punti).reshape(-1, 2), voto[scelti] if scelti else np.zeros(0)


@lru_cache(maxsize=64)
def _quaterne(n: int) -> np.ndarray:
    return np.array(list(combinations(range(n), 4)))


def _quattro_angoli(c: np.ndarray, misure: tuple[float, float] | None, attesi: np.ndarray | None = None):
    """Sceglie fra i candidati i quattro che formano il rettangolo migliore.

    Con `attesi` (dove stavano gli angoli prima di un ritocco del contorno) prende i candidati più vicini.
    """
    idx, p, voto = _candidati(c)
    if len(idx) < 4:
        return None
    if attesi is not None:
        d = np.hypot(p[:, None, 0] - attesi[:, 0], p[:, None, 1] - attesi[:, 1])
        k = d.argmin(0)
        if len(set(k.tolist())) == 4 and d.min(0).max() < 0.06 and (np.diff(np.roll(idx[k], -int(idx[k].argmin()))) > 0).all():
            return idx[k], p[k], 0.0
    ordine = np.argsort(idx)
    idx, p, voto = idx[ordine], p[ordine], voto[ordine]
    # Costo di ogni coppia di candidati consecutivi. Da un angolo vero il bordo parte lungo il lato;
    # dallo spigolo di una sporgenza parte di traverso.
    k = np.arange(4, 17, 2)
    avanti, indietro = c[(idx[:, None] + k) % len(c)] - p[:, None], c[(idx[:, None] - k) % len(c)] - p[:, None]
    corda = p[None] - p[:, None]
    dist = np.maximum(np.hypot(corda[..., 0], corda[..., 1]), 1e-9)
    corda /= dist[..., None]
    fuori = np.stack([corda[..., 1], -corda[..., 0]], -1)
    alza0 = np.abs(np.einsum("ikx,ijx->ijk", avanti, fuori)).max(-1)
    alza1 = np.abs(np.einsum("jkx,ijx->ijk", indietro, fuori)).max(-1)
    coppia = np.minimum(0.5 * (alza0 / 0.045) ** 2, 9) + np.minimum(0.5 * (alza1 / 0.045) ** 2, 9)
    coppia[(dist < 0.45) | (dist > 1.9)] += 30
    comb = _quaterne(len(idx))
    costo = sum(coppia[comb[:, a], comb[:, (a + 1) % 4]] for a in range(4)) - 0.5 * voto[comb].sum(1)
    if len(costo) > 400:  # il resto dei conti solo per le quaterne che possono vincere
        tieni = np.argpartition(costo, 400)[:400]
        comb, costo = comb[tieni], costo[tieni]
    q = p[comb]
    d = np.roll(q, -1, 1) - q
    lung = np.maximum(np.hypot(d[..., 0], d[..., 1]), 1e-9)
    u = d / lung[..., None]
    ang = np.degrees(np.arccos(np.clip(-(u * np.roll(u, 1, 1)).sum(-1), -1, 1)))
    x, y = q[..., 0], q[..., 1]
    sup = 0.5 * ((x * np.roll(y, -1, 1)).sum(1) - (y * np.roll(x, -1, 1)).sum(1))
    punti = -costo - 0.5 * (((ang - 90) / 8.0) ** 2).sum(1)
    log = np.log(lung)
    punti -= 0.5 * ((log[:, 0] - log[:, 2]) / 0.10) ** 2 + 0.5 * ((log[:, 1] - log[:, 3]) / 0.10) ** 2
    punti -= 0.5 * (np.log(np.maximum(sup, 1e-3)) / 0.22) ** 2
    if misure is not None:
        a, b = np.log(misure)
        dritto = ((log - (a, b, a, b)) ** 2).sum(1)
        girato = ((log - (b, a, b, a)) ** 2).sum(1)
        punti -= 0.5 / 0.10 ** 2 * np.minimum(dritto, girato)
    k = int(np.argmax(punti))
    return idx[comb[k]], p[comb[k]], float(punti[k])


def _tipo(profondo: np.ndarray) -> int:
    """Dritto, sporgenza o incavo; ignoto se non è chiaramente nessuno dei tre."""
    alto = np.abs(profondo).max()
    if alto < PIATTO:
        return DRITTO
    if alto < VERO or np.quantile(np.abs(profondo), 0.82) < 0.055:
        return IGNOTO
    return SPORGENZA if profondo.max() > -profondo.min() else INCAVO


def analizza(contorno: np.ndarray, misure: tuple[float, float] | None = None,
             prima: Forma | None = None) -> Forma | None:
    """Dal contorno alla forma. `misure` = (larghezza, altezza) tipiche di una casella, se note.

    `prima`: la forma dello stesso pezzo con un contorno quasi uguale; gli angoli restano quelli.
    """
    lato = float(np.sqrt(abs(area(contorno))))
    if lato < 8:
        return None
    if area(contorno) < 0:
        contorno = contorno[::-1]
    perimetro = np.hypot(*np.diff(np.vstack([contorno, contorno[:1]]), axis=0).T).sum() / lato
    c = ricampiona(contorno / lato, int(round(perimetro / PASSO)), chiuso=True)
    scelta = _quattro_angoli(c, None if misure is None else (misure[0] / lato, misure[1] / lato),
                             None if prima is None else prima.angoli / lato)
    if scelta is None:
        return None
    idx, angoli, punti = scelta
    tipi, lunghezze, profili = np.zeros(4, int), np.zeros(4), np.zeros((4, PUNTI_LATO, 2))
    for i in range(4):
        a, b = angoli[i], angoli[(i + 1) % 4]
        i0, i1 = idx[i], idx[(i + 1) % 4]
        if i1 <= i0:
            i1 += len(c)
        # vicino all'angolo il contorno è smussato: ci si arriva in linea retta
        tratto = np.vstack([a, c[np.arange(i0 + 2, i1 - 1) % len(c)], b])
        L = float(np.hypot(*(b - a)))
        u = (b - a) / L
        fuori = np.array([u[1], -u[0]])
        locale = np.stack([(tratto - a) @ u, (tratto - a) @ fuori], axis=1)
        tipi[i] = _tipo(ricampiona(locale, 100)[:, 1])
        if tipi[i] == INCAVO:
            locale = np.stack([L - locale[::-1, 0], -locale[::-1, 1]], axis=1)
        profili[i] = ricampiona(locale, PUNTI_LATO)
        lunghezze[i] = L
    return Forma(c * lato, angoli * lato, tipi, lunghezze * lato, profili * lato,
                 prima.qualita if punti == 0 and prima is not None else float(np.exp(min(punti, 0) / 12)), lato)


def misure_tipiche(forme: list[Forma | None]) -> tuple[float, float] | None:
    """Le due misure della casella (la maggiore e la minore), ricavate dai pezzi più chiari."""
    buone = [f for f in forme if f is not None and f.qualita > 0.6]
    if len(buone) < 8:
        return None
    coppie = np.array([[(f.lunghezze[0] + f.lunghezze[2]) / 2, (f.lunghezze[1] + f.lunghezze[3]) / 2] for f in buone])
    return float(np.median(coppie.max(1))), float(np.median(coppie.min(1)))


def _uno(a: tuple) -> Forma | None:
    contorno, misure, prima, spinta = a
    if contorno is None:
        return None
    if spinta:
        contorno = allarga(contorno, spinta)
    return analizza(contorno, misure, prima) or prima


def analizza_tutti(contorni: list[np.ndarray | None]) -> list[Forma | None]:
    """Due passaggi: il secondo conosce la misura tipica delle caselle e non prende più per angolo
    il bordo di un incavo."""
    prima = mappa(_uno, [(c, None, None, 0) for c in contorni], insieme=32)
    misure = misure_tipiche(prima)
    if misure is None:
        return prima
    return mappa(_uno, [(c, misure, None, 0) for c in contorni], insieme=32)


def allarga(contorno: np.ndarray, d: float) -> np.ndarray:
    """Sposta il bordo di d verso fuori (d < 0: verso dentro), senza lasciare cappi negli angoli."""
    n = max(400, int(np.hypot(*np.diff(np.vstack([contorno, contorno[:1]]), axis=0).T).sum() / 1.5))
    c = ricampiona(contorno, n, chiuso=True)
    return senza_cappi(c + _normali(_liscia(c, 1.5)) * d)


def senza_cappi(c: np.ndarray, massimo: int = 26) -> np.ndarray:
    """Toglie gli anellini e le punte che nascono spostando i punti vicino a un angolo stretto."""
    n = len(c)
    passo = np.median(np.hypot(*(np.roll(c, -1, 0) - c).T))
    via = np.zeros(n, bool)
    for salto in range(4, massimo):
        vicino = np.nonzero(np.hypot(*(np.roll(c, -salto, 0) - c).T) < 0.30 * salto * passo)[0]
        for i in vicino:
            via[(i + np.arange(1, salto)) % n] = True
    return c[~via] if via.any() and via.sum() < n / 3 else c


def _ignora(forme: list[Forma | None], tagli: list[np.ndarray | None] | None) -> list[Forma | None]:
    """Segna come ignoti i lati che passano dove la foto finiva."""
    for f, t in zip(forme, tagli or [], strict=False):
        if f is None or t is None or not len(t):
            continue
        c = f.contorno
        k = [int(np.hypot(*(c - a).T).argmin()) for a in f.angoli]
        for i in range(4):
            a, b = k[i], k[(i + 1) % 4]
            lato = c[np.arange(a, b if b > a else b + len(c)) % len(c)]
            if len(lato) and np.hypot(*(lato[:, None] - t[None]).transpose(2, 0, 1)).min() < 0.04 * f.lato:
                f.tipi[i] = IGNOTO
    return forme


def combacia_tutti(contorni: list[np.ndarray | None], avanza=None, tagli: list[np.ndarray | None] | None = None
                   ) -> tuple[list[Forma | None], Combaci | None, float]:
    """Forma di tutti i pezzi e confronto di tutti i lati, dopo aver tolto il gioco fra i bordi.

    Un bordo misurato appena troppo in fuori (o in dentro) su tutti i pezzi falsa il confronto molto
    più del rumore: due lati che combaciano devono sovrapporsi. Il gioco si misura sulle coppie che si
    scelgono a vicenda e si divide a metà fra i due. Restituisce (forme, confronto, misura casella).

    `tagli`: per i pezzi che escono dalla foto, i punti del contorno dove la foto finisce.
    """
    dire = avanza or (lambda q: None)
    forme = _ignora(analizza_tutti(contorni), tagli)
    misure = misure_tipiche(forme)
    if misure is None:
        return forme, None, 0.0
    misura = float(np.sqrt(misure[0] * misure[1]))
    dire(0.5)
    campione = [f if k % max(1, len(forme) // 350) == 0 else None for k, f in enumerate(forme)]
    spinta = 0.0
    for giro in range(4):
        gioco = confronta_lati(campione if giro == 0 and len(forme) < 700 else forme, misura).gioco
        if abs(gioco) < 0.0025:
            break
        spinta -= gioco / 2
        forme = _ignora(mappa(_uno, [(None if f is None else c, misure, f, spinta * misura)
                                     for c, f in zip(contorni, forme, strict=True)], insieme=32), tagli)
        campione = forme
        dire(0.5 + 0.1 * (giro + 1))
    return forme, confronta_lati(forme, misura), misura


@dataclass
class Combaci:
    """Quanto combaciano una sporgenza e un incavo: matrice degli scarti, in unità di `misura`."""
    sporgenze: np.ndarray  # (S, 2) pezzo, lato
    incavi: np.ndarray     # (I, 2) pezzo, lato
    scarto: np.ndarray     # (S, I) scarto medio quadratico
    gioco: float           # di quanto i due bordi si sormontano (positivo = contorni troppo larghi)


def confronta_lati(forme: list[Forma | None], misura: float, gioco: float | None = None) -> Combaci:
    """Confronta ogni sporgenza con ogni incavo.

    Lo scarto è quello che resta dopo aver concesso un piccolo spostamento, una piccola rotazione e
    un gioco uniforme fra i bordi: sono gli errori normali di una foto, non differenze di forma.
    """
    sp, inc = [], []
    for k, f in enumerate(forme):
        if f is not None:
            sp += [(k, i) for i in range(4) if f.tipi[i] == SPORGENZA]
            inc += [(k, i) for i in range(4) if f.tipi[i] == INCAVO]
    sp, inc = np.array(sp, int).reshape(-1, 2), np.array(inc, int).reshape(-1, 2)
    if not len(sp) or not len(inc):
        return Combaci(sp, inc, np.zeros((len(sp), len(inc)), np.float32), 0.0)
    P = np.stack([forme[k].profili[i] for k, i in sp]) / misura
    Q = np.stack([forme[k].profili[i] for k, i in inc]) / misura
    if gioco is None:
        # primo giro senza sapere il gioco, poi lo si stima dalle coppie che si scelgono a vicenda
        d, g = _scarti(P, Q, 0.0, 0.05)
        a, b = d.argmin(1), d.argmin(0)
        reciproche = np.nonzero(b[a] == np.arange(len(a)))[0]
        gioco = float(np.median(g[reciproche, a[reciproche]])) if len(reciproche) > 20 else 0.0
    d, _ = _scarti(P, Q, gioco, 0.006)
    return Combaci(sp, inc, d, gioco)


def _scarti(P: np.ndarray, Q: np.ndarray, g0: float, sg: float) -> tuple[np.ndarray, np.ndarray]:
    n = P.shape[1]
    rumore = 0.008  # errore tipico di un punto del bordo, in frazioni di casella
    vincoli = np.diag([(rumore / 0.02) ** 2, (rumore / 0.02) ** 2, (rumore / 0.03) ** 2, (rumore / sg) ** 2])
    qx, qy = Q[..., 0].T.astype(np.float32), Q[..., 1].T.astype(np.float32)
    scarto = np.empty((len(P), len(Q)), np.float32)
    giochi = np.empty_like(scarto)
    for i, p in enumerate(P):
        nn = _normali(p, chiuso=False)
        c = p - p.mean(0)
        J = np.stack([nn[:, 0], nn[:, 1], c[:, 0] * nn[:, 1] - c[:, 1] * nn[:, 0], np.ones(n)], 1)
        K = np.linalg.solve(J.T @ J + vincoli, J.T)
        base = (p * nn).sum(1) + g0  # l'incavo sta "fuori" dalla sporgenza di circa g0
        r = base[:, None].astype(np.float32) - (nn[:, 0, None].astype(np.float32) * qx
                                                + nn[:, 1, None].astype(np.float32) * qy)
        x = K.astype(np.float32) @ r
        resto = r - J.astype(np.float32) @ x
        pena = (np.diag(vincoli)[:, None].astype(np.float32) * x * x).sum(0)
        scarto[i] = np.sqrt(((resto ** 2).sum(0) + pena) / n)
        giochi[i] = g0 - x[3]
    return scarto, giochi

"""Unisce le foto del tavolo in un solo piano e ricava da dove è stata scattata ognuna.

I pezzi stanno tutti su un piano: due foto che si sormontano sono legate da una trasformazione
prospettica. Si cercano i punti in comune, poi si sistemano insieme tutte le posizioni del telefono
(6 numeri a foto, più la focale) finché i punti tornano ovunque. Sapere dov'era il telefono serve
anche a togliere lo spessore dei pezzi, che di sbieco mostrano il cartone.

Il piano di riferimento è la faccia di sopra dei pezzi. Unità: `1` = un pixel della foto tipica.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.sparse import lil_matrix

SPESSORE = 0.107   # spessore di un pezzo in frazioni di casella (2 mm su 18,7), poi misurato sulle foto
LATO_PUNTI = 2000  # lato lungo della copia su cui si cercano i punti in comune


@dataclass
class Vista:
    """Una foto messa al suo posto: rotazione, posizione, focale."""
    larghezza: int
    altezza: int
    f: float
    k1: float = 0.0
    giro: np.ndarray = field(default_factory=lambda: np.zeros(3))   # vettore di rotazione
    t: np.ndarray = field(default_factory=lambda: np.array([0, 0, 1.0]))
    gruppo: int = 0

    @property
    def centro_foto(self) -> np.ndarray:
        return np.array([(self.larghezza - 1) / 2, (self.altezza - 1) / 2])

    @property
    def omografia(self) -> np.ndarray:
        """Dal piano dei pezzi alle coordinate normalizzate della foto (senza focale né distorsione)."""
        R = cv2.Rodrigues(self.giro)[0]
        return np.stack([R[:, 0], R[:, 1], self.t], 1)

    @property
    def telefono(self) -> np.ndarray:
        """(x, y) del punto del piano sotto il telefono e altezza."""
        R = cv2.Rodrigues(self.giro)[0]
        c = -R.T @ self.t
        return np.array([c[0], c[1], abs(c[2])])

    def verso_foto(self, p: np.ndarray) -> np.ndarray:
        q = np.asarray(p, float) @ self.omografia[:, :2].T + self.omografia[:, 2]
        u = q[..., :2] / q[..., 2:]
        r2 = (u ** 2).sum(-1, keepdims=True)
        return u * (1 + self.k1 * r2) * self.f + self.centro_foto

    def verso_piano(self, p: np.ndarray) -> np.ndarray:
        d = (np.asarray(p, float) - self.centro_foto) / self.f
        u = d
        for _ in range(4):
            u = d / (1 + self.k1 * (u ** 2).sum(-1, keepdims=True))
        Hi = np.linalg.inv(self.omografia)
        q = u @ Hi[:, :2].T + Hi[:, 2]
        return q[..., :2] / q[..., 2:]

    def cartone(self, centro: np.ndarray, spessore: float) -> np.ndarray:
        """Di quanto (pixel della foto) la base di un pezzo sporge verso il telefono rispetto alla faccia."""
        x, y, z = self.telefono
        centro = np.asarray(centro, float)
        base = centro - (centro - (x, y)) * spessore / (z + spessore)
        return self.verso_foto(base) - self.verso_foto(centro)

    def sbieco(self, centro: np.ndarray) -> float:
        """Tangente dell'angolo sotto cui si vede un punto del piano: 0 = dall'alto."""
        x, y, z = self.telefono
        return float(np.hypot(centro[0] - x, centro[1] - y) / z)


@dataclass
class Mosaico:
    viste: list[Vista | None]
    guadagni: np.ndarray            # (foto, 3) moltiplicatori BGR per pareggiare i colori
    errore: float = 0.0             # errore mediano sui punti in comune, in pixel
    gruppi: int = 1                 # tavoli separati (gruppi di foto che non si sormontano)
    avvisi: list[str] = field(default_factory=list)


def focale_pixel(exif: dict, larghezza: int, altezza: int) -> tuple[float, bool]:
    """Focale in pixel dai dati della foto; se mancano, quella tipica di un telefono."""
    eq = exif.get("focale35")
    diagonale = float(np.hypot(larghezza, altezza))
    if eq and 12 < eq < 300:
        return eq / 43.27 * diagonale, True
    return 27 / 43.27 * diagonale, False


def punti(bgr: np.ndarray, maschera: np.ndarray | None, massimo: int = 4500):
    """Punti riconoscibili di una foto (SIFT), solo sulla faccia dei pezzi."""
    s = min(1.0, LATO_PUNTI / max(bgr.shape[:2]))
    g = cv2.cvtColor(cv2.resize(bgr, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    m = None
    if maschera is not None:
        m = cv2.resize(maschera, g.shape[::-1], interpolation=cv2.INTER_NEAREST)
    kp, d = cv2.SIFT_create(nfeatures=massimo, contrastThreshold=0.012, edgeThreshold=14).detectAndCompute(g, m)
    if d is None or len(kp) < 8:
        return np.zeros((0, 2)), np.zeros((0, 128), np.float32)
    forti = np.argsort([-k.response for k in kp])  # i più riconoscibili per primi
    xy = (np.array([kp[i].pt for i in forti]) + 0.5) / s - 0.5
    d = d[forti]
    d = np.sqrt(d / np.maximum(d.sum(1, keepdims=True), 1e-6)).astype(np.float32)  # RootSIFT
    return xy, d


def _lega(a, b, dim) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Punti in comune fra due foto, coerenti con uno stesso piano: (punti a, punti b, omografia)."""
    (pa, da), (pb, db) = a, b
    if len(pa) < 20 or len(pb) < 20:
        return None
    # prodotto di matrici: i vicini esatti costano meno di un indice, con pochi blocchi
    g = da @ db.T
    i2 = np.argpartition(-g, 1, axis=1)[:, :2]
    v = np.take_along_axis(g, i2, 1)
    ordine = np.argsort(-v, 1)
    i2, v = np.take_along_axis(i2, ordine, 1), np.take_along_axis(v, ordine, 1)
    d1, d2 = np.sqrt(np.maximum(2 - 2 * v[:, 0], 0)), np.sqrt(np.maximum(2 - 2 * v[:, 1], 0))
    reciproco = g.argmax(0)[i2[:, 0]] == np.arange(len(pa))
    ok = np.nonzero((d1 < 0.80 * d2) & reciproco)[0]
    if len(ok) < 14:
        return None
    A, B = pa[ok], pb[i2[ok, 0]]
    soglia = max(dim) / 900
    H, m = cv2.findHomography(A.astype(np.float32), B.astype(np.float32), cv2.USAC_MAGSAC, soglia, maxIters=4000,
                              confidence=0.9999)
    if H is None:
        return None
    m = m.ravel() > 0
    if m.sum() < 14 or m.sum() < 6 + 0.22 * len(ok):
        return None
    # un'omografia vera fra due foto dello stesso tavolo non ribalta e non schiaccia
    det = np.linalg.det(H[:2, :2] / H[2, 2])
    if not 0.2 < det < 5:
        return None
    return A[m], B[m], H


def _scomponi(H: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Da un'omografia normalizzata a rotazione e posizione."""
    s = 2 / (np.linalg.norm(H[:, 0]) + np.linalg.norm(H[:, 1]))
    H = H * s * (1 if H[2, 2] > 0 else -1)
    r1, r2, t = H[:, 0], H[:, 1], H[:, 2]
    U, _, Vt = np.linalg.svd(np.stack([r1, r2, np.cross(r1, r2)], 1))
    R = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
    return cv2.Rodrigues(R)[0].ravel(), t


def unisci(punti_foto: list, dimensioni: list[tuple[int, int]], focali: list[tuple[float, bool]],
           avanza: Callable[[float], None] | None = None) -> Mosaico:
    """Trova come si sormontano le foto e mette ognuna al suo posto sul piano del tavolo.

    `punti_foto[i]` viene da `punti()`, `dimensioni[i]` = (larghezza, altezza).
    """
    n = len(punti_foto)
    legami: dict[tuple[int, int], tuple] = {}
    # prima con pochi punti per foto; quelle rimaste isolate si riprovano con tutti
    pochi = [(p[:1500], d[:1500]) for p, d in punti_foto]
    coppie = [(i, j) for i in range(n) for j in range(i + 1, n)]
    for giro, base in enumerate((pochi, punti_foto)):
        if giro:
            gruppi = _collegati(n, legami)
            if len(set(gruppi)) == 1:
                break
            coppie = [(i, j) for i, j in coppie if gruppi[i] != gruppi[j]]
        with ThreadPoolExecutor(4) as ex:
            for k, ((i, j), l) in enumerate(zip(coppie, ex.map(
                    lambda c, base=base: _lega(base[c[0]], base[c[1]], dimensioni[c[0]]), coppie), strict=True)):
                if l is not None:
                    legami[i, j] = l
                if avanza:
                    avanza(0.8 * (k + 1) / len(coppie))
    # gruppi di foto collegate fra loro
    vicini: dict[int, list] = {i: [] for i in range(n)}
    for (i, j), (a, _, _) in legami.items():
        vicini[i].append((len(a), j))
        vicini[j].append((len(a), i))
    viste: list[Vista | None] = [None] * n
    gruppo = 0
    rimasti = set(range(n))
    errori = []
    while rimasti:
        radice = max(rimasti, key=lambda i: sum(q for q, _ in vicini[i]))
        membri = [radice]
        f0 = float(np.median([focali[i][0] / np.hypot(*dimensioni[i]) for i in rimasti]))

        def nuova(i, gruppo=gruppo):
            w, h = dimensioni[i]
            f = focali[i][0] if focali[i][1] else f0 * np.hypot(w, h)
            return Vista(w, h, f, 0.0, np.zeros(3), np.array([0, 0, f]), gruppo)

        viste[radice] = nuova(radice)
        presi = {radice}
        while True:  # si aggiunge sempre la foto legata meglio a quelle già messe
            cand = [(q, i, j) for i in presi for q, j in vicini[i] if j not in presi]
            if not cand:
                break
            _, i, j = max(cand)
            a, b, _ = legami[min(i, j), max(i, j)]
            if i > j:
                a, b = b, a
            v = nuova(j)
            piano = viste[i].verso_piano(a)
            Hn, _ = cv2.findHomography(piano.astype(np.float64), ((b - v.centro_foto) / v.f).astype(np.float64), 0)
            v.giro, v.t = _scomponi(Hn)
            viste[j] = v
            presi.add(j)
            membri.append(j)
        if len(membri) > 1:
            errori.append(_sistema(viste, membri, legami, any(focali[i][1] for i in membri)))
        rimasti -= presi
        gruppo += 1
    if avanza:
        avanza(1.0)
    return Mosaico(viste, np.ones((n, 3)), float(np.median(errori)) if errori else 0.0, gruppo)


def _collegati(n: int, legami: dict) -> list[int]:
    capo = list(range(n))

    def su(i):
        while capo[i] != i:
            i = capo[i]
        return i

    for i, j in legami:
        capo[su(i)] = su(j)
    return [su(i) for i in range(n)]


def _sistema(viste: list, membri: list[int], legami: dict, focale_nota: bool, massimo: int = 90) -> float:
    """Aggiusta insieme tutte le foto di un gruppo: posizioni, rotazioni, focale, distorsione."""
    pos = {m: k for k, m in enumerate(membri)}
    rng = np.random.default_rng(0)
    I, J, A, B = [], [], [], []
    for (i, j), (a, b, _) in legami.items():
        if i in pos and j in pos:
            s = rng.permutation(len(a))[:massimo]
            I += [pos[i]] * len(s)
            J += [pos[j]] * len(s)
            A.append(a[s])
            B.append(b[s])
    I, J, A, B = np.array(I), np.array(J), np.concatenate(A), np.concatenate(B)
    n = len(membri)
    v0 = [viste[m] for m in membri]
    centri = np.array([v.centro_foto for v in v0])
    f_base = np.array([v.f for v in v0])
    zeta = float(np.median([v.t[2] for v in v0]))
    # normalizzo: piano in unità di `zeta`
    x0 = np.concatenate([[0.0, 0.0]] + [np.concatenate([v.giro, v.t / zeta]) for v in v0])
    a, b = (A - centri[I]) / f_base[I][:, None], (B - centri[J]) / f_base[J][:, None]

    def omografie(x):
        p = x[2:].reshape(n, 6)
        th = np.linalg.norm(p[:, :3], axis=1)[:, None, None]
        k = p[:, :3] / np.maximum(th[:, 0], 1e-12)
        K = np.zeros((n, 3, 3))
        K[:, 0, 1], K[:, 0, 2], K[:, 1, 2] = -k[:, 2], k[:, 1], -k[:, 0]
        K -= K.transpose(0, 2, 1)
        R = np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * (K @ K)
        return np.stack([R[:, :, 0], R[:, :, 1], p[:, 3:]], 2)

    def passa(H, Hi, i, j, u, f, k1):
        u = u / f
        w = u
        for _ in range(3):
            w = u / (1 + k1 * (w ** 2).sum(-1, keepdims=True))
        q = np.einsum("nij,nj->ni", Hi[i], np.concatenate([w, np.ones((len(w), 1))], 1))
        q = q / q[:, 2:]
        p = np.einsum("nij,nj->ni", H[j], q)
        p = p[:, :2] / p[:, 2:]
        return p * (1 + k1 * (p ** 2).sum(-1, keepdims=True)) * f

    fm = float(np.median(f_base))

    def residui(x):
        f, k1 = np.exp(x[0]), x[1]
        H = omografie(x)
        Hi = np.linalg.inv(H)
        r1 = (passa(H, Hi, I, J, a, f, k1) - b) * fm
        r2 = (passa(H, Hi, J, I, b, f, k1) - a) * fm
        # la prima foto fissa posizione e scala; focale e distorsione restano vicine a quelle dichiarate
        vincoli = np.concatenate([[x[0] / (0.02 if focale_nota else 0.15) * 3, x[1] / 0.02 * 3],
                                  (x[5:8] - x0[5:8]) * fm, [x[4] * fm]])
        return np.concatenate([r1.ravel(), r2.ravel(), vincoli])

    m = len(I)
    S = lil_matrix((4 * m + 6, len(x0)), dtype=np.int8)
    S[:, 0:2] = 1
    righe = np.arange(2 * m).reshape(m, 2)
    for base in (0, 2 * m):
        for c in range(6):
            for d in range(2):
                S[base + righe[:, d], 2 + 6 * I + c] = 1
                S[base + righe[:, d], 2 + 6 * J + c] = 1
    S[4 * m + 2:, 2:8] = 1
    x = x0
    for scala in (6.0, 2.0):
        x = least_squares(residui, x, jac_sparsity=S, loss="soft_l1", f_scale=scala, method="trf", x_scale="jac",
                          max_nfev=25, ftol=1e-5).x
    p = x[2:].reshape(n, 6)
    for k, v in enumerate(v0):
        v.f, v.k1 = float(f_base[k] * np.exp(x[0])), float(x[1])
        v.giro, v.t = p[k, :3].copy(), p[k, 3:] * zeta
    r = residui(x)[:4 * m].reshape(-1, 2)
    return float(np.median(np.hypot(r[:, 0], r[:, 1])))


def raddrizza(mos: Mosaico, forme: list[tuple[int, np.ndarray]]) -> None:
    """Corregge l'inclinazione rimasta usando i pezzi: sono tutti grandi uguali e hanno angoli retti.

    `forme`: per ogni pezzo (gruppo, angoli (4, 2) sul piano). Serve soprattutto con una foto sola, dove
    niente altro dice se il telefono era parallelo al tavolo.
    """
    for g in range(mos.gruppi):
        A = np.array([a for gg, a in forme if gg == g])
        membri = [v for v in mos.viste if v is not None and v.gruppo == g]
        if len(A) < 12 or not membri:
            continue
        c0 = A.reshape(-1, 2).mean(0)
        scala = float(np.abs(A - c0).max())
        P = (A - c0) / scala
        lato = np.median(np.hypot(*(np.roll(P, -1, 1) - P).reshape(-1, 2).T))
        ampiezza = float(np.ptp(P.mean(1), axis=0).max() / lato)

        def applica(x, q):
            return (q @ np.array([[1 + x[2], x[3]], [x[3], 1 - x[2]]])) / (1 + q @ x[:2])[..., None]

        def residui(x):
            q = applica(x, P)
            d = np.roll(q, -1, 1) - q
            L = np.hypot(d[..., 0], d[..., 1])
            u = d / L[..., None]
            cos = (u * np.roll(u, 1, 1)).sum(-1)
            sup = 0.5 * np.abs((q[..., 0] * np.roll(q[..., 1], -1, 1) - q[..., 1] * np.roll(q[..., 0], -1, 1)).sum(1))
            l = np.log(sup)
            return np.concatenate([(l - np.median(l)) / 0.10, cos.ravel() / 0.04, x[:2] / 0.15, x[2:] / 0.03])

        x = least_squares(residui, np.zeros(4), loss="soft_l1", f_scale=1.0).x
        if len(membri) > 1 or ampiezza < 4:
            x[:] *= 0.0 if len(membri) > 3 else 0.5  # con molte foto la geometria è già ben fissata
        if not np.any(x):
            continue
        # nuovo piano = applica(vecchio): si aggiorna ogni vista di conseguenza
        T = np.array([[1, 0, -c0[0]], [0, 1, -c0[1]], [0, 0, scala]]) / scala
        M = np.array([[1 + x[2], x[3], 0], [x[3], 1 - x[2], 0], [x[0], x[1], 1]])
        S = np.linalg.inv(T) @ M @ T
        for v in membri:
            v.giro, v.t = _scomponi(v.omografia @ np.linalg.inv(S))


def pareggia(mos: Mosaico, colori: list[tuple[int, int, np.ndarray, np.ndarray]]) -> None:
    """Guadagni di colore per foto, da pezzi visti in due foto: (foto i, foto j, colore i, colore j)."""
    n = len(mos.viste)
    if not colori:
        return
    A, y = np.zeros((len(colori) + n, n)), np.zeros((len(colori) + n, 3))
    for k, (i, j, ci, cj) in enumerate(colori):
        A[k, i], A[k, j] = 1, -1
        y[k] = np.log(np.maximum(cj, 4)) - np.log(np.maximum(ci, 4))
    A[len(colori):] = np.eye(n) * 0.5
    g = np.linalg.lstsq(A, y, rcond=None)[0]
    mos.guadagni = np.exp(np.clip(g - g.mean(0), -0.5, 0.5))

"""Quanto ogni pezzo somiglia a ogni casella della figura di riferimento, in tutte e quattro le rotazioni.

Gli angoli del pezzo dicono già come sta girato (a meno di quarti di giro) e dove cade nella casella:
resta da confrontare 4 x pezzi x caselle immagini piccole, con piccoli spostamenti. Tutto si riduce a
prodotti fra matrici, quindi anche mille pezzi contro mille caselle costano pochi secondi. Il confronto
si fa a metà risoluzione: perdona meglio i piccoli errori di posizione ed è quattro volte più svelto.

I colori della scatola non sono mai quelli della foto: prima si trovano da soli alcuni abbinamenti
sicuri (punti riconoscibili in comune), da quelli si impara come passare dagli uni agli altri.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .forma import Forma

R = 24            # pixel per casella nel confronto
BORDO = 10        # quanto si guarda oltre la casella (le sporgenze)
D = R + 2 * BORDO  # lato delle immagini confrontate


@dataclass
class Figura:
    """La figura di riferimento già raddrizzata sulla griglia: la casella (r, c) parte da (c*R, r*R)."""
    bgr: np.ndarray        # float32, con BORDO pixel in più tutto attorno
    righe: int
    colonne: int
    valida: np.ndarray     # 0..1: dove la figura è affidabile (fuori dal bordo no)


def raddrizza(immagine: np.ndarray, angoli: np.ndarray, righe: int, colonne: int, margine: float = 0.0) -> Figura:
    """Ritaglia la figura dai suoi quattro angoli (alto-sx, alto-dx, basso-dx, basso-sx)."""
    W, H = colonne * R, righe * R
    m = np.array([[0, 0], [W, 0], [W, H], [0, H]], np.float32) + BORDO - 0.5
    M = cv2.getPerspectiveTransform(m, np.asarray(angoli, np.float32))
    # quanti pixel di figura per pixel di griglia: se tanti, si sfoca prima di rimpicciolire
    lati = np.hypot(*(np.roll(angoli, -1, 0) - angoli).T)
    rid = max(lati[0] / W, lati[1] / H, lati[2] / W, lati[3] / H)
    im = immagine
    if rid > 1.3:
        im = cv2.GaussianBlur(im, (0, 0), 0.45 * rid)
    dim = (W + 2 * BORDO, H + 2 * BORDO)
    fuori = cv2.warpPerspective(im, M, dim, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    v = np.zeros((dim[1], dim[0]), np.float32)
    v[BORDO:-BORDO, BORDO:-BORDO] = 1
    return Figura(fuori, righe, colonne, v)


def tessera(img: np.ndarray, alfa: np.ndarray, origine: np.ndarray, scala: float, forma: Forma,
            giro: int) -> tuple[np.ndarray, np.ndarray]:
    """Il pezzo messo dritto come starebbe nella casella, con il lato `giro` in alto: (D, D, 3) e maschera."""
    a = (np.roll(forma.angoli, -giro, 0) - origine) * scala
    q = np.array([[0, 0], [R, 0], [R, R], [0, R]], float) + BORDO - 0.5
    M = _simile(a, q)
    s = np.sqrt(abs(np.linalg.det(M[:, :2])))
    if s < 0.75:
        k = 0.45 / s
        img = cv2.GaussianBlur(img, (0, 0), k)
    t = cv2.warpAffine(img, M, (D, D), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    m = cv2.warpAffine(alfa, M, (D, D), flags=cv2.INTER_AREA)
    return t.astype(np.float32), m


def _simile(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Similitudine che porta i punti a sui punti b (minimi quadrati), senza ribaltare."""
    ca, cb = a.mean(0), b.mean(0)
    x, y = (a - ca) @ [1, 1j], (b - cb) @ [1, 1j]
    z = (np.conj(x) @ y) / (np.conj(x) @ x)
    M = np.array([[z.real, -z.imag, 0], [z.imag, z.real, 0]])
    M[:, 2] = cb - M[:, :2] @ ca
    return M


def impronte(ritagli: list, forme: list[Forma | None]) -> tuple[np.ndarray, np.ndarray]:
    """Tutti i pezzi messi dritti nelle quattro rotazioni: colori (N, 4, D, D, 3) BGR e maschere (N, 4, D, D)."""
    T = np.zeros((len(forme), 4, D, D, 3), np.float32)
    M = np.zeros((len(forme), 4, D, D), np.float32)
    nucleo = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    for p, f in enumerate(forme):
        if f is None:
            continue
        img, alfa, o, s = ritagli[p]
        # il bordo tagliato è bianco e il fianco è cartone: non fanno parte della figura
        dentro = cv2.erode((alfa > 0.5).astype(np.uint8), nucleo, iterations=max(1, round(0.045 * R / 0.375)))
        img = _riempi(img, dentro)
        for g in range(4):
            T[p, g], M[p, g] = tessera(img, dentro.astype(np.float32), o, s, f, g)
    return T, M


def _riempi(img: np.ndarray, dentro: np.ndarray) -> np.ndarray:
    """Fuori dal pezzo ripete i colori del bordo, così rimpicciolire non mescola pezzo e tavolo."""
    f, m = img.astype(np.float32), dentro.astype(np.float32)
    fuori = f * m[..., None]
    peso = m.copy()
    out = f.copy()
    mancano = dentro == 0
    for s in (1.5, 4, 10):
        a = cv2.GaussianBlur(fuori, (0, 0), s)
        b = cv2.GaussianBlur(peso, (0, 0), s)
        ok = mancano & (b > 0.02)
        out[ok] = a[ok] / b[ok][:, None]
        mancano &= ~ok
    return out


def in_lab(bgr: np.ndarray) -> np.ndarray:
    v = np.clip(bgr, 0, 255).astype(np.float32) / 255
    return cv2.cvtColor(v.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(bgr.shape)


def distanze(T: np.ndarray, M: np.ndarray, F: np.ndarray, righe: int, colonne: int, spostamenti,
             kappa: float = 0.0, passo: int = R) -> tuple[np.ndarray, np.ndarray]:
    """Differenza media (per pixel) fra ogni pezzo in ogni giro e ogni casella, al miglior spostamento.

    T (N, 4, d, d, C) e F (H, W, C) sono nello stesso spazio; `passo` è la casella in pixel. `kappa` toglie
    in parte la differenza media di colore, che dipende dalla luce più che dal disegno.
    Restituisce (N, P, 4) e l'indice dello spostamento scelto.
    """
    N, _, lato, _, C = T.shape
    t = (T * M[..., None]).reshape(4 * N, -1)
    m = M.reshape(4 * N, -1)
    peso = np.maximum(m.sum(1), 1e-3)[:, None]
    q = np.einsum("ij,ij->i", t, T.reshape(4 * N, -1))[:, None] / peso
    st = t.reshape(4 * N, -1, C).sum(1)
    t, m = t / peso, m / peso
    meglio = np.full((4 * N, righe * colonne), np.inf, np.float32)
    quale = np.zeros_like(meglio, np.int16)
    b = max(abs(x) for x in spostamenti) + 1
    larga = cv2.copyMakeBorder(F, b, b, b, b, cv2.BORDER_REPLICATE)
    finestre = np.lib.stride_tricks.sliding_window_view(larga, (lato, lato), axis=(0, 1))  # (.., C, d, d)
    k = 0
    for dy in spostamenti:
        for dx in spostamenti:
            f = finestre[b + dy::passo, b + dx::passo][:righe, :colonne].transpose(0, 1, 3, 4, 2)
            f = f.reshape(righe * colonne, -1, C)
            d = q - 2 * (t @ f.reshape(len(f), -1).T) + m @ (f * f).sum(-1).T
            if kappa:
                for c in range(C):
                    d -= kappa * (st[:, c, None] / peso - m @ f[..., c].T) ** 2
            ok = d < meglio
            np.copyto(meglio, d, where=ok)
            np.copyto(quale, np.int16(k), where=ok)
            k += 1
    return (np.maximum(meglio, 0).reshape(N, 4, -1).transpose(0, 2, 1), quale.reshape(N, 4, -1).transpose(0, 2, 1))


def dimezza(X: np.ndarray) -> np.ndarray:
    """Metà risoluzione, sulle ultime due dimensioni spaziali (d, d) o (d, d, C)."""
    canali = X.shape[-1] == 3
    if not canali:
        X = X[..., None]
    X = X[..., : X.shape[-3] // 2 * 2, : X.shape[-2] // 2 * 2, :]
    Y = (X[..., ::2, ::2, :] + X[..., 1::2, ::2, :] + X[..., ::2, 1::2, :] + X[..., 1::2, 1::2, :]) / 4
    return Y if canali else Y[..., 0]


# --- colori: dai pezzi fotografati alla figura stampata ------------------------------------------

def _base(x: np.ndarray) -> np.ndarray:
    l, a, b = (x[..., 0] - 50) / 50, x[..., 1] / 50, x[..., 2] / 50
    return np.stack([np.ones_like(l), l, a, b, l * l, a * a, b * b, l * a, l * b, a * b,
                     l ** 3, l * l * a, l * l * b], -1).astype(np.float32)


def cambia_colori(x: np.ndarray, W: np.ndarray, blocco: int = 1 << 16) -> np.ndarray:
    y = np.empty(x.shape, np.float32)
    da, a = x.reshape(-1, 3), y.reshape(-1, 3)
    for i in range(0, len(da), blocco):     # a pezzetti: mille pezzi tutti insieme sarebbero un giga di conti
        a[i:i + blocco] = _base(da[i:i + blocco]) @ W
    return y


def cambia_pezzi(T: np.ndarray, W: np.ndarray) -> np.ndarray:
    """`cambia_colori` per i pezzi nei quattro giri: si calcola il primo, gli altri sono lo stesso girato."""
    y = np.empty(T.shape, np.float32)
    y[:, 0] = cambia_colori(T[:, 0], W)
    for g in (1, 2, 3):
        y[:, g] = np.rot90(y[:, g - 1], 1, (1, 2))
    return y


def impara_colori(da: np.ndarray, a: np.ndarray, pesi: np.ndarray | None = None) -> np.ndarray:
    """Trasformazione liscia (polinomio) che porta i colori `da` sui colori `a`, in Lab."""
    B = _base(da)
    P = B if pesi is None else B * pesi[:, None]
    n = len(da) if pesi is None else float(pesi.sum())
    return np.linalg.solve(P.T @ B + 1e-4 * n * np.eye(B.shape[1]), P.T @ a).astype(np.float32)


def trasporta(da: np.ndarray, a: np.ndarray, giri: int = 40, seme: int = 0) -> np.ndarray:
    """Sposta una nuvola di colori fino a darle la stessa distribuzione di un'altra.

    Non servono coppie: tutti i pezzi insieme hanno i colori di tutta la figura.
    """
    rng = np.random.default_rng(seme)
    x, q = da.astype(np.float64).copy(), np.linspace(0, 1, 257)
    for _ in range(giri):
        A = np.linalg.qr(rng.standard_normal((3, 3)))[0]
        u, v = x @ A, a @ A
        for c in range(3):
            da_q = np.quantile(u[:, c], q) + np.arange(257) * 1e-6
            u[:, c] = np.interp(u[:, c], da_q, np.quantile(v[:, c], q))
        x += 0.7 * (u @ A.T - x)
    return x


def colori_iniziali(TL: np.ndarray, M: np.ndarray, FL: np.ndarray, V: np.ndarray, seme: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seme)
    s, d = TL[:, 0][M[:, 0] > 0.95], FL[V > 0.5]
    s, d = s[rng.permutation(len(s))[:20000]], d[rng.permutation(len(d))[:20000]]
    return impara_colori(s, trasporta(s, d))


# --- dalla somiglianza alla probabilità -----------------------------------------------------------

S0, B0, KAPPA = 1.7, 0.017, 0.9     # tarati su 1000 pezzi veri contro la foto della loro scatola
DUBBIO = 0.02                       # quota di caselle dove la figura inganna (loghi, riflessi)
SPOSTAMENTI = range(-2, 3)          # in pixel a metà risoluzione: 2 pixel = 1/6 di casella


def disegno(T: np.ndarray, M: np.ndarray) -> np.ndarray:
    """Quanto è disegnato ogni pezzo: varianza dei colori (un pezzo di cielo vale quasi zero)."""
    N = len(T)
    m = M[:, 0].reshape(N, -1) + 1e-9
    x = T[:, 0].reshape(N, -1, 3)
    media = (x * m[..., None]).sum(1) / m.sum(1, keepdims=True)
    return (((x - media[:, None]) ** 2).sum(-1) * m).sum(1) / m.sum(1)


def energia_figura(T: np.ndarray, M: np.ndarray, FL: np.ndarray, righe: int, colonne: int) -> tuple[np.ndarray, np.ndarray]:
    """U (caselle, pezzi, giri) in nat e lo spostamento migliore (N, P, 4) di ogni confronto. T e FL in Lab."""
    d, quale = distanze(dimezza(T), dimezza(M), dimezza(FL), righe, colonne, SPOSTAMENTI, KAPPA, R // 2)
    u = d / (S0 + B0 * disegno(T, M))[:, None, None]
    u -= u.min((1, 2), keepdims=True)
    # una casella può essere coperta da un logo: oltre un certo punto la figura non dice più nulla
    tetto = np.log((1 - DUBBIO) / DUBBIO * righe * colonne * 4)
    u = -np.logaddexp(-u, -tetto)
    u[M[:, 0].reshape(len(M), -1).sum(1) < 20] = 0
    return u.transpose(1, 0, 2).astype(np.float32), quale

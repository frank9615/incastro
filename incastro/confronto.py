"""Quanto ogni pezzo somiglia a ogni casella della figura di riferimento, in tutte e quattro le rotazioni.

Gli angoli del pezzo dicono già come sta girato (a meno di quarti di giro) e dove cade nella casella:
resta da confrontare 4 x pezzi x caselle immagini piccole, con piccoli spostamenti. Tutto si riduce a
prodotti fra matrici, quindi anche mille pezzi contro mille caselle costano pochi secondi.

I colori della scatola non sono mai quelli della foto: prima si trovano da soli alcuni abbinamenti
sicuri (punti riconoscibili in comune), da quelli si impara come passare dagli uni agli altri.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .forma import Forma

R = 24            # pixel per casella nel confronto
BORDO = 9         # quanto si guarda oltre la casella (le sporgenze)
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


def distanze(T: np.ndarray, M: np.ndarray, F: np.ndarray, V: np.ndarray, righe: int, colonne: int,
             spostamenti=range(-4, 5, 2), kappa: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Differenza media (per pixel) fra ogni pezzo in ogni giro e ogni casella, al miglior spostamento.

    T (N, 4, D, D, C) e F (H, W, C) sono nello stesso spazio. Restituisce (N, P, 4) e lo spostamento scelto.
    """
    N, C = len(T), T.shape[-1]
    t = (T * M[..., None]).reshape(4 * N, -1)
    m = M.reshape(4 * N, -1)
    q = (T.reshape(4 * N, -1, C) ** 2).sum(-1) * m
    tc = [t.reshape(4 * N, -1, C)[..., c].copy() for c in range(C)]
    meglio = np.full((4 * N, righe * colonne), np.inf, np.float32)
    quale = np.zeros_like(meglio, np.int16)
    larga = cv2.copyMakeBorder(F, 8, 8, 8, 8, cv2.BORDER_REPLICATE)
    valida = cv2.copyMakeBorder(V, 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=0)
    finestre = np.lib.stride_tricks.sliding_window_view(larga, (D, D), axis=(0, 1))  # (.., C, D, D)
    finv = np.lib.stride_tricks.sliding_window_view(valida, (D, D))
    k = 0
    for dy in spostamenti:
        for dx in spostamenti:
            f = finestre[8 + dy::R, 8 + dx::R][:righe, :colonne].transpose(0, 1, 3, 4, 2).reshape(righe * colonne, -1, C)
            v = finv[8 + dy::R, 8 + dx::R][:righe, :colonne].reshape(righe * colonne, -1)
            fv = (f * v[..., None]).astype(np.float32)
            peso = m @ v.T
            # somma dei quadrati sui soli punti validi: Σ m v (t - f)²
            d = q @ v.T - 2 * (t @ fv.reshape(len(fv), -1).T) + m @ (fv * f).sum(-1).T
            if kappa:
                for c in range(C):
                    diff = tc[c] @ v.T - m @ fv[..., c].T
                    d -= kappa * diff ** 2 / np.maximum(peso, 1)
            d = d / np.maximum(peso, 1) + 1e6 * (peso < 0.35 * m.sum(1, keepdims=True))
            ok = d < meglio
            meglio[ok] = d[ok]
            quale[ok] = k
            k += 1
    return meglio.reshape(N, 4, -1).transpose(0, 2, 1), quale.reshape(N, 4, -1).transpose(0, 2, 1)


# --- colori: dai pezzi fotografati alla figura stampata ------------------------------------------

def _base(x: np.ndarray) -> np.ndarray:
    l, a, b = (x[..., 0] - 50) / 50, x[..., 1] / 50, x[..., 2] / 50
    return np.stack([np.ones_like(l), l, a, b, l * l, a * a, b * b, l * a, l * b, a * b,
                     l ** 3, l * l * a, l * l * b], -1).astype(np.float32)


def cambia_colori(x: np.ndarray, W: np.ndarray) -> np.ndarray:
    return (_base(x) @ W).astype(np.float32)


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

S0, B0, KAPPA = 1.9, 0.033, 0.9     # tarati su 1000 pezzi veri contro la foto della loro scatola
DUBBIO = 0.02                       # quota di caselle dove la figura inganna (loghi, riflessi)


def energia_figura(T: np.ndarray, M: np.ndarray, FL: np.ndarray, V: np.ndarray, righe: int, colonne: int,
                   spostamenti=range(-4, 5, 2)) -> tuple[np.ndarray, np.ndarray]:
    """U (caselle, pezzi, giri) in nat, e lo spostamento migliore di ogni confronto. T e FL sono in Lab."""
    d, quale = distanze(T, M, FL, V, righe, colonne, spostamenti, KAPPA)
    N = len(T)
    m = M[:, 0].reshape(N, -1) + 1e-9
    x = T[:, 0].reshape(N, -1, 3)
    media = (x * m[..., None]).sum(1) / m.sum(1, keepdims=True)
    var = (((x - media[:, None]) ** 2).sum(-1) * m).sum(1) / m.sum(1)
    u = d / (S0 + B0 * var)[:, None, None]
    u -= u.min((1, 2), keepdims=True)
    # una casella può essere coperta da un logo: oltre un certo punto la figura non dice più nulla
    tetto = np.log((1 - DUBBIO) / DUBBIO * righe * colonne * 4)
    u = -np.logaddexp(-u, -tetto)
    u[M[:, 0].reshape(N, -1).sum(1) < 20] = 0
    return u.transpose(1, 0, 2).astype(np.float32), quale

"""Continuità dei colori: due pezzi vicini hanno gli stessi colori ai due lati del taglio."""

from __future__ import annotations

import cv2
import numpy as np

from .forma import INCAVO, SPORGENZA, Combaci, Forma, _normali

DENTRO = 0.055  # quanto dentro il pezzo si legge il colore, in frazioni di casella


def in_lab(bgr: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(bgr.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)


def colori_lati(forma: Forma, bgr: np.ndarray, alfa: np.ndarray, origine, misura: float,
                dentro: float = DENTRO) -> np.ndarray:
    """(4, punti, 3) colori Lab appena dentro ogni lato, nello stesso ordine dei profili."""
    sig = max(0.022 * misura, 0.6)
    a = np.clip(alfa.astype(np.float32), 0, 1)
    # il bordo stampato è spesso sbiancato dal taglio: si guarda solo la parte interna
    a = cv2.erode(a, np.ones((3, 3), np.uint8), iterations=max(int(0.018 * misura), 1))
    lab = in_lab(bgr) * a[..., None]
    lab, peso = cv2.GaussianBlur(lab, (0, 0), sig), cv2.GaussianBlur(a, (0, 0), sig)
    lab /= np.maximum(peso, 1e-3)[..., None]
    fuori = np.zeros((4, forma.profili.shape[1], 3), np.float32)
    for i in range(4):
        p0, p1 = forma.angoli[i], forma.angoli[(i + 1) % 4]
        u = (p1 - p0) / max(np.hypot(*(p1 - p0)), 1e-9)
        n = np.array([u[1], -u[0]])
        q = forma.profili[i]
        verso = 1.0
        if forma.tipi[i] == INCAVO:  # il profilo è girato per combaciare: lo riporto sul pezzo
            L = np.hypot(*(p1 - p0))
            q = np.stack([L - q[:, 0], -q[:, 1]], 1)
            verso = -1.0
        punti = p0 + q[:, :1] * u + q[:, 1:] * n
        nn = _normali(punti, chiuso=False) * verso
        punti = punti - nn * dentro * misura - np.asarray(origine)
        fuori[i] = cv2.remap(lab, punti[:, 0].astype(np.float32)[None], punti[:, 1].astype(np.float32)[None],
                             cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0]
    return fuori


def confronta_colori(combaci: Combaci, colori: np.ndarray) -> np.ndarray:
    """(sporgenze, incavi): differenza media di colore lungo il taglio, in unità Lab.

    I punti agli estremi contano meno (gli angoli sono i più consumati). Dove il disegno è molto
    contrastato una differenza pesa meno, perché basta un piccolo spostamento a crearla.
    """
    A = colori[combaci.sporgenze[:, 0], combaci.sporgenze[:, 1]]
    B = colori[combaci.incavi[:, 0], combaci.incavi[:, 1]]
    n = A.shape[1]
    w = np.minimum(1.0, np.minimum(np.arange(n) + 1, n - np.arange(n)) / 5.0)
    w = (w / w.sum()).astype(np.float32)

    def ruvido(X):
        return (np.gradient(X, axis=1) ** 2).sum(-1)

    s2 = 9.0 + 2.0 * ruvido(A)
    pa = w / s2
    d = (pa[..., None] * A * A).sum((1, 2))[:, None] \
        - 2 * (pa[..., None] * A).reshape(len(A), -1) @ B.reshape(len(B), -1).T \
        + np.repeat(pa, 3, axis=1) @ (B * B).reshape(len(B), -1).T
    return np.sqrt(np.maximum(d, 0) * 9.0).astype(np.float32)


__all__ = ["SPORGENZA", "colori_lati", "confronta_colori", "in_lab"]

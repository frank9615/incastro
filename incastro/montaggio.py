"""Ricompone la figura finita con le foto dei pezzi, ognuno nella sua casella."""

from __future__ import annotations

import cv2
import numpy as np

from .forma import Forma


def pose(forme: list[Forma], pezzo: np.ndarray, giro: np.ndarray, righe: int, colonne: int,
         passaggi: int = 60) -> tuple[np.ndarray, np.ndarray]:
    """Posizione e rotazione di ogni pezzo sul piano del puzzle finito.

    I pezzi sono corpi rigidi: si cercano i nodi della griglia su cui gli angoli dei quattro pezzi
    vicini vanno più d'accordo. Restituisce (matrici 2x3 per casella, nodi (righe+1, colonne+1, 2)).
    """
    piene = np.nonzero(pezzo >= 0)[0]
    A = np.stack([np.roll(forme[pezzo[c]].angoli, -int(giro[c]), 0) for c in piene])
    # con giro r il lato in alto è il lato r, che parte dall'angolo r: angoli in ordine
    # alto-sinistra, alto-destra, basso-destra, basso-sinistra
    w = np.median(np.hypot(*(A[:, 1] - A[:, 0]).T))
    h = np.median(np.hypot(*(A[:, 3] - A[:, 0]).T))
    r, c = np.divmod(piene, colonne)
    ir = np.stack([r, r, r + 1, r + 1], 1)
    ic = np.stack([c, c + 1, c + 1, c], 1)
    nodi = np.stack(np.meshgrid(np.arange(colonne + 1) * w, np.arange(righe + 1) * h), -1).astype(float)
    centro = A.mean(1, keepdims=True)
    Q = A - centro
    for _ in range(passaggi):
        T = nodi[ir, ic]
        mt = T.mean(1, keepdims=True)
        D = T - mt
        ang = np.arctan2((Q[..., 0] * D[..., 1] - Q[..., 1] * D[..., 0]).sum(1), (Q * D).sum((1, 2)))
        co, si = np.cos(ang), np.sin(ang)
        Rm = np.stack([np.stack([co, -si], -1), np.stack([si, co], -1)], -2)
        messi = np.einsum("nij,nkj->nki", Rm, Q) + mt
        somma, conto = np.zeros_like(nodi), np.zeros(nodi.shape[:2])
        np.add.at(somma, (ir, ic), messi)
        np.add.at(conto, (ir, ic), 1)
        pieni = conto > 0
        nodi[pieni] = somma[pieni] / conto[pieni][:, None]
    M = np.zeros((righe * colonne, 2, 3))
    M[piene, :, :2] = Rm
    M[piene, :, 2] = (mt - np.einsum("nij,nkj->nki", Rm, centro))[:, 0]
    return M, nodi


def disegna(ritagli, M: np.ndarray, nodi: np.ndarray, pezzo: np.ndarray, px_casella: float,
            sfondo=(38, 34, 32)) -> tuple[np.ndarray, float, np.ndarray]:
    """La figura ricomposta. `ritagli(p)` dà (immagine BGR, alfa 0..1, origine xy) nelle coordinate del pezzo.

    Restituisce immagine, scala e origine: un punto (x, y) del piano finisce in (x, y) * scala + origine.
    """
    lato = float(np.median(np.hypot(*(nodi[:, 1:] - nodi[:, :-1]).reshape(-1, 2).T)))
    s = px_casella / lato
    margine = 0.35 * lato
    minimo, massimo = nodi.reshape(-1, 2).min(0) - margine, nodi.reshape(-1, 2).max(0) + margine
    W, H = np.ceil((massimo - minimo) * s).astype(int)
    tela = np.zeros((H, W, 3), np.float32)
    peso = np.zeros((H, W), np.float32)
    for c in np.nonzero(pezzo >= 0)[0]:
        img, alfa, origine = ritagli(int(pezzo[c]))
        h, w = alfa.shape
        T = np.vstack([M[c], [0, 0, 1]])
        A = np.array([[s, 0, -minimo[0] * s], [0, s, -minimo[1] * s], [0, 0, 1.0]]) @ T @ \
            np.array([[1, 0, origine[0]], [0, 1, origine[1]], [0, 0, 1.0]])
        ang = (A[:2] @ np.array([[0, w, w, 0], [0, 0, h, h], [1, 1, 1, 1.0]])).T
        x0, y0 = np.maximum(np.floor(ang.min(0)).astype(int), 0)
        x1, y1 = np.minimum(np.ceil(ang.max(0)).astype(int) + 1, (W, H))
        if x1 <= x0 or y1 <= y0:
            continue
        B = A[:2].copy()
        B[:, 2] -= (x0, y0)
        dim = (int(x1 - x0), int(y1 - y0))
        premolt = img.astype(np.float32) * alfa[..., None]
        if s < 0.7:  # niente scalettature quando si rimpicciolisce molto
            sig = 0.45 / s
            premolt, alfa = cv2.GaussianBlur(premolt, (0, 0), sig), cv2.GaussianBlur(alfa, (0, 0), sig)
        tela[y0:y1, x0:x1] += cv2.warpAffine(premolt, B, dim, flags=cv2.INTER_LINEAR)
        peso[y0:y1, x0:x1] += cv2.warpAffine(alfa.astype(np.float32), B, dim, flags=cv2.INTER_LINEAR)
    p = np.maximum(peso, 1e-3)[..., None]
    copertura = np.clip(peso, 0, 1)[..., None]
    img = tela / p * copertura + np.array(sfondo, np.float32) * (1 - copertura)
    return np.clip(img, 0, 255).astype(np.uint8), s, -minimo * s

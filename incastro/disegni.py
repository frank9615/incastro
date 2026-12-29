"""Quello che si vede nell'app: il puzzle ricomposto con le foto dei pezzi, la figura, le sagome numerate."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from . import montaggio, tavolo
from .raccolta import Raccolta
from .soluzione import Indizi, Montato, _scala, ritaglia

PX_CASELLA = 112


def sagoma(c: np.ndarray, fine: float) -> list[int]:
    """Un contorno con pochi punti, arrotondato: x, y, x, y..."""
    return np.round(cv2.approxPolyDP(c.astype(np.float32).reshape(-1, 1, 2), fine, True)).astype(int).ravel().tolist()


def scena_tavolo(r: Raccolta, t: tavolo.Tavolo) -> dict:
    """Le sagome dei pezzi sull'immagine unica del tavolo."""
    lato = r.casella * t.scala
    avvisi: dict[int, dict] = {a["pezzo"]: a for a in r.avvisi}
    pezzi = []
    for n, p in enumerate(r.pezzi):
        q = t.porta(p.gruppo, p.contorno)
        voce = {"n": n + 1, "c": np.round(t.porta(p.gruppo, p.centro)).astype(int).tolist(), "p": sagoma(q, 0.008 * lato)}
        if n in avvisi:
            voce["avviso"] = {"tipo": avvisi[n]["tipo"], "testo": avvisi[n]["testo"]}
        pezzi.append(voce)
    return {"larghezza": t.larghezza, "altezza": t.altezza, "livelli": t.livelli, "tessera": tavolo.TESSERA,
            "casella": round(lato, 1), "pezzi": pezzi}


def disegna_montato(r: Raccolta, ind: Indizi, m: Montato, immagine: np.ndarray, cartella: Path) -> dict:
    """Il puzzle finito, due volte nelle stesse coordinate: coi pezzi fotografati e con la figura.

    Scrive le tessere in `cartella/montato` e `cartella/figura` e restituisce le sagome di ogni casella.
    """
    s = PX_CASELLA / ind.misura
    ok = np.array([p >= 0 and ind.forme[p] is not None for p in m.pezzo])
    pezzo = np.where(ok, m.pezzo, -1)
    forme = [f and _scala(f, np.zeros(2), s) for f in ind.forme]
    M, nodi = montaggio.pose(forme, pezzo, m.giro, m.righe, m.colonne)
    ritagli = dict(zip(pezzo[ok].tolist(), ritaglia(r, PX_CASELLA * r.casella / ind.misura, quali=pezzo[ok].tolist()),
                       strict=True))

    def ritaglio(p):
        img, alfa, o, _ = ritagli[p]
        return img, alfa, o * s

    img, sc, orig = montaggio.disegna(ritaglio, M, nodi, pezzo, PX_CASELLA)
    dati = tavolo.piramide(img, cartella / "montato")
    # la figura stampata sulle stesse caselle: si passa dall'una all'altra senza che niente si muova
    q = np.array([nodi[0, 0], nodi[0, -1], nodi[-1, -1], nodi[-1, 0]]) * sc + orig
    A = cv2.getPerspectiveTransform(np.asarray(m.angoli, np.float32), q.astype(np.float32))
    rid = np.sqrt(abs(np.linalg.det(A[:2, :2])))
    fig = cv2.GaussianBlur(immagine, (0, 0), 0.4 / rid) if rid < 0.75 else immagine
    fig = cv2.warpPerspective(fig, A, (img.shape[1], img.shape[0]), flags=cv2.INTER_CUBIC,
                              borderMode=cv2.BORDER_REPLICATE)
    fuori = np.ones(img.shape[:2], np.uint8)
    cv2.fillPoly(fuori, [np.round(q).astype(np.int32)], 0)
    fig[fuori > 0] = (38, 34, 32)
    tavolo.piramide(fig, cartella / "figura")
    caselle = []
    for c in range(m.righe * m.colonne):
        i, j = divmod(c, m.colonne)
        nodo = np.array([nodi[i, j], nodi[i, j + 1], nodi[i + 1, j + 1], nodi[i + 1, j]]) * sc + orig
        voce = {"c": np.round(nodo.mean(0)).astype(int).tolist()}
        if m.pezzo[c] >= 0:
            voce |= {"n": int(m.pezzo[c]) + 1, "s": int(m.sicurezza[c])}
        if ok[c]:
            q = (forme[pezzo[c]].contorno @ M[c][:, :2].T + M[c][:, 2]) * sc + orig
            voce["p"] = sagoma(q, 0.9)
            # quanto va girato rispetto a come sta sul tavolo, in gradi, in senso orario
            voce["g"] = round(float(np.degrees(np.arctan2(M[c][1, 0], M[c][0, 0]))), 1)
        else:
            voce["p"] = np.round(nodo).astype(int).ravel().tolist()
        caselle.append(voce)
    return {**dati, "righe": m.righe, "colonne": m.colonne, "casella": PX_CASELLA, "caselle": caselle,
            "avanzati": [int(p) + 1 for p in m.avanzati]}


def foto_pezzo(r: Raccolta, n: int, px_casella: float = 300) -> bytes:
    """Un pezzo solo, grande, con lo sfondo trasparente (PNG)."""
    img, alfa, _, _ = ritaglia(r, px_casella, quali=[n])[0]
    return cv2.imencode(".png", np.dstack([img, np.round(alfa * 255).astype(np.uint8)]))[1].tobytes()

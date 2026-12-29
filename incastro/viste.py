"""Le immagini che Claude guarda: zone del puzzle a confronto con la figura, pezzi, candidati, tavolo.

Tutto è numerato come lo vede chi monta: pezzi da 1, righe e colonne da 1 in alto a sinistra.
"""

from __future__ import annotations

import json

import cv2
import numpy as np

from .progetto import Puzzle
from .raccolta import Raccolta
from .solutore import Solutore
from .soluzione import Indizi, Montato, _scala, ritaglia
from .tavolo import leggi_zona

GIALLO, ROSSO, BIANCO, NERO = (40, 215, 255), (60, 60, 255), (255, 255, 255), (20, 20, 20)
FONDO = (46, 42, 40)


def jpeg(img: np.ndarray, qualita: int = 88) -> bytes:
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, qualita])[1].tobytes()


def scritta(img: np.ndarray, testo: str, xy, grande: float = 0.6, colore=BIANCO, centro: bool = False) -> None:
    """Testo leggibile su qualunque sfondo."""
    (w, h), _ = cv2.getTextSize(testo, cv2.FONT_HERSHEY_SIMPLEX, grande, 1)
    x, y = int(xy[0]), int(xy[1])
    if centro:
        x, y = x - w // 2, y + h // 2
    cv2.putText(img, testo, (x, y), cv2.FONT_HERSHEY_SIMPLEX, grande, NERO, max(3, round(6 * grande)), cv2.LINE_AA)
    cv2.putText(img, testo, (x, y), cv2.FONT_HERSHEY_SIMPLEX, grande, colore, max(1, round(2 * grande)), cv2.LINE_AA)


def scena(puzzle: Puzzle, nome: str) -> dict:
    return json.loads(puzzle.file(f"{nome}.json").read_text(encoding="utf-8"))


def figura(puzzle: Puzzle, griglia: bool = False, massimo: int = 1800) -> tuple[bytes, float]:
    """La foto della scatola con gli angoli segnati. Restituisce anche la scala rispetto all'originale."""
    im, fig = puzzle.leggi_figura(), puzzle.dati["figura"]
    s = min(1.0, massimo / max(im.shape[:2]))
    im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    sol = puzzle.dati["soluzione"] or {}
    q = np.array(sol.get("angoli") if griglia and sol.get("angoli") else fig["angoli"], float) * s
    if griglia and sol.get("righe"):
        A = cv2.getPerspectiveTransform(
            np.array([[0, 0], [sol["colonne"], 0], [sol["colonne"], sol["righe"]], [0, sol["righe"]]], np.float32),
            q.astype(np.float32))
        for n, asse in ((sol["colonne"], 0), (sol["righe"], 1)):
            for k in range(n + 1):
                p = np.array([[k, 0], [k, sol["righe"]]] if asse == 0 else [[0, k], [sol["colonne"], k]], float)
                u = p @ A[:, :2].T + A[:, 2]
                u = np.round(u[:, :2] / u[:, 2:]).astype(int)
                cv2.line(im, u[0].tolist(), u[1].tolist(), GIALLO, 1, cv2.LINE_AA)
    cv2.polylines(im, [np.round(q).astype(np.int32)], True, ROSSO, 2, cv2.LINE_AA)
    for k, nome in enumerate(("1 alto-sx", "2 alto-dx", "3 basso-dx", "4 basso-sx")):
        cv2.circle(im, np.round(q[k]).astype(int).tolist(), 9, ROSSO, 2, cv2.LINE_AA)
        x = q[k][0] + (14 if k in (0, 3) else -110)
        scritta(im, nome, (x, q[k][1] + (24 if k < 2 else -14)))
    return jpeg(im), s


def _zona(puzzle: Puzzle, quale: str, m: dict, r0: int, c0: int, r1: int, c1: int, px: int) -> np.ndarray:
    """Le caselle [r0, r1) x [c0, c1) del puzzle finito (`quale`: montato o figura), `px` punti a casella."""
    a, b = np.array(m["caselle"][0]["c"]), np.array(m["caselle"][-1]["c"])
    passo = (b - a) / np.maximum([m["colonne"] - 1, m["righe"] - 1], 1)
    if m["colonne"] == 1 or m["righe"] == 1:
        passo = np.array([m["casella"]] * 2, float)
    x, y = a + passo * (np.array([c0, r0]) - 0.5)
    w, h = passo * [c1 - c0, r1 - r0]
    dim = (m["larghezza"], m["altezza"])
    fuori = np.full((round((r1 - r0) * px), round((c1 - c0) * px), 3), FONDO, np.uint8)
    img, s = leggi_zona(puzzle.file(quale), dim, x, y, w, h, 4000)
    # la parte che cade dentro l'immagine
    X0, Y0 = max(0, int(x)), max(0, int(y))
    A = np.array([[px / passo[0] / s, 0, (X0 - x) * px / passo[0]], [0, px / passo[1] / s, (Y0 - y) * px / passo[1]]])
    cv2.warpAffine(img, A, fuori.shape[1::-1], fuori, cv2.INTER_AREA, cv2.BORDER_TRANSPARENT)
    return fuori


def zona(puzzle: Puzzle, riga: int, colonna: int, raggio: int = 2, px: int = 150) -> bytes:
    """A sinistra la figura, a destra gli stessi posti coi pezzi montati e i loro numeri."""
    m = scena(puzzle, "montato")
    r0, r1 = max(0, riga - 1 - raggio), min(m["righe"], riga + raggio)
    c0, c1 = max(0, colonna - 1 - raggio), min(m["colonne"], colonna + raggio)
    px = min(px, 1000 // max(r1 - r0, c1 - c0, 1))
    fig, mon = (_zona(puzzle, q, m, r0, c0, r1, c1, px) for q in ("figura", "montato"))
    for im, numeri in ((fig, False), (mon, True)):
        for r in range(r0, r1):
            for c in range(c0, c1):
                x, y = (c - c0) * px, (r - r0) * px
                cv2.rectangle(im, (x, y), (x + px, y + px), (150, 150, 150), 1)
                k = m["caselle"][r * m["colonne"] + c]
                if numeri:
                    colore = {1: ROSSO, 2: GIALLO}.get(k.get("s", 0), BIANCO)
                    scritta(im, str(k.get("n", "vuota")), (x + px // 2, y + px // 2), 0.62, colore, True)
                else:
                    scritta(im, f"r{r + 1} c{c + 1}", (x + 5, y + 18), 0.42)
    x, y = (colonna - 1 - c0) * px, (riga - 1 - r0) * px
    for im in (fig, mon):
        cv2.rectangle(im, (x, y), (x + px, y + px), GIALLO, 3)
    return jpeg(np.hstack([fig, np.full((fig.shape[0], 24, 3), FONDO, np.uint8), mon]))


def confronti(puzzle: Puzzle, caselle: list[tuple[int, int]], px: int = 104) -> bytes:
    """Tante caselle in un colpo: per ognuna 3x3 caselle di figura e, accanto, 3x3 di pezzi montati."""
    m = scena(puzzle, "montato")
    quadri = []
    for riga, colonna in caselle:
        a, b = (_zona(puzzle, q, m, riga - 2, colonna - 2, riga + 1, colonna + 1, px) for q in ("figura", "montato"))
        k = m["caselle"][(riga - 1) * m["colonne"] + colonna - 1]
        for im in (a, b):
            cv2.rectangle(im, (px, px), (2 * px, 2 * px), GIALLO, 2)
        testa = np.full((30, 6 * px + 10, 3), FONDO, np.uint8)
        scritta(testa, f"r{riga} c{colonna}  pezzo {k.get('n', '-')}   (figura | montato)", (6, 21), 0.55)
        quadri.append(np.vstack([testa, np.hstack([a, np.full((3 * px, 10, 3), FONDO, np.uint8), b])]))
    file = 1 if len(quadri) == 1 else 2 if len(quadri) <= 6 else 3
    while len(quadri) % file:
        quadri.append(np.full_like(quadri[0], FONDO[0]))
    bordo = [np.pad(q, ((0, 14), (0, 14), (0, 0)), constant_values=FONDO[0]) for q in quadri]
    return jpeg(np.vstack([np.hstack(bordo[i:i + file]) for i in range(0, len(bordo), file)]))


def pezzi(r: Raccolta, m: Montato | None, numeri: list[int], px: int = 130) -> bytes:
    """Un foglio di pezzi, ognuno girato come sta nel puzzle montato (o come sta sul tavolo)."""
    dove = {int(p): c for c, p in enumerate(m.pezzo)} if m is not None else {}
    fogli = []
    for n, (img, alfa, _, _) in zip(numeri, ritaglia(r, px, quali=[k - 1 for k in numeri]), strict=True):
        lato = int(px * 2.0)
        A = np.eye(2, 3)
        A[:, 2] = lato / 2 - np.array(alfa.shape[::-1]) / 2
        tela = np.full((lato, lato, 3), FONDO, np.float32)
        a = cv2.warpAffine(alfa, A, (lato, lato))[..., None]
        tela = tela * (1 - a) + cv2.warpAffine(img, A, (lato, lato)).astype(np.float32) * a
        tela = np.ascontiguousarray(tela.astype(np.uint8))
        testo = str(n)
        if n - 1 in dove:
            testo += f"  r{dove[n - 1] // m.colonne + 1} c{dove[n - 1] % m.colonne + 1}"
        scritta(tela, testo, (6, 20), 0.55)
        fogli.append(tela)
    file = min(6, max(1, int(np.ceil(np.sqrt(len(fogli) * 1.4)))))
    while len(fogli) % file:
        fogli.append(np.full_like(fogli[0], FONDO[0]))
    return jpeg(np.vstack([np.hstack(fogli[i:i + file]) for i in range(0, len(fogli), file)]))


def candidati(puzzle: Puzzle, r: Raccolta, ind: Indizi, m: Montato, sol: Solutore, casella: int, quanti: int,
              px: int = 120) -> tuple[bytes, list[dict]]:
    """I pezzi che starebbero meglio in una casella, ognuno disegnato al suo posto fra i vicini attuali."""
    t = sol.costi_casella(casella, m.pezzo, m.giro)
    voto = t.min(1)
    dove = {int(p): c for c, p in enumerate(m.pezzo) if p >= 0}
    scelti = [int(p) for p in np.argsort(voto)[:quanti]]
    if m.pezzo[casella] >= 0 and int(m.pezzo[casella]) not in scelti:
        scelti = [int(m.pezzo[casella]), *scelti[:-1]]
    riga, colonna = divmod(casella, m.colonne)
    sc = scena(puzzle, "montato")
    base = _zona(puzzle, "montato", sc, riga - 1, colonna - 1, riga + 2, colonna + 2, px)
    fig = _zona(puzzle, "figura", sc, riga - 1, colonna - 1, riga + 2, colonna + 2, px)
    # il pezzo che c'è adesso va tolto dallo sfondo, se no si confonde con i candidati
    if sc["caselle"][casella].get("n"):
        q = (np.array(sc["caselle"][casella]["p"], float).reshape(-1, 2) - sc["caselle"][casella]["c"]) * px / sc["casella"]
        cv2.fillPoly(base, [np.round(q + 1.5 * px).astype(np.int32)], FONDO, cv2.LINE_AA)
    quadri = [_titolo(fig, f"figura r{riga + 1} c{colonna + 1}")]
    elenco = []
    s = px / ind.misura
    quadrato = np.array([[1, 1], [2, 1], [2, 2], [1, 2]], float) * px
    for p, (img, alfa, o, _) in zip(scelti, ritaglia(r, px * r.casella / ind.misura, quali=scelti), strict=True):
        g = int(t[p].argmin())
        tela = base.copy()
        if ind.forme[p] is not None:
            f = _scala(ind.forme[p], o, s)
            A = cv2.estimateAffinePartial2D(np.roll(f.angoli, -g, 0).astype(np.float32), quadrato.astype(np.float32),
                                            method=cv2.LMEDS)[0]
            a = cv2.warpAffine(alfa, A, tela.shape[1::-1])[..., None]
            tela = (tela * (1 - a) + cv2.warpAffine(img, A, tela.shape[1::-1]).astype(np.float32) * a).astype(np.uint8)
        c = dove.get(p)
        posto = "qui adesso" if c == casella else "libero" if c is None else f"ora in r{c // m.colonne + 1} c{c % m.colonne + 1}"
        elenco.append({"pezzo": p + 1, "lato_su": g + 1, "costo": round(float(t[p, g]), 1),
                       "figura": round(float(sol.U[casella, p, g]), 1), "posto": posto})
        quadri.append(_titolo(np.ascontiguousarray(tela), f"{p + 1}  costo {t[p, g]:.0f}  {posto}"))
    file = min(4, len(quadri))
    while len(quadri) % file:
        quadri.append(np.full_like(quadri[0], FONDO[0]))
    return jpeg(np.vstack([np.hstack(quadri[i:i + file]) for i in range(0, len(quadri), file)])), elenco


def _titolo(img: np.ndarray, testo: str) -> np.ndarray:
    testa = np.full((28, img.shape[1], 3), FONDO, np.uint8)
    scritta(testa, testo, (6, 20), 0.5)
    return np.pad(np.vstack([testa, img]), ((0, 10), (0, 10), (0, 0)), constant_values=FONDO[0])


def tavolo(puzzle: Puzzle, numeri: list[int] | None = None, massimo: int = 1900) -> bytes:
    """Il tavolo visto dall'alto; con `numeri` si inquadrano solo quei pezzi, cerchiati."""
    t = scena(puzzle, "tavolo")
    x, y, w, h = 0.0, 0.0, float(t["larghezza"]), float(t["altezza"])
    P = t["pezzi"]
    if numeri:
        c = np.array([P[n - 1]["c"] for n in numeri], float)
        m = 2.2 * t["casella"]
        (x, y), (w, h) = c.min(0) - m, np.ptp(c, axis=0) + 2 * m
        x, y = max(0.0, x), max(0.0, y)
    img, s = leggi_zona(puzzle.file("tavolo"), (t["larghezza"], t["altezza"]), x, y, w, h, massimo)
    scelti = set(numeri or [])
    grande = float(np.clip(t["casella"] * s / 62, 0.32, 0.9))
    for p in P:
        cx, cy = (p["c"][0] - x) * s, (p["c"][1] - y) * s
        if not (0 <= cx < img.shape[1] and 0 <= cy < img.shape[0]):
            continue
        if p["n"] in scelti:
            q = (np.array(p["p"], float).reshape(-1, 2) - (x, y)) * s
            cv2.polylines(img, [np.round(q).astype(np.int32)], True, GIALLO, 3, cv2.LINE_AA)
        if t["casella"] * s > 26:
            scritta(img, str(p["n"]), (cx, cy), grande, ROSSO if "avviso" in p else BIANCO, True)
    return jpeg(img)

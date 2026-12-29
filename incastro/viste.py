"""Le immagini che Claude guarda: i pezzi montati a confronto con la figura, i candidati, i pezzi, il tavolo.

Tutto è numerato come lo vede chi monta: pezzi da 1, righe e colonne da 1 in alto a sinistra, e una casella si
scrive «r9 c13». I pezzi montati si vedono coi colori della stampa, così il confronto con la figura è alla
pari. Nessuna immagine supera quello che Claude guarda punto per punto: oltre verrebbe rimpicciolita.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import confronto as cf
from .montaggio import pose
from .progetto import Puzzle
from .soluzione import Indizi, Montato
from .tavolo import leggi_zona

GIALLO, ROSSO, VERDE, VIOLA = (40, 215, 255), (70, 70, 255), (110, 230, 120), (255, 60, 230)
BIANCO, GRIGIO, NERO = (255, 255, 255), (175, 170, 168), (20, 20, 20)
FONDO = (46, 42, 40)
LATO_MASSIMO, QUADRATINI = 1960, 4700       # Claude guarda le immagini a quadratini di 28 punti, fino a questi


# --- arnesi -----------------------------------------------------------------------------------

def scala_vista(w: float, h: float) -> float:
    """Di quanto rimpicciolire un'immagine perché Claude la veda com'è, senza che gliela rimpiccioliscano
    altri."""
    s = min(1.0, LATO_MASSIMO / max(w, h))
    while np.ceil(w * s / 28) * np.ceil(h * s / 28) > QUADRATINI:
        s *= 0.99
    return float(s)


def jpeg(img: np.ndarray, qualita: int = 90) -> bytes:
    s = scala_vista(img.shape[1], img.shape[0])
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, qualita])[1].tobytes()


@lru_cache(maxsize=16)
def _carattere(punti: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(punti)


def scrivi(img: np.ndarray, scritte: list[tuple], punti: int = 15, bordo: int = 2) -> np.ndarray:
    """Aggiunge scritte (testo, x, y, colore, ancora), leggibili su qualunque sfondo. Solo lettere senza
    accenti."""
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    for testo, x, y, colore, ancora in scritte:
        d.text((x, y), testo, font=_carattere(punti), fill=colore, anchor=ancora, stroke_width=bordo, stroke_fill=NERO)
    return np.array(im)


def _testata(img: np.ndarray, scritte: list[tuple], punti: int = 16) -> np.ndarray:
    """L'immagine con sopra una riga di titolo: scritte (testo, x, colore)."""
    alta = punti + 12
    testa = np.full((alta, img.shape[1], 3), FONDO, np.uint8)
    return np.vstack([scrivi(testa, [(t, x, alta / 2, c, "lm") for t, x, c in scritte], punti, 0), img])


def _affianca(quadri: list[np.ndarray], per_fila: int, spazio: int = 16) -> np.ndarray:
    """I quadri in file, ognuno grande quanto il più grande."""
    h, w = max(q.shape[0] for q in quadri), max(q.shape[1] for q in quadri)
    file = -(-len(quadri) // per_fila)
    fuori = np.full((file * (h + spazio) - spazio, per_fila * (w + spazio) - spazio, 3), FONDO, np.uint8)
    for k, q in enumerate(quadri):
        y, x = k // per_fila * (h + spazio), k % per_fila * (w + spazio)
        fuori[y:y + q.shape[0], x:x + q.shape[1]] = q
    return fuori


def _segna(img: np.ndarray, x: float, y: float, w: float, h: float, colore=GIALLO) -> None:
    """Gli angoli di una casella: le giunte fra i pezzi restano scoperte, sono la parte che conta."""
    a = 0.17 * min(w, h)
    for cx, cy, dx, dy in ((x, y, a, a), (x + w, y, -a, a), (x + w, y + h, -a, -a), (x, y + h, a, -a)):
        p = np.round([[cx + dx, cy], [cx, cy], [cx, cy + dy]]).astype(np.int32)
        cv2.polylines(img, [p], False, NERO, 5, cv2.LINE_AA)
        cv2.polylines(img, [p], False, colore, 3, cv2.LINE_AA)


def scena(puzzle: Puzzle, nome: str) -> dict:
    return json.loads(puzzle.file(f"{nome}.json").read_text(encoding="utf-8"))


# --- la figura --------------------------------------------------------------------------------

def figura(puzzle: Puzzle, angoli: np.ndarray | None = None) -> tuple[bytes, float]:
    """L'immagine caricata da chi usa l'app, com'è; con `angoli` il contorno della figura è segnato.

    Restituisce anche la scala: un punto dell'immagine vera sta qui a (x, y) * scala.
    """
    im = puzzle.leggi_figura()
    s = scala_vista(im.shape[1], im.shape[0])
    if s < 1:
        im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    if angoli is not None:
        q = np.asarray(angoli, float) * s
        cv2.polylines(im, [np.round(q * 16).astype(np.int32)], True, VERDE, 2, cv2.LINE_AA, 4)
        dentro = q + (q.mean(0) - q) * 0.05
        im = scrivi(im, [(str(k + 1), *p, VERDE, "mm") for k, p in enumerate(dentro.tolist())], 24, 3)
    return jpeg(im, 92), s


def angoli_da_vicino(puzzle: Puzzle, angoli: np.ndarray, lato: int = 440) -> bytes:
    """I quattro angoli ingranditi, coi lati segnati: così si vede se il contorno cade dove finisce la
    stampa."""
    im, q = puzzle.leggi_figura(), np.asarray(angoli, float)
    raggio = 0.055 * np.hypot(*(q[2] - q[0]))
    s = lato / (2 * raggio)
    quadri = []
    for k, nome in enumerate(("1 alto a sinistra", "2 alto a destra", "3 basso a destra", "4 basso a sinistra")):
        A = np.array([[s, 0, lato / 2 - q[k][0] * s], [0, s, lato / 2 - q[k][1] * s]])
        v = cv2.warpAffine(im, A, (lato, lato), flags=cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA,
                           borderMode=cv2.BORDER_CONSTANT, borderValue=FONDO)
        sopra = v.copy()
        for j in (k - 1, (k + 1) % 4):
            p = np.round(np.stack([q[k], q[j]]) @ A[:, :2].T + A[:, 2]).astype(int)
            cv2.line(sopra, p[0].tolist(), p[1].tolist(), VERDE, 2, cv2.LINE_AA)
        quadri.append(_testata(cv2.addWeighted(sopra, 0.75, v, 0.25, 0), [(nome, 8, BIANCO)]))
    return jpeg(_affianca(quadri, 2))


# --- il puzzle finito -------------------------------------------------------------------------

class Quadro:
    """Il puzzle finito com'è su disco: le stesse caselle, prese dalla figura o dai pezzi montati."""

    def __init__(self, puzzle: Puzzle):
        self.puzzle, m = puzzle, scena(puzzle, "montato")
        self.dim, self.caselle = (m["larghezza"], m["altezza"]), m["caselle"]
        self.righe, self.colonne = m["righe"], m["colonne"]
        self.centri = np.array([k["c"] for k in self.caselle], float).reshape(self.righe, self.colonne, 2)
        dx = np.diff(self.centri[..., 0], axis=1)
        dy = np.diff(self.centri[..., 1], axis=0)
        self.passo = np.array([np.median(dx) if dx.size else m["casella"], np.median(dy) if dy.size else m["casella"]])
        self.tinta = _tinta(str(puzzle.cartella), puzzle.file("montato.json").stat().st_mtime_ns, self.dim)

    def centro(self, r: int, c: int) -> np.ndarray:
        """Il centro di una casella, anche se cade fuori dal puzzle."""
        a, b = min(max(r, 0), self.righe - 1), min(max(c, 0), self.colonne - 1)
        return self.centri[a, b] + self.passo * (c - b, r - a)

    def zona(self, quale: str, r0: int, c0: int, r1: int, c1: int, px: float) -> np.ndarray:
        """Le caselle [r0, r1) x [c0, c1), con `px` punti a casella."""
        a, s = self._origine(r0, c0), px / self.passo.mean()
        w, h = np.maximum(np.round((self._origine(r1, c1) - a) * s), 1).astype(int)
        img, z = leggi_zona(self.puzzle.file(quale), self.dim, *a, w / s, h / s, max(w, h))
        x0, y0 = np.maximum(a.astype(int), 0)
        A = np.array([[s / z, 0, (x0 - a[0]) * s], [0, s / z, (y0 - a[1]) * s]])
        fuori = np.full((h, w, 3), FONDO, np.uint8)
        cv2.warpAffine(img, A, (int(w), int(h)), fuori, cv2.INTER_LINEAR, cv2.BORDER_TRANSPARENT)
        return come_stampa(fuori, self.tinta) if quale == "montato" else fuori

    def _origine(self, r: int, c: int) -> np.ndarray:
        """L'angolo in alto a sinistra di una casella."""
        return (self.centro(r - 1, c - 1) + self.centro(r, c)) / 2

    def posto(self, r: int, c: int, r0: int, c0: int, px: float) -> tuple[float, float, float, float]:
        """Dove cade una casella nel ritaglio che parte da (r0, c0): x, y, larghezza, altezza."""
        s = px / self.passo.mean()
        x, y = (self._origine(r, c) - self._origine(r0, c0)) * s
        return x, y, self.passo[0] * s, self.passo[1] * s


@lru_cache(maxsize=4)
def _tinta(cartella: str, _versione: int, dim: tuple[int, int]) -> np.ndarray | None:
    """Come passare dai colori delle foto a quelli della stampa: si impara dal puzzle montato, che sta nelle
    stesse coordinate della figura."""
    foto, _ = leggi_zona(Path(cartella) / "montato", dim, 0, 0, *dim, 700)
    stampa, _ = leggi_zona(Path(cartella) / "figura", dim, 0, 0, *dim, 700)
    a, b = cf.in_lab(foto).reshape(-1, 3), cf.in_lab(stampa).reshape(-1, 3)
    pieni = np.abs(foto.reshape(-1, 3).astype(int) - (38, 34, 32)).sum(1) > 24     # non il fondo
    if pieni.sum() < 2000:
        return None
    a, b = a[pieni], b[pieni]
    W = cf.impara_colori(a, b)
    for _ in range(4):      # tagli, riflessi e pezzi sbagliati contano sempre meno
        e = ((cf.cambia_colori(a, W) - b) ** 2).sum(1)
        W = cf.impara_colori(a, b, 1 / (1 + e / max(np.median(e), 1.0)))
    return W


def come_stampa(img: np.ndarray, W: np.ndarray | None) -> np.ndarray:
    if W is None:
        return img
    fuori = np.empty_like(img)
    for y in range(0, len(img), 256):       # a strisce: il conto intero occuperebbe troppa memoria
        lab = np.clip(cf.cambia_colori(cf.in_lab(img[y:y + 256]), W), (0, -110, -110), (100, 110, 110))
        fuori[y:y + 256] = np.clip(cv2.cvtColor(lab.astype(np.float32), cv2.COLOR_LAB2BGR) * 255, 0, 255)
    return fuori


def _colore_numero(k: dict, messi: set[int], casella: int) -> tuple:
    return VERDE if casella in messi else {1: ROSSO, 2: GIALLO}.get(k.get("s", 0), BIANCO)


def zona(puzzle: Puzzle, r0: int, c0: int, r1: int, c1: int, segnate: list[int] | None = None) -> bytes:
    """Le caselle [r0, r1) x [c0, c1): la figura e, alla stessa scala, i pezzi montati coi loro numeri."""
    q = Quadro(puzzle)
    h, w = (r1 - r0) * q.passo[1] / q.passo.mean(), (c1 - c0) * q.passo[0] / q.passo.mean()
    fianco = min((LATO_MASSIMO - 90) / (2 * w), 1500 / h)
    sopra = min((LATO_MASSIMO - 50) / w, 900 / h)
    px = min(max(fianco, sopra), 190)
    punti, lato = 15, 30
    quadri = []
    for quale in ("figura", "montato"):
        im = q.zona(quale, r0, c0, r1, c1, px)
        scritte = []
        for r in range(r0, r1):
            for c in range(c0, c1):
                x, y, a, b = q.posto(r, c, r0, c0, px)
                n = r * q.colonne + c
                if quale == "montato":
                    k = q.caselle[n]
                    scritte.append((str(k.get("n", "vuota")), x + a / 2, y + b / 2,
                                    _colore_numero(k, set(puzzle.dati["montaggio"]["messi"]), n), "mm"))
                else:       # sulla figura bastano le crocette agli angoli delle caselle
                    cv2.drawMarker(im, (round(x), round(y)), GRIGIO, cv2.MARKER_CROSS, 9, 1)
        for n in segnate or []:
            r, c = divmod(n, q.colonne)
            if r0 <= r < r1 and c0 <= c < c1:
                _segna(im, *q.posto(r, c, r0, c0, px))
        if px > 40:
            im = scrivi(im, scritte, int(np.clip(px / 9, 11, 17)))
        tela = np.full((im.shape[0] + lato, im.shape[1] + lato, 3), FONDO, np.uint8)
        tela[lato:, lato:] = im
        assi = [(f"c{c + 1}" if px > 45 else str(c + 1), lato + q.posto(r0, c, r0, c0, px)[0] + px / 2, lato / 2,
                 BIANCO, "mm") for c in range(c0, c1)]
        assi += [(f"r{r + 1}", lato / 2, lato + q.posto(r, c0, r0, c0, px)[1] + px / 2, BIANCO, "mm")
                 for r in range(r0, r1)]
        quadri.append(scrivi(tela, assi, punti if px > 45 else 11, 0))
    return jpeg(_affianca(quadri, 2 if fianco >= sopra else 1, 14))


def confronti(puzzle: Puzzle, caselle: list[int], px: int = 104) -> bytes:
    """Tante caselle in un colpo: per ognuna, 3x3 caselle della figura e le stesse coi pezzi montati."""
    q = Quadro(puzzle)
    quadri = []
    for n in caselle:
        r, c = divmod(n, q.colonne)
        due = [q.zona(quale, r - 1, c - 1, r + 2, c + 2, px) for quale in ("figura", "montato")]
        for im in due:
            _segna(im, *q.posto(r, c, r - 1, c - 1, px))
        w = due[0].shape[1]
        im = np.hstack([due[0], np.full((due[0].shape[0], 8, 3), FONDO, np.uint8), due[1]])
        k = q.caselle[n]
        quadri.append(_testata(im, [(f"r{r + 1} c{c + 1}   figura", 6, BIANCO),
                                    (f"pezzo {k['n']}" if "n" in k else "vuota", w + 14, GIALLO)]))
    return jpeg(_affianca(quadri, min(len(quadri), 3 if len(quadri) > 4 else 2)))


def figura_a_caselle(puzzle: Puzzle) -> bytes:
    """La figura raddrizzata con la griglia delle caselle: serve a dire in che riga e colonna sta un
    particolare."""
    q = Quadro(puzzle)
    lato = 34
    px = min((LATO_MASSIMO - lato) / (q.colonne * q.passo[0]), (LATO_MASSIMO - lato) / (q.righe * q.passo[1]))
    px *= q.passo.mean()
    im = q.zona("figura", 0, 0, q.righe, q.colonne, px)
    righe = im.copy()
    for r in range(q.righe + 1):
        y = round(q.posto(r, 0, 0, 0, px)[1])
        cv2.line(righe, (0, y), (im.shape[1], y), GIALLO if r % 5 == 0 else BIANCO, 1)
    for c in range(q.colonne + 1):
        x = round(q.posto(0, c, 0, 0, px)[0])
        cv2.line(righe, (x, 0), (x, im.shape[0]), GIALLO if c % 5 == 0 else BIANCO, 1)
    im = cv2.addWeighted(righe, 0.6, im, 0.4, 0)
    tela = np.full((im.shape[0] + lato, im.shape[1] + lato, 3), FONDO, np.uint8)
    tela[lato:, lato:] = im
    assi = [(str(c + 1), lato + q.posto(0, c, 0, 0, px)[0] + px / 2, lato / 2, BIANCO, "mm") for c in range(q.colonne)]
    assi += [(str(r + 1), lato / 2, lato + q.posto(r, 0, 0, 0, px)[1] + px / 2, BIANCO, "mm") for r in range(q.righe)]
    return jpeg(scrivi(tela, assi, 14, 0))


# --- i pezzi ----------------------------------------------------------------------------------

class Banco:
    """Prende i pezzi dall'immagine unica del tavolo e li posa dove serve."""

    def __init__(self, puzzle: Puzzle):
        self.t = scena(puzzle, "tavolo")
        self.cartella = puzzle.file("tavolo")
        self.dim = (self.t["larghezza"], self.t["altezza"])

    def __len__(self) -> int:
        return len(self.t["pezzi"])

    def posa(self, n: int, A: np.ndarray, dim: tuple[int, int]) -> tuple[np.ndarray, np.ndarray, tuple[slice, slice]]:
        """Il pezzo numero `n` portato da A (2x3, dai punti del tavolo) in un'immagine `dim`: colori, alfa,
        dove sta."""
        p = np.array(self.t["pezzi"][n - 1]["p"], float).reshape(-1, 2)
        o, f = p.min(0) - 6, p.max(0) + 6
        img, z = leggi_zona(self.cartella, self.dim, *o, *(f - o), 4000)
        rid = np.sqrt(abs(np.linalg.det(A[:, :2]))) / z
        if rid < 0.7:
            img = cv2.GaussianBlur(img, (0, 0), 0.42 / rid)
        q = p @ A[:, :2].T + A[:, 2]
        a = np.clip(np.floor(q.min(0)).astype(int) - 2, 0, np.array(dim) - 1)
        w, h = (np.clip(np.ceil(q.max(0)).astype(int) + 3, a + 1, dim) - a).tolist()
        B = np.hstack([A[:, :2] / z, (A[:, :2] @ np.maximum(o.astype(int), 0) + A[:, 2] - a)[:, None]])
        col = cv2.warpAffine(img, B, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        alfa = np.zeros((h, w), np.uint8)
        cv2.fillPoly(alfa, [np.round((q - a) * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
        return col, alfa.astype(np.float32)[..., None] / 255, (slice(a[1], a[1] + h), slice(a[0], a[0] + w))


def pezzi(puzzle: Puzzle, numeri: list[int]) -> bytes:
    """Un foglio di pezzi grandi: quelli che hanno già un posto girati come staranno, gli altri come sul
    tavolo."""
    banco = Banco(puzzle)
    dove, tinta = {}, None
    if (puzzle.dati["soluzione"] or {}).get("stato") == "pronta":
        q = Quadro(puzzle)
        dove = {k["n"]: (c, k) for c, k in enumerate(q.caselle) if "n" in k}
        tinta = q.tinta
    file = min(6, max(1, int(np.ceil(np.sqrt(len(numeri) * 1.3)))))
    lato = int(np.clip(1500 / file, 190, 420))
    s = lato / (2.05 * banco.t["casella"])
    quadri = []
    for n in numeri:
        c, k = dove.get(n, (None, {}))
        g = np.radians(k.get("g", 0.0))
        R = s * np.array([[np.cos(g), -np.sin(g)], [np.sin(g), np.cos(g)]])
        p = np.array(banco.t["pezzi"][n - 1]["p"], float).reshape(-1, 2) @ R.T
        A = np.hstack([R, (lato / 2 - (p.min(0) + p.max(0)) / 2)[:, None]])
        img, alfa, dove_sta = banco.posa(n, A, (lato, lato))
        im = np.full((lato, lato, 3), FONDO, np.uint8)
        im[dove_sta] = come_stampa(img, tinta) * alfa + im[dove_sta] * (1 - alfa)
        posto = f"r{c // q.colonne + 1} c{c % q.colonne + 1}" if c is not None else "senza posto" if dove else ""
        quadri.append(_testata(im, [(str(n), 8, GIALLO), (posto, 62, BIANCO)]))
    return jpeg(_affianca(quadri, file, 10))


class Posa:
    """Dove cade ogni pezzo sul piano del puzzle finito, per provarne altri al loro posto."""

    def __init__(self, ind: Indizi, m: Montato):
        self.ind, self.m = ind, m
        self.pezzo = np.array([p if p >= 0 and ind.forme[p] is not None else -1 for p in m.pezzo])
        self.M, self.nodi = pose(ind.forme, self.pezzo, m.giro, m.righe, m.colonne)

    def prova(self, casella: int, p: int, giro: int) -> np.ndarray:
        """Come va mosso il pezzo `p` (dal piano del tavolo) per stare in una casella con quel lato in
        alto."""
        r, c = divmod(casella, self.m.colonne)
        nodi = np.array([self.nodi[r, c], self.nodi[r, c + 1], self.nodi[r + 1, c + 1], self.nodi[r + 1, c]])
        a = np.roll(self.ind.forme[p].angoli, -giro, 0)
        x, y = (a - a.mean(0)) @ [1, 1j], (nodi - nodi.mean(0)) @ [1, 1j]
        z = np.conj(x) @ y
        z /= abs(z)
        R = np.array([[z.real, -z.imag], [z.imag, z.real]])
        return np.hstack([R, (nodi.mean(0) - R @ a.mean(0))[:, None]])


def candidati(puzzle: Puzzle, posa: Posa, dal_tavolo, casella: int, scelti: list[tuple[int, int, str]],
              px: int = 132) -> bytes:
    """La figura e poi ogni candidato (numero, giro, scritta) disegnato nella casella, fra i vicini di adesso.

    A righe viola dove il candidato finisce sopra un vicino, nero dove resta un buco. `dal_tavolo(p)`: matrice
    2x3 che porta i punti dell'immagine del tavolo sul piano del pezzo `p`.
    """
    m, q, banco = posa.m, Quadro(puzzle), Banco(puzzle)
    r, c = divmod(casella, m.colonne)
    s = px / posa.ind.misura
    centro = posa.nodi[r:r + 2, c:c + 2].reshape(-1, 2).mean(0)
    lato = round(2.9 * px)
    verso_tela = np.array([[s, 0, lato / 2 - centro[0] * s], [0, s, lato / 2 - centro[1] * s], [0, 0, 1]])

    def matrice(p: int, M: np.ndarray) -> np.ndarray:
        return (verso_tela @ np.vstack([M, [0, 0, 1]]) @ np.vstack([dal_tavolo(p), [0, 0, 1]]))[:2]

    somma, peso = np.zeros((lato, lato, 3), np.float32), np.zeros((lato, lato, 1), np.float32)
    for i in range(max(r - 2, 0), min(r + 3, m.righe)):
        for j in range(max(c - 2, 0), min(c + 3, m.colonne)):
            k = i * m.colonne + j
            if k != casella and posa.pezzo[k] >= 0:
                img, alfa, dove = banco.posa(int(posa.pezzo[k]) + 1, matrice(posa.pezzo[k], posa.M[k]), (lato, lato))
                somma[dove] += img * alfa
                peso[dove] += alfa
    pieno = np.minimum(peso, 1)
    vicini = come_stampa((somma / np.maximum(peso, 1e-3)).astype(np.uint8), q.tinta) * pieno + np.array(NERO) * (1 - pieno)
    fig = _figura_attorno(q, r, c, px, lato)
    quadri = [_testata(fig, [(f"figura r{r + 1} c{c + 1}", 6, BIANCO)])]
    righe = (np.add.outer(np.arange(lato), np.arange(lato)) % 9 < 3)
    for n, giro, scritta in scelti:
        img, alfa, dove = banco.posa(n, matrice(n - 1, posa.prova(casella, n - 1, giro)), (lato, lato))
        tela, sopra = vicini.copy(), np.zeros((lato, lato), np.uint8)
        tela[dove] = tela[dove] * (1 - alfa) + come_stampa(img, q.tinta) * alfa
        sopra[dove] = ((peso[dove] > 0.5) & (alfa > 0.5))[..., 0]
        sopra = _macchie(sopra, px)
        tela = tela.astype(np.uint8)
        tela[(sopra > 0) & righe] = VIOLA
        cv2.drawContours(tela, cv2.findContours(sopra, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], -1, VIOLA, 1)
        quadri.append(_testata(tela, [(str(n), 6, GIALLO), (scritta, 52, BIANCO)]))
    return jpeg(_affianca(quadri, min(4, len(quadri)), 12))


def _figura_attorno(q: Quadro, r: int, c: int, px: float, lato: int) -> np.ndarray:
    """La figura attorno a una casella, in un quadrato `lato` con la casella in mezzo."""
    fig = q.zona("figura", r - 1, c - 1, r + 2, c + 2, px)
    y, x = (fig.shape[0] - lato) // 2, (fig.shape[1] - lato) // 2
    fig = cv2.copyMakeBorder(fig, *[max(0, -y) + 1] * 2, *[max(0, -x) + 1] * 2, cv2.BORDER_CONSTANT, value=FONDO)
    y, x = (fig.shape[0] - lato) // 2, (fig.shape[1] - lato) // 2
    fig = np.ascontiguousarray(fig[y:y + lato, x:x + lato])
    w, h = q.passo / q.passo.mean() * px
    _segna(fig, lato / 2 - w / 2, lato / 2 - h / 2, w, h)
    return fig


def _macchie(sopra: np.ndarray, px: float) -> np.ndarray:
    """Solo le sovrapposizioni vere: fra pezzi giusti restano sempre strisce sottili lungo il taglio."""
    d = max(3, round(0.085 * px)) | 1
    aperta = cv2.morphologyEx(sopra, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d)))
    n, chi, dati, _ = cv2.connectedComponentsWithStats(aperta)
    grandi = [k for k in range(1, n) if dati[k, cv2.CC_STAT_AREA] > 0.016 * px * px]
    return np.isin(chi, grandi).astype(np.uint8)


# --- il tavolo --------------------------------------------------------------------------------

PARTI = 6           # il tavolo intero si guarda in sei parti: tre colonne per due file


def tavolo(puzzle: Puzzle, numeri: list[int] | None = None, parte: int | None = None) -> bytes:
    """Il tavolo visto dall'alto: tutto, una delle sei parti, o la zona di alcuni pezzi, che sono
    cerchiati."""
    t = scena(puzzle, "tavolo")
    x, y, w, h = 0.0, 0.0, float(t["larghezza"]), float(t["altezza"])
    P = t["pezzi"]
    if parte:
        j, i = divmod(parte - 1, 3)
        m = 0.8 * t["casella"]
        x, y, w, h = max(0.0, i * w / 3 - m), max(0.0, j * h / 2 - m), w / 3 + 2 * m, h / 2 + 2 * m
    elif numeri:
        c = np.array([P[n - 1]["c"] for n in numeri], float)
        m = 3.0 * t["casella"]
        (x, y), (w, h) = np.maximum(c.min(0) - m, 0), np.ptp(c, axis=0) + 2 * m
    img, s = leggi_zona(puzzle.file("tavolo"), (t["larghezza"], t["altezza"]), x, y, w, h, 1500)
    scelti = set(numeri or [])
    quanto = t["casella"] * s
    scritte = []
    for p in P:
        cx, cy = (p["c"][0] - int(x)) * s, (p["c"][1] - int(y)) * s
        if not (0 <= cx < img.shape[1] and 0 <= cy < img.shape[0]):
            continue
        if p["n"] in scelti:        # il cerchio sta attorno e il numero accanto: il pezzo si deve vedere
            r = round(1.05 * quanto)
            cv2.circle(img, (round(cx), round(cy)), r, NERO, 5, cv2.LINE_AA)
            cv2.circle(img, (round(cx), round(cy)), r, GIALLO, 3, cv2.LINE_AA)
            sotto = cy + r + 12 < img.shape[0]
            scritte.append((str(p["n"]), cx, cy + r + 4 if sotto else cy - r - 4, GIALLO, "ma" if sotto else "mb"))
        elif quanto > 30:
            scritte.append((str(p["n"]), cx, cy, BIANCO, "mm"))
    return jpeg(scrivi(img, scritte, int(np.clip(quanto / 4, 12, 19))))

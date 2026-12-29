"""Tutte le foto in una sola immagine del tavolo, grande quanto la somma delle foto.

Ogni pezzo viene preso per intero dalla foto che lo mostra meglio: le giunte fra una foto e l'altra
passano sul tavolo, mai dentro un pezzo. L'immagine può superare i cento milioni di punti, quindi si
fa a blocchi e si salva a tessere, come le mappe: chi guarda carica solo quello che vede.
"""

from __future__ import annotations

import json
import secrets
import shutil
import time
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from .lavoro import mappa
from .raccolta import Raccolta, _apri

TESSERA = 512
BLOCCO = 2 * TESSERA
PASSO = 8                   # le maschere delle giunte si calcolano a un ottavo
MASSIMO = 180e6             # punti dell'immagine unica
VUOTO = (30, 28, 27)        # dove nessuna foto arriva


class Tavolo:
    """Dove sta ogni punto del piano nell'immagine unica (più tavoli separati vanno uno accanto all'altro)."""

    def __init__(self, r: Raccolta):
        m = 0.9 * r.casella
        self.spazi, x = {}, 0.0
        for g in range(r.mosaico.gruppi):
            P = [p.contorno for p in r.pezzi if p.gruppo == g]
            if not P:
                continue
            a = np.min([c.min(0) for c in P], 0) - m
            b = np.max([c.max(0) for c in P], 0) + m
            self.spazi[g] = (a, b, x)
            x += b[0] - a[0] + 1.5 * r.casella
        larghezza = max(x - 1.5 * r.casella, 1.0)
        altezza = max((b[1] - a[1] for a, b, _ in self.spazi.values()), default=1.0)
        self.scala = min(1.0, float(np.sqrt(MASSIMO / (larghezza * altezza))), 65000 / max(larghezza, altezza))
        self.larghezza = int(np.ceil(larghezza * self.scala))
        self.altezza = int(np.ceil(altezza * self.scala))

    def porta(self, gruppo: int, p: np.ndarray) -> np.ndarray:
        """Dal piano dei pezzi ai punti dell'immagine unica."""
        a, _, x = self.spazi[gruppo]
        return (np.asarray(p, float) - a + (x, 0)) * self.scala

    def riporta(self, gruppo: int, q: np.ndarray) -> np.ndarray:
        a, _, x = self.spazi[gruppo]
        return np.asarray(q, float) / self.scala - (x, 0) + a

    @property
    def livelli(self) -> int:
        """Quante volte si dimezza prima di stare in una tessera."""
        return max(1, int(np.ceil(np.log2(max(self.larghezza, self.altezza) / TESSERA))) + 1)


def disegna(r: Raccolta, cartella: Path, avanza: Callable[[float], None] | None = None) -> Tavolo:
    """Scrive le tessere `cartella/<livello>/<x>_<y>.jpg`: livello 0 a piena risoluzione, poi sempre a metà."""
    t = Tavolo(r)
    nuova = cartella.with_name(cartella.name + ".nuovo")
    shutil.rmtree(nuova, ignore_errors=True)
    for k in range(t.livelli):
        (nuova / str(k)).mkdir(parents=True)
    pesi = _giunte(r, t)
    blocchi = []
    for y in range(0, t.altezza, BLOCCO):
        fila = range(0, t.larghezza, BLOCCO)
        for x in (fila if (y // BLOCCO) % 2 == 0 else reversed(fila)):   # a serpentina: si riaprono meno foto
            dx, dy = min(BLOCCO, t.larghezza - x), min(BLOCCO, t.altezza - y)
            zona = (slice(y // PASSO, (y + dy) // PASSO + 2), slice(x // PASSO, (x + dx) // PASSO + 2))
            usa = [(f, g, w[zona]) for f, g, w in pesi if w[zona].any()]
            blocchi.append((x, y, dx, dy, [(r.foto[f].file, r.mosaico.viste[f], r.mosaico.guadagni[f],
                                            *t.spazi[g], w) for f, g, w in usa], t.scala, nuova))
    quarto = np.full(((t.altezza + 3) // 4, (t.larghezza + 3) // 4, 3), VUOTO, np.uint8)
    for x, y, piccolo in mappa(_blocco, blocchi, avanza, insieme=4):
        h, w = piccolo.shape[:2]
        quarto[y // 4:y // 4 + h, x // 4:x // 4 + w] = piccolo
    for k in range(2, t.livelli):
        _tessere(quarto, nuova / str(k))
        quarto = _meta(quarto)
    (nuova / "tavolo.json").write_text(json.dumps({"larghezza": t.larghezza, "altezza": t.altezza,
                                                   "livelli": t.livelli, "tessera": TESSERA}))
    scambia(nuova, cartella)
    return t


def scambia(nuova: Path, cartella: Path) -> None:
    """La cartella nuova al posto della vecchia. Windows non lo permette finché qualcuno sta leggendo una
    tessera: sono letture di un attimo, si riprova."""
    vecchia = cartella.with_name(f"{cartella.name}.vecchio-{secrets.token_hex(3)}")
    for prova in range(80):
        try:
            if cartella.exists():
                cartella.rename(vecchia)
            nuova.rename(cartella)
            break
        except PermissionError:
            if prova == 79:
                raise
            time.sleep(0.05)
    shutil.rmtree(vecchia, ignore_errors=True)


def _giunte(r: Raccolta, t: Tavolo) -> list[tuple[int, int, np.ndarray]]:
    """Per ogni foto, dove usarla (0..255, a un ottavo della risoluzione)."""
    H, W = t.altezza // PASSO + 2, t.larghezza // PASSO + 2
    gx, gy = np.meshgrid(np.arange(W), np.arange(H))
    q = np.stack([gx, gy], -1).astype(float) * PASSO
    chi, meglio = np.full((H, W), -1, np.int16), np.full((H, W), np.inf, np.float32)
    for f, v in enumerate(r.mosaico.viste):
        if v.gruppo not in t.spazi:
            continue
        a, b, _ = t.spazi[v.gruppo]
        p = t.riporta(v.gruppo, q)
        s = v.verso_foto(p)
        bordo = 12
        dentro = ((s >= bordo) & (s < (v.larghezza - bordo, v.altezza - bordo))).all(-1)
        dentro &= ((p >= a - r.casella) & (p <= b + r.casella)).all(-1)
        cx, cy, z = v.telefono
        lontano = np.hypot(p[..., 0] - cx, p[..., 1] - cy) / z
        ok = dentro & (lontano < meglio)
        chi[ok], meglio[ok] = f, lontano[ok]
    gonfio = max(3, int(0.10 * r.casella * t.scala / PASSO))
    for p in r.pezzi:
        c = [np.round(t.porta(p.gruppo, p.contorno) / PASSO).astype(np.int32)]
        cv2.fillPoly(chi, c, int(p.foto))
        cv2.polylines(chi, c, True, int(p.foto), gonfio)
    fuori = []
    for f, v in enumerate(r.mosaico.viste):
        w = (chi == f).astype(np.float32)
        if w.any():
            fuori.append((f, v.gruppo, np.round(cv2.GaussianBlur(w, (0, 0), 1.2) * 255).astype(np.uint8)))
    return fuori


def _blocco(lavoro: tuple) -> tuple[int, int, np.ndarray]:
    x, y, dx, dy, foto, scala, cartella = lavoro
    somma, totale = np.zeros((dy, dx, 3), np.float32), np.zeros((dy, dx), np.float32)
    passo = 16
    gx, gy = np.meshgrid(np.arange(0, dx + passo, passo), np.arange(0, dy + passo, passo))
    for file, v, guadagno, a, _, sx, w in foto:
        im = _apri(str(file))
        # la prospettiva è liscia: si calcola ogni 16 punti e si interpola
        p = (np.stack([gx + x, gy + y], -1) + 0.5) / scala - (sx, 0) + a
        q = v.verso_foto(p).astype(np.float32)
        lx, ly = np.meshgrid(np.arange(dx, dtype=np.float32) / passo, np.arange(dy, dtype=np.float32) / passo)
        m = cv2.remap(q, lx, ly, cv2.INTER_LINEAR)
        px, py = np.meshgrid((np.arange(dx, dtype=np.float32) + x % PASSO) / PASSO,
                             (np.arange(dy, dtype=np.float32) + y % PASSO) / PASSO)
        peso = cv2.remap(w, px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
        lo = np.maximum(np.floor(q.reshape(-1, 2).min(0)).astype(int) - 3, 0)
        hi = np.minimum(np.ceil(q.reshape(-1, 2).max(0)).astype(int) + 4, (v.larghezza, v.altezza))
        if (hi <= lo).any():
            continue
        col = cv2.remap(im[lo[1]:hi[1], lo[0]:hi[0]], m[..., 0] - np.float32(lo[0]), m[..., 1] - np.float32(lo[1]),
                        cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        somma += col.astype(np.float32) * (peso[..., None] * guadagno.astype(np.float32))
        totale += peso
    pieno = np.minimum(totale / 200, 1)[..., None]
    img = somma / np.maximum(totale, 1)[..., None] * pieno + np.array(VUOTO, np.float32) * (1 - pieno)
    img = np.clip(img, 0, 255).astype(np.uint8)
    _tessere(img, cartella / "0", x // TESSERA, y // TESSERA)
    meta = _meta(img)
    if (cartella / "1").exists():
        _scrivi(cartella / "1" / f"{x // BLOCCO}_{y // BLOCCO}.jpg", meta)
    return x, y, _meta(meta)


def _meta(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    return cv2.resize(img, ((w + 1) // 2, (h + 1) // 2), interpolation=cv2.INTER_AREA)


def _scrivi(file: Path, img: np.ndarray, qualita: int = 88) -> None:
    cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, qualita])[1].tofile(file)


def _tessere(img: np.ndarray, cartella: Path, x0: int = 0, y0: int = 0) -> None:
    for y in range(0, img.shape[0], TESSERA):
        for x in range(0, img.shape[1], TESSERA):
            _scrivi(cartella / f"{x0 + x // TESSERA}_{y0 + y // TESSERA}.jpg", img[y:y + TESSERA, x:x + TESSERA])


def piramide(img: np.ndarray, cartella: Path) -> dict:
    """Le tessere di un'immagine già pronta (il puzzle montato, la figura)."""
    nuova = cartella.with_name(cartella.name + ".nuovo")
    shutil.rmtree(nuova, ignore_errors=True)
    dati = {"larghezza": img.shape[1], "altezza": img.shape[0], "tessera": TESSERA, "livelli": 0}
    while True:
        k = dati["livelli"]
        (nuova / str(k)).mkdir(parents=True)
        _tessere(img, nuova / str(k))
        dati["livelli"] = k + 1
        if max(img.shape[:2]) <= TESSERA:
            break
        img = _meta(img)
    scambia(nuova, cartella)
    return dati


def intera(cartella: Path, uscita: Path) -> None:
    """Rimette insieme le tessere più grandi in un solo file JPEG, da conservare o stampare."""
    d = json.loads((cartella / "tavolo.json").read_text())
    img = np.empty((d["altezza"], d["larghezza"], 3), np.uint8)
    for y in range(0, d["altezza"], TESSERA):
        for x in range(0, d["larghezza"], TESSERA):
            f = cartella / "0" / f"{x // TESSERA}_{y // TESSERA}.jpg"
            pezzo = cv2.imdecode(np.fromfile(f, np.uint8), 1)
            img[y:y + pezzo.shape[0], x:x + pezzo.shape[1]] = pezzo
    provvisorio = uscita.with_suffix(".parte")
    _scrivi(provvisorio, img, 92)
    provvisorio.replace(uscita)


def leggi_zona(cartella: Path, dim: tuple[int, int], x: float, y: float, w: float, h: float,
               massimo: int) -> tuple[np.ndarray, float]:
    """Un rettangolo di un'immagine a tessere, al livello che basta per non superare `massimo` punti di lato.

    `dim`: larghezza e altezza dell'immagine intera. Restituisce il ritaglio e la sua scala.
    """
    x0, y0 = max(0, int(x)), max(0, int(y))
    x1, y1 = min(dim[0], int(np.ceil(x + w))), min(dim[1], int(np.ceil(y + h)))
    k = 0
    while max(x1 - x0, y1 - y0) / 2 ** k > 2 * massimo and (cartella / str(k + 1)).exists():
        k += 1
    q = 2 ** k
    a, b, c, d = x0 // q, y0 // q, max(-(-x1 // q), x0 // q + 1), max(-(-y1 // q), y0 // q + 1)
    img = np.full((d - b, c - a, 3), VUOTO, np.uint8)
    for j in range(b // TESSERA, (d - 1) // TESSERA + 1):
        for i in range(a // TESSERA, (c - 1) // TESSERA + 1):
            f = cartella / str(k) / f"{i}_{j}.jpg"
            if not f.exists():
                continue
            t = cv2.imdecode(np.fromfile(f, np.uint8), 1)
            u, v = i * TESSERA - a, j * TESSERA - b
            sx, sy = max(0, -u), max(0, -v)
            ex, ey = min(t.shape[1], c - a - u), min(t.shape[0], d - b - v)
            if ex > sx and ey > sy:
                img[v + sy:v + ey, u + sx:u + ex] = t[sy:ey, sx:ex]
    s = min(1.0, massimo / max(img.shape[:2]))
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return img, s / q

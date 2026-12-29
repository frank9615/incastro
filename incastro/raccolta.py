"""Dalle foto del tavolo all'elenco dei pezzi: ognuno una volta sola, con numero, bordo preciso e ritaglio.

Percorso: si cercano i pezzi in ogni foto, si uniscono le foto in un piano solo, si riconosce lo stesso
pezzo visto in più foto, se ne misura il bordo in tutte e si tiene per ogni tratto la foto che lo vede
meglio (quella da cui il cartone di fianco non si vede).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

from . import forma as fo
from . import mosaico as mo
from . import pezzi as pz
from .forma import _normali, area, ricampiona
from .lavoro import mappa


@lru_cache(maxsize=3)
def _apri(file: str) -> np.ndarray:
    im = cv2.imdecode(np.fromfile(file, np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        raise OSError(f"non riesco ad aprire {file}")
    return im


@dataclass
class Foto:
    """Una foto già dritta, su disco: si legge quando serve, tenerle tutte aperte occuperebbe gigabyte."""
    file: Path
    larghezza: int
    altezza: int
    focale35: float | None = None
    nome: str = ""

    def leggi(self) -> np.ndarray:
        return _apri(str(self.file))


@dataclass
class Analisi:
    """Quello che si ricava da una foto sola, appena arriva."""
    trovati: list[pz.Trovato]
    tavolo: pz.Tavolo
    punti: tuple[np.ndarray, np.ndarray]
    lato: float = 0.0                   # lato tipico di un pezzo, in pixel
    nitidezza: float = 0.0


def analizza_foto(file: Path | str) -> Analisi:
    im = _apri(str(file))
    T, tav = pz.trova(im)
    m = np.zeros(im.shape[:2], np.uint8)
    for x in T:
        cv2.fillPoly(m, [np.round(x.contorno).astype(np.int32)], 255)
    m = cv2.erode(m, np.ones((5, 5), np.uint8))
    interi = [x for x in T if not x.bordo_foto]
    return Analisi(T, tav, mo.punti(im, m), float(np.sqrt(np.median([x.area for x in interi]))) if interi else 0.0,
                   float(np.median([x.nitidezza for x in interi])) if interi else 0.0)


@dataclass
class Pezzo:
    centro: np.ndarray                  # sul piano del tavolo
    contorno: np.ndarray                # bordo della faccia, sul piano
    foto: int                           # la foto che lo mostra meglio
    viste: list[tuple[int, int]]        # (foto, indice fra i pezzi trovati in quella foto)
    gruppo: int = 0
    attaccato: bool = False
    tagliato: bool = False              # nessuna foto lo mostra intero
    nitidezza: float = 0.0
    taglio: np.ndarray | None = None    # i punti del contorno dove la foto finiva


@dataclass
class Raccolta:
    foto: list[Foto]
    mosaico: mo.Mosaico
    pezzi: list[Pezzo]                  # in ordine di numero: pezzi[0] è il numero 1
    casella: float                      # lato tipico di un pezzo (radice dell'area) sul piano
    trovati: list[list[pz.Trovato]]
    spessore: float = mo.SPESSORE
    avvisi: list[dict] = field(default_factory=list)


Avanza = Callable[[str, float], None]


def raccogli(foto: list[Foto], analisi: list[Analisi] | None = None, avanza: Avanza | None = None) -> Raccolta:
    """Tutto il percorso, dalle foto ai pezzi numerati. `analisi`: se già fatta all'arrivo delle foto."""
    dire = avanza or (lambda testo, quota: None)
    if analisi is None:
        dire("Cerco i pezzi nelle foto", 0.0)
        analisi = mappa(analizza_foto, [f.file for f in foto], lambda q: dire("Cerco i pezzi nelle foto", 0.35 * q))
    dire("Unisco le foto", 0.35)
    mos = mo.unisci([a.punti for a in analisi], [(f.larghezza, f.altezza) for f in foto],
                    [mo.focale_pixel({"focale35": f.focale35}, f.larghezza, f.altezza) for f in foto],
                    lambda q: dire("Unisco le foto", 0.35 + 0.25 * q))
    r = Raccolta(foto, mos, [], 1.0, [a.trovati for a in analisi])
    _riconosci(r)
    if any(sum(v.gruppo == g for v in mos.viste) <= 3 for g in range(mos.gruppi)):
        _metti_in_piano(r)
    dire("Seguo i bordi dei pezzi", 0.62)
    _bordi(r, [a.tavolo for a in analisi], lambda q: dire("Seguo i bordi dei pezzi", 0.62 + 0.36 * q))
    _numera(r)
    _avvisi(r)
    dire("Pezzi pronti", 1.0)
    return r


def _metti_in_piano(r: Raccolta) -> None:
    """Con poche foto l'inclinazione del telefono si ricava dai pezzi: tutti uguali, angoli retti."""
    contorni = [r.mosaico.viste[p.foto].verso_piano(r.trovati[p.foto][p.viste[0][1]].contorno) for p in r.pezzi]
    forme = mappa(fo.analizza, contorni, insieme=32)
    misure = fo.misure_tipiche(forme)
    if misure is None:
        return
    buone = [(p.gruppo, f.angoli) for p, f in zip(r.pezzi, forme, strict=True) if f is not None and f.qualita > 0.5]
    mo.raddrizza(r.mosaico, buone)
    r.pezzi = []
    _riconosci(r)


def _riconosci(r: Raccolta) -> None:
    """Lo stesso pezzo visto in più foto diventa un pezzo solo."""
    mos = r.mosaico
    voci = []  # (gruppo, foto, indice, centro, lato, trovato)
    for k, (v, T) in enumerate(zip(mos.viste, r.trovati, strict=True)):
        for i, t in enumerate(T):
            piano = v.verso_piano(t.contorno)
            voci.append((v.gruppo, k, i, piano.mean(0), np.sqrt(abs(area(piano))), t))
    if not voci:
        return
    buoni = [v[4] for v in voci if not v[5].bordo_foto]
    r.casella = float(np.median(buoni or [v[4] for v in voci]))
    # le foto migliori per prime: pezzo intero, non diviso a forza, visto dall'alto
    voto = [(v[5].bordo_foto * 3 + v[5].attaccato * 0.4 + (not 0.6 < v[4] / r.casella < 1.45) * 2
             + mos.viste[v[1]].sbieco(v[3])) for v in voci]
    ordine = np.argsort(voto)
    for g in range(mos.gruppi):
        scelti: list[Pezzo] = []
        centri = np.zeros((0, 2))
        for k in ordine:
            gg, f, i, c, lato, t = voci[k]
            if gg != g:
                continue
            if len(centri):
                d = np.hypot(*(centri - c).T)
                j = int(d.argmin())
                raggio = 0.45 if not t.bordo_foto else 0.75
                if d[j] < raggio * r.casella:
                    if not t.bordo_foto and all(q != f for q, _ in scelti[j].viste):
                        scelti[j].viste.append((f, i))
                    continue
                if t.bordo_foto and d[j] < 1.1 * r.casella and lato < 0.8 * r.casella:
                    continue  # un pezzetto rimasto fuori dal bordo della foto
            if lato < 0.6 * r.casella:
                continue
            scelti.append(Pezzo(c, np.zeros((0, 2)), f, [(f, i)], g, t.attaccato, t.bordo_foto, t.nitidezza))
            centri = np.vstack([centri, c])
        r.pezzi += scelti


def _bordi(r: Raccolta, tavoli: list, avanza: Callable[[float], None]) -> None:
    """Il bordo della faccia di ogni pezzo, fuso da tutte le foto in cui si vede intero."""
    mos = r.mosaico
    # al massimo le tre viste migliori per pezzo
    compiti: dict[int, list] = {}
    for n, p in enumerate(r.pezzi):
        p.viste.sort(key=lambda fi, p=p: mos.viste[fi[0]].sbieco(p.centro) + r.trovati[fi[0]][fi[1]].attaccato)
        p.viste = p.viste[:3]
        p.foto = p.viste[0][0]
        for f, i in p.viste:
            compiti.setdefault(f, []).append((n, i))
    lavori = [(r.foto[f].file, f, mos.viste[f], tavoli[f], r.spessore * r.casella,
               [(n, r.trovati[f][i], r.pezzi[n].centro) for n, i in c]) for f, c in compiti.items()]
    risultati: dict[int, list] = {n: [] for n in range(len(r.pezzi))}
    colori: dict[int, list] = {n: [] for n in range(len(r.pezzi))}
    for out in mappa(_bordi_foto, lavori, avanza):
        for n, f, c, w, medio in out:
            risultati[n].append((f, c, w))
            colori[n].append((f, medio))
    # lo stesso pezzo in due foto deve avere lo stesso colore: da qui la correzione di ogni foto
    mo.pareggia(mos, [(f, g, a, b) for v in colori.values() for k, (f, a) in enumerate(v) for g, b in v[k + 1:]])
    for n, p in enumerate(r.pezzi):
        viste = sorted(risultati[n], key=lambda x, p=p: [f for f, _ in p.viste].index(x[0]))
        p.contorno = _fondi(viste, r.casella)
        p.centro = p.contorno.mean(0)
        if p.tagliato:
            f, i = p.viste[0]
            c, v = r.trovati[f][i].contorno, mos.viste[f]
            p.taglio = v.verso_piano(c[((c < 8) | (c > np.array([v.larghezza, v.altezza]) - 9)).any(1)])


def _bordi_foto(lavoro: tuple) -> list:
    file, f, v, tav, spessore, compiti = lavoro
    im = _apri(str(file))
    lavori = [(n, t, v.cartone(centro, spessore)) for n, t, centro in compiti]
    larghi = sorted((l for l in lavori if not l[1].bordo_foto), key=lambda l: -np.hypot(*l[2]))[:24]
    if larghi and np.hypot(*larghi[0][2]) > 3:
        pz.impara_cartone(im, tav, [(t.contorno, b) for _, t, b in larghi])
    out = []
    for n, t, b in lavori:
        c, w = (t.contorno, np.zeros(len(t.contorno))) if t.bordo_foto else pz.faccia(im, t.contorno, b, tav)
        out.append((n, f, v.verso_piano(c), w, _colore_medio(im, c)))
    return out


def _colore_medio(im: np.ndarray, c: np.ndarray) -> np.ndarray:
    a, b = np.maximum(np.floor(c.min(0)).astype(int), 0), np.ceil(c.max(0)).astype(int) + 1
    zona = im[a[1]:b[1], a[0]:b[0]]
    m = np.zeros(zona.shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(c - a).astype(np.int32)], 1)
    lato = max(3, int(0.06 * (b - a).max()))
    piccola = cv2.erode(m, np.ones((lato, lato), np.uint8), borderValue=0)
    return np.array(cv2.mean(zona, piccola if piccola.any() else m)[:3])


def _fondi(viste: list, casella: float) -> np.ndarray:
    """Media dei bordi visti da più foto: ogni punto pesa di più dove il cartone non si vedeva."""
    _, base, w0 = viste[0]
    n = max(200, len(base))
    if len(viste) == 1:
        return ricampiona(base, n, chiuso=True)
    norm = _normali(base)
    somme, pesi = np.zeros(len(base)), 1 / (1 + (w0 / 2.0) ** 2)
    for _, c, w in viste[1:]:
        # un piccolo spostamento rigido fra le due foto è un errore di unione: si toglie
        A = cKDTree(c)
        sposta = np.zeros(2)
        for _ in range(3):
            d, i = A.query(base + sposta)
            e = ((c[i] - base - sposta) * norm).sum(1)
            ok = np.abs(e) < 0.04 * casella
            if ok.sum() < 30:
                break
            sposta = sposta + np.linalg.lstsq(norm[ok], e[ok], rcond=None)[0]
        d, i = A.query(base + sposta)
        e = ((c[i] - base - sposta) * norm).sum(1)
        ok = (np.abs(e) < 0.05 * casella) & (d < 0.07 * casella)
        q = np.where(ok, 1 / (1 + (w[i] / 2.0) ** 2), 0)
        somme += q * np.where(ok, e, 0)
        pesi = pesi + q
    # la correzione passa liscia da un tratto all'altro
    num = gaussian_filter1d(somme, 1.0, mode="wrap")
    den = gaussian_filter1d(pesi, 1.0, mode="wrap")
    return ricampiona(base + norm * (num / np.maximum(den, 1e-6))[:, None], n, chiuso=True)


def _numera(r: Raccolta) -> None:
    """Numeri in ordine di lettura: per file, da sinistra a destra, anche se le file sono storte."""
    fuori: list[Pezzo] = []
    for g in range(r.mosaico.gruppi):
        P = [p for p in r.pezzi if p.gruppo == g]
        if not P:
            continue
        C = np.array([p.centro for p in P])
        d = cKDTree(C).query(C, k=min(2, len(C)))[0]
        passo = float(np.median(d[:, -1])) if len(C) > 1 else r.casella
        liberi = np.ones(len(P), bool)
        file = []
        while liberi.any():
            k = int(np.argmin(np.where(liberi, C[:, 1] + 0.15 * C[:, 0], np.inf)))
            fila = [k]
            liberi[k] = False
            for verso in (1, -1):
                qui = k
                while True:
                    dx, dy = verso * (C[:, 0] - C[qui, 0]), C[:, 1] - C[qui, 1]
                    ok = liberi & (dx > 0.2 * passo) & (dx < 2.6 * passo) & (np.abs(dy) < 0.62 * passo)
                    if not ok.any():
                        break
                    qui = int(np.argmin(np.where(ok, dx + 1.6 * np.abs(dy), np.inf)))
                    liberi[qui] = False
                    fila.append(qui)
            file.append(sorted(fila, key=lambda q: C[q, 0]))
        file.sort(key=lambda f: float(np.median(C[f, 1])))
        fuori += [P[q] for f in file for q in f]
    r.pezzi = fuori


def _avvisi(r: Raccolta) -> None:
    for n, p in enumerate(r.pezzi):
        a = abs(area(p.contorno)) / r.casella ** 2
        if p.tagliato:
            r.avvisi.append({"pezzo": n, "tipo": "tagliato", "testo": "tagliato dal bordo della foto"})
        elif p.attaccato:
            r.avvisi.append({"pezzo": n, "tipo": "attaccato", "testo": "toccava un altro pezzo"})
        elif a > 1.6:
            r.avvisi.append({"pezzo": n, "tipo": "grande", "testo": "troppo grande: forse sono due pezzi"})
        elif a < 0.6:
            r.avvisi.append({"pezzo": n, "tipo": "piccolo", "testo": "troppo piccolo: forse non è un pezzo"})


def ritaglio(r: Raccolta, p: Pezzo, px_casella: float, margine: float = 0.10,
             immagine: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Il pezzo visto dall'alto: (immagine BGR, alfa 0..1, origine, scala).

    Un punto (x, y) del piano sta nel ritaglio in ((x, y) - origine) * scala.
    """
    s = px_casella / r.casella
    m = margine * r.casella
    o, f = p.contorno.min(0) - m, p.contorno.max(0) + m
    w, h = np.ceil((f - o) * s).astype(int)
    im = r.foto[p.foto].leggi() if immagine is None else immagine
    v = r.mosaico.viste[p.foto]
    gx, gy = np.meshgrid(np.arange(w), np.arange(h))
    q = v.verso_foto(np.stack([gx, gy], -1) / s + o)
    a, b = np.floor(q.reshape(-1, 2).min(0)).astype(int) - 3, np.ceil(q.reshape(-1, 2).max(0)).astype(int) + 4
    a, b = np.maximum(a, 0), np.minimum(b, (im.shape[1], im.shape[0]))
    zona = im[a[1]:b[1], a[0]:b[0]]
    rid = np.hypot(*(q[0, -1] - q[0, 0])) / max(w - 1, 1)  # pixel di foto per pixel di ritaglio
    if rid > 1.3:
        zona = cv2.GaussianBlur(zona, (0, 0), 0.42 * rid)
    q = (q - a).astype(np.float32)
    col = cv2.remap(zona, q[..., 0], q[..., 1], cv2.INTER_LINEAR if rid > 0.7 else cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_REPLICATE)
    col = np.clip(col.astype(np.float32) * r.mosaico.guadagni[p.foto], 0, 255).astype(np.uint8)
    alfa = np.zeros((h, w), np.uint8)
    cv2.fillPoly(alfa, [np.round(((p.contorno - o) * s) * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
    return col, alfa.astype(np.float32) / 255, o, s

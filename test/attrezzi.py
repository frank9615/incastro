"""Attrezzi comuni alle prove: chi ascolta le notizie, chi aspetta, chi confronta con la risposta giusta."""

from __future__ import annotations

import copy
import io
import json
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Self

import cv2
import numpy as np
from PIL import Image

from incastro import confronto as cf
from incastro import forma as fo
from incastro import soluzione as so
from incastro.motore import Motore
from incastro.progetto import Archivio, Puzzle

from . import finto as fi

PAZIENZA = 150.0        # il computer può essere carico: una prova lenta non è una prova sbagliata


class InCasa:
    """Al posto dei processi separati: fa i conti subito, qui."""
    _processes = None

    def submit(self, f: Callable, *argomenti) -> Future:
        fatto = Future()
        try:
            fatto.set_result(f(*argomenti))
        except Exception as e:      # noqa: BLE001 - come i processi veri: l'errore arriva a chi aspetta il risultato
            fatto.set_exception(e)
        return fatto

    def shutdown(self, **_) -> None:
        pass


class Ascolto:
    """Al posto delle pagine aperte: si ricorda le notizie mandate dal motore."""

    def __init__(self):
        self.sentite: list[tuple[str, dict]] = []
        self._blocco = threading.Lock()

    def __call__(self, tipo: str, dati: dict) -> None:
        with self._blocco:
            self.sentite.append((tipo, copy.deepcopy(dati)))

    def di(self, tipo: str) -> list[dict]:
        with self._blocco:
            return [d for t, d in self.sentite if t == tipo]


def aspetta(cosa: Callable[[], object], secondi: float = PAZIENZA, che: str = "") -> object:
    """Finché `cosa()` non dice sì; restituisce quello che ha detto."""
    fine = time.monotonic() + secondi
    while not (esito := cosa()):
        if time.monotonic() > fine:
            raise AssertionError(f"dopo {secondi:.0f} s ancora niente{': ' + che if che else ''}")
        time.sleep(0.02)
    return esito


class ClaudeFinto:
    """Prepara `claude_finto.py`: un programma `claude` installato in una cartella sua, col copione da recitare."""

    def __init__(self, cartella: Path, versione: str = "2.1.300", accesso: dict | str | None = None):
        cartella.mkdir(parents=True)
        self.cartella = cartella
        self.dati = {"versione": versione, "accesso": accesso or {"loggedIn": True, "subscriptionType": "max"}, "sessioni": [[]]}
        self._scrivi()
        riga = f'"{sys.executable}" -I -S "{Path(__file__).with_name("claude_finto.py")}" "{cartella}"'
        self.programma = cartella / ("claude.cmd" if sys.platform == "win32" else "claude")
        self.programma.write_text(f"@{riga} %*\r\n" if sys.platform == "win32" else f'#!/bin/sh\nexec {riga} "$@"\n', newline="")
        self.programma.chmod(0o755)

    def _scrivi(self) -> None:
        (self.cartella / "copione.json").write_text(json.dumps(self.dati, ensure_ascii=False), encoding="utf-8")

    def recita(self, *sessioni: list[dict]) -> None:
        """Che cosa farà: una lista di passi per ogni volta che viene lanciato (l'ultima vale anche per le successive)."""
        self.dati["sessioni"] = list(sessioni)
        self._scrivi()

    def accesso(self, dati: dict | str) -> None:
        self.dati["accesso"] = dati
        self._scrivi()

    def via(self, segnale: str) -> None:
        """Fa ripartire chi era fermo a `{"aspetta": segnale}`."""
        (self.cartella / segnale).touch()

    @property
    def diari(self) -> list[dict]:
        """Che cosa ha ricevuto ogni volta: argomenti, istruzioni, richiesta, risposte degli strumenti."""
        file = sorted(self.cartella.glob("diario-*.json"), key=lambda f: int(f.stem.split("-")[1]))
        return [json.loads(f.read_text(encoding="utf-8")) for f in file]


class Pronto:
    """Una cartella dati col suo archivio e il suo motore acceso, come quando si apre l'app."""

    def __init__(self, finto: fi.Finto, casa: Path):
        self.finto, self.casa = finto, Path(casa)
        self.eventi = Ascolto()

    def __enter__(self) -> Self:
        self.archivio = Archivio(self.casa)
        self.motore = Motore(self.archivio, self.eventi)
        self.puzzle: Puzzle | None = next(iter(self.archivio.elenco()), None)
        return self

    def __exit__(self, *_) -> None:
        self.motore.chiudi()

    def nuovo(self, nome: str = "Prova", scarto: float = 0.005, dichiarati: int | None = None) -> Puzzle:
        """Un puzzle con la figura della scatola; gli angoli non sono mai segnati al punto giusto."""
        self.puzzle = p = self.archivio.nuovo(nome)
        p.metti_figura(self.finto.figura)
        q = self.finto.angoli
        rng = np.random.default_rng(5)
        with p as d:
            d["figura"]["angoli"] = (q + rng.uniform(-1, 1, (4, 2)) * scarto * np.hypot(*(q[2] - q[0]))).tolist()
            d["figura"] |= {"da": "mano", "dichiarati": dichiarati}
        return p

    def aggiungi(self, *file: Path) -> list[dict]:
        voci = [self.puzzle.aggiungi_foto(f, f.name) for f in file]
        self.motore.chiedi(self.puzzle, "foto")
        return voci

    def fermo(self, secondi: float = PAZIENZA) -> dict:
        """Aspetta che non ci sia più niente da fare; restituisce i dati del puzzle."""
        aspetta(lambda: not self.motore.occupato(self.puzzle), secondi, f"lavoro in corso: {self.motore.lavori}")
        return self.puzzle.copia()

    def scena(self, nome: str) -> dict:
        return json.loads(self.puzzle.file(f"{nome}.json").read_text(encoding="utf-8"))

    @property
    def verita(self) -> np.ndarray:
        """Per ogni numero (meno uno), quale pezzo finto è davvero."""
        return chi_e(self.finto, self.motore.leggi(self.puzzle, "raccolta"))


def prepara(finto: fi.Finto, casa: Path) -> Pronto:
    """Tutto il percorso, dalle foto alla soluzione."""
    with Pronto(finto, casa) as p:
        p.nuovo()
        p.aggiungi(*(f.file for f in finto.foto))
        p.motore.risolvi(p.puzzle)
        d = p.fermo()
        assert d["soluzione"]["stato"] == "pronta", d["soluzione"]
    return p


def indizi_veri(immagine: np.ndarray, righe: int, colonne: int, seme: int = 0, px: int = 48) -> so.Indizi:
    """Quello che si saprebbe dei pezzi con foto perfette, nell'ordine delle caselle: niente foto da fare e da leggere.

    Manca il confronto fra i lati. `px`: quanti punti è larga una casella.
    """
    rng = np.random.default_rng(seme)
    h, w = immagine.shape[:2]
    t = fi.taglia(righe, colonne, w * righe / (h * colonne), rng)
    k, m = px / fi.LATO, round(1.1 * px)
    stampa = cv2.resize(immagine, (round(t.larghezza * k), round(t.altezza * k)), interpolation=cv2.INTER_AREA)
    forme, ritagli = [], []
    for c, centro in enumerate(t.centri):
        ang, primo = rng.uniform(0, 2 * np.pi), int(rng.integers(4))
        contorno, angoli = (fi.gira((p - centro) * k, ang) + m for p in (t.contorni[c], t.angoli[c]))
        A = np.array([[np.cos(ang), -np.sin(ang), 0], [np.sin(ang), np.cos(ang), 0]])
        A[:, 2] = m - A[:, :2] @ (centro * k)
        alfa = np.zeros((2 * m, 2 * m), np.uint8)
        cv2.fillPoly(alfa, [np.round(contorno * 16).astype(np.int32)], 1, shift=4)
        ritagli.append((cv2.warpAffine(stampa, A, (2 * m, 2 * m)), alfa.astype(np.float32), np.zeros(2), 1.0))
        angoli = np.roll(angoli, -primo, 0)
        forme.append(fo.Forma(contorno, angoli, np.roll(t.tipi[c], -primo), np.hypot(*(np.roll(angoli, -1, 0) - angoli).T),
                              np.zeros((4, fo.PUNTI_LATO, 2)), 1.0, float(px)))
    T, M = cf.impronte(ritagli, forme)
    return so.Indizi(forme, float(px), cf.in_lab(T), M, np.zeros((1, 1), np.float32))


def chi_e(finto: fi.Finto, r, foto: list[int] | None = None) -> np.ndarray:
    """Quale pezzo finto è ogni pezzo trovato (-1: nessuno). `foto`: quali foto del finto sono state date, in ordine."""
    foto = foto or list(range(len(finto.foto)))
    fuori = np.full(len(r.pezzi), -1)
    for n, p in enumerate(r.pezzi):
        k, i = p.viste[0]
        d = np.hypot(*(finto.foto[foto[k]].centri - r.trovati[k][i].contorno.mean(0)).T)
        if d.min() < 0.4 * r.casella:
            fuori[n] = int(d.argmin())
    return fuori


def al_posto(finto: fi.Finto, vero: np.ndarray, pezzo: np.ndarray) -> np.ndarray:
    """Per ogni casella: c'è il suo pezzo?"""
    pezzo = np.asarray(pezzo)
    return np.array([p >= 0 and vero[p] >= 0 and finto.casella[vero[p]] == c for c, p in enumerate(pezzo)])


def storti(finto: fi.Finto, vero: np.ndarray, caselle: list[dict]) -> np.ndarray:
    """Di quanti gradi sbaglia il verso scritto in ogni casella piena della scena del puzzle finito.

    Quanto il tavolo sia girato rispetto alla foto non si sa: conta solo che sia lo stesso per tutti.
    """
    e = np.array([k["g"] + np.degrees(finto.angolo[vero[k["n"] - 1]]) for k in caselle if "g" in k])
    comune = np.degrees(np.angle(np.exp(1j * np.radians(e)).mean()))
    return (e - comune + 180) % 360 - 180


def immagine(larghezza: int = 60, altezza: int = 40, formato: str = "JPEG", **opzioni) -> bytes:
    """Un'immagine coi quattro quarti di colore diverso: rosso, verde, blu, giallo, in senso orario."""
    f = io.BytesIO()
    quadri(larghezza, altezza).save(f, formato, **opzioni)
    return f.getvalue()


ROSSO, VERDE, BLU, GIALLO = (210, 30, 30), (30, 160, 40), (30, 50, 200), (230, 200, 30)


def quadri(larghezza: int, altezza: int) -> Image.Image:
    a = np.zeros((altezza, larghezza, 3), np.uint8)
    y, x = altezza // 2, larghezza // 2
    a[:y, :x], a[:y, x:], a[y:, x:], a[y:, :x] = ROSSO, VERDE, BLU, GIALLO
    return Image.fromarray(a)


def quarti(im: Image.Image) -> list[tuple[int, int, int]]:
    """Il colore dei quattro quarti di un'immagine, dallo stesso angolo e nello stesso verso di `quadri`."""
    im = im.convert("RGB")
    w, h = im.size
    return [im.getpixel(p) for p in ((w // 4, h // 4), (3 * w // 4, h // 4), (3 * w // 4, 3 * h // 4), (w // 4, 3 * h // 4))]


def simili(a: list[tuple], b: list[tuple], scarto: int = 30) -> bool:
    return bool((np.abs(np.array(a, int) - np.array(b, int)) <= scarto).all())

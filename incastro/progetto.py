"""Un puzzle su disco: una cartella con le foto, la figura, i conti già fatti e a che punto è il montaggio."""

from __future__ import annotations

import copy
import io
import json
import os
import pickle
import re
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()      # le foto dell'iPhone
except ImportError:
    pass

Image.MAX_IMAGE_PIXELS = 220_000_000
FOTO_MASSIMA = 24.5e6           # punti della copia di lavoro: oltre, le foto dei telefoni non hanno più dettaglio
FIGURA_MASSIMA = 4000
_NOME = re.compile(r"[a-z0-9]{4,20}")


class FotoIllegibile(ValueError):
    pass


def casa() -> Path:
    """Dove stanno i puzzle: nella cartella dati dell'utente, fuori dai documenti."""
    if os.environ.get("INCASTRO_CASA"):
        return Path(os.environ["INCASTRO_CASA"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Incastro"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Incastro"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "incastro"


def _json(dati: Any) -> Any:
    if isinstance(dati, np.ndarray):
        return dati.tolist()
    if isinstance(dati, np.generic):
        return dati.item()
    raise TypeError(type(dati).__name__)


def scrivi_json(file: Path, dati: Any) -> None:
    """Scrive tutto o niente: se il computer si spegne a metà resta il file di prima."""
    provvisorio = file.with_suffix(f".{secrets.token_hex(3)}.tmp")
    provvisorio.write_text(json.dumps(dati, ensure_ascii=False, default=_json), encoding="utf-8")
    for prova in range(20):
        try:
            provvisorio.replace(file)
            return
        except PermissionError:     # Windows: qualcuno lo sta leggendo in questo istante
            time.sleep(0.02 * (prova + 1))
    provvisorio.unlink(missing_ok=True)
    raise PermissionError(f"non riesco a scrivere {file.name}")


def scrivi_dati(file: Path, dati: Any) -> None:
    provvisorio = file.with_suffix(".parte")
    with open(provvisorio, "wb") as f:
        pickle.dump(dati, f, protocol=5)
    provvisorio.replace(file)


def leggi_dati(file: Path) -> Any:
    with open(file, "rb") as f:
        return pickle.load(f)


def apri_immagine(dati: bytes, massimo: float) -> tuple[Image.Image, dict]:
    """Un'immagine qualsiasi (JPEG, HEIC, PNG...), messa dritta, con quello che dicono i dati dello scatto."""
    try:
        im = Image.open(io.BytesIO(dati))
        exif = im.getexif()
        scatto = exif.get_ifd(0x8769)
        eq = scatto.get(0xA405)
        info = {"focale35": float(eq) if eq else None, "presa": str(scatto.get(0x9003) or "") or None}
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            sotto = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(sotto, im)
        im = im.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
        raise FotoIllegibile("Questo file non è una foto che so aprire.") from e
    s = np.sqrt(massimo / (im.width * im.height))
    if s < 1:
        im = im.resize((round(im.width * s), round(im.height * s)), Image.Resampling.LANCZOS)
    return im, info


VUOTO = {
    "nome": "", "figura": None, "foto": [], "raccolta": None, "soluzione": None,
    "montaggio": {"ordine": "bordo", "messi": [], "fissi": {}, "vietati": [], "saltati": []},
    "claude": {"messaggi": []},
}


class Puzzle:
    """Le modifiche a `dati` si fanno dentro `with puzzle:` e all'uscita vengono salvate."""

    def __init__(self, cartella: Path):
        self.cartella = cartella
        self.id = cartella.name
        self._blocco = threading.RLock()
        self._dentro = 0
        file = cartella / "puzzle.json"
        self.dati = copy.deepcopy(VUOTO) | json.loads(file.read_text(encoding="utf-8"))

    def __enter__(self) -> dict:
        self._blocco.acquire()
        self._dentro += 1
        return self.dati

    def __exit__(self, tipo, valore, traccia) -> None:
        try:
            self._dentro -= 1
            if tipo is None and self._dentro == 0:
                self.dati["aggiornato"] = time.time()
                scrivi_json(self.cartella / "puzzle.json", self.dati)
        finally:
            self._blocco.release()

    def copia(self) -> dict:
        with self._blocco:
            return copy.deepcopy(self.dati)

    # --- file -------------------------------------------------------------------------------
    def file(self, nome: str) -> Path:
        return self.cartella / nome

    def foto_file(self, ident: str) -> Path:
        return self.cartella / "foto" / f"{ident}.jpg"

    def metti_figura(self, dati: bytes) -> dict:
        im, _ = apri_immagine(dati, FIGURA_MASSIMA ** 2)
        im.thumbnail((FIGURA_MASSIMA, FIGURA_MASSIMA), Image.Resampling.LANCZOS)
        versione = secrets.token_hex(3)
        im.save(self.file(f"figura-{versione}.jpg"), quality=94)
        with self as d:
            vecchia = d["figura"]
            m = 0.04
            w, h = im.size
            d["figura"] = {"file": f"figura-{versione}.jpg", "larghezza": w, "altezza": h, "da": "prova",
                           "angoli": [[w * m, h * m], [w * (1 - m), h * m], [w * (1 - m), h * (1 - m)], [w * m, h * (1 - m)]],
                           "dichiarati": None, "titolo": None, "marca": None}
            d["soluzione"] = None
            if vecchia:
                self.file(vecchia["file"]).unlink(missing_ok=True)
            return d["figura"]

    def leggi_figura(self) -> np.ndarray:
        im = cv2.imdecode(np.fromfile(self.file(self.dati["figura"]["file"]), np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            raise FotoIllegibile("La figura del puzzle non si apre più: ricaricala.")
        return im

    def aggiungi_foto(self, dati: bytes, nome: str) -> dict:
        im, info = apri_immagine(dati, FOTO_MASSIMA)
        ident = secrets.token_hex(4)
        self.cartella.joinpath("foto").mkdir(exist_ok=True)
        im.save(self.foto_file(ident), quality=95, subsampling=0)
        mini = im.copy()
        mini.thumbnail((640, 640), Image.Resampling.LANCZOS)
        mini.save(self.cartella / "foto" / f"{ident}.mini.jpg", quality=80)
        voce = {"id": ident, "nome": nome[:120], "larghezza": im.width, "altezza": im.height, **info,
                "arrivata": time.time(), "stato": "attesa"}
        with self as d:
            d["foto"].append(voce)
        return voce

    def togli_foto(self, ident: str) -> None:
        with self as d:
            d["foto"] = [f for f in d["foto"] if f["id"] != ident]
        for f in self.cartella.joinpath("foto").glob(f"{ident}.*"):
            f.unlink(missing_ok=True)


class Archivio:
    """Tutti i puzzle di questo computer."""

    def __init__(self, cartella: Path | None = None):
        self.cartella = (cartella or casa()) / "puzzle"
        self.cartella.mkdir(parents=True, exist_ok=True)
        self._aperti: dict[str, Puzzle] = {}
        self._blocco = threading.Lock()

    def elenco(self) -> list[Puzzle]:
        fuori = []
        for f in self.cartella.glob("*/puzzle.json"):
            try:
                fuori.append(self.apri(f.parent.name))
            except (KeyError, ValueError, OSError):
                continue        # una cartella rovinata non deve nascondere le altre
        return sorted(fuori, key=lambda p: -p.dati.get("aggiornato", 0))

    def apri(self, ident: str) -> Puzzle:
        if not _NOME.fullmatch(ident) or not (self.cartella / ident / "puzzle.json").exists():
            raise KeyError(ident)
        with self._blocco:
            if ident not in self._aperti:
                self._aperti[ident] = Puzzle(self.cartella / ident)
            return self._aperti[ident]

    def nuovo(self, nome: str = "") -> Puzzle:
        ident = secrets.token_hex(4)
        c = self.cartella / ident
        c.mkdir()
        scrivi_json(c / "puzzle.json", copy.deepcopy(VUOTO) | {
            "id": ident, "nome": nome.strip()[:80], "creato": time.time(), "aggiornato": time.time()})
        return self.apri(ident)

    def elimina(self, ident: str) -> None:
        p = self.apri(ident)
        with self._blocco:
            self._aperti.pop(ident, None)
        shutil.rmtree(p.cartella)

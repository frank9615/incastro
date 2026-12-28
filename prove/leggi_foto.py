"""Apre le foto di una cartella come fa l'app."""
from functools import lru_cache
from pathlib import Path

import cv2
from PIL import Image

from incastro.raccolta import Foto


def cartella(c: Path) -> list[Foto]:
    out = []
    for f in sorted(c.glob("foto_*.jpg")):
        im = Image.open(f)
        eq = im.getexif().get_ifd(0x8769).get(0xA405)
        leggi = lru_cache(maxsize=1)(lambda f=f: cv2.imread(str(f)))
        out.append(Foto(leggi, *im.size, float(eq) if eq else None, f.name))
    return out

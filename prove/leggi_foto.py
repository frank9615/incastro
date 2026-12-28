"""Apre le foto di una cartella come fa l'app."""
from pathlib import Path

from PIL import Image

from incastro.raccolta import Foto


def cartella(c: Path) -> list[Foto]:
    out = []
    for f in sorted(c.glob("foto_*.jpg")):
        with Image.open(f) as im:
            eq = im.getexif().get_ifd(0x8769).get(0xA405)
            out.append(Foto(f, *im.size, float(eq) if eq else None, f.name))
    return out

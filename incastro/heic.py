"""Le foto dell'iPhone (HEIC) le apre il sistema: Windows con le sue estensioni, il Mac con `sips`.

Una libreria che le apre da sola c'è (pillow-heif), ma si porta dietro x265, che ha la licenza GPL.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

_MARCHE = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"}
_LIBRERIE = ", Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35"


class NonSiApre(ValueError):
    """Con la frase per chi usa l'app."""


def in_jpeg(dati: bytes | Path) -> bytes | Path:
    """Una HEIC diventa un JPEG, con i dati dello scatto. Tutto il resto torna com'è."""
    if isinstance(dati, Path):
        with open(dati, "rb") as f:
            inizio = f.read(64)
    else:
        inizio = dati[:64]
    if inizio[4:8] != b"ftyp" or inizio[8:12] not in _MARCHE or b"avif" in inizio:
        return dati
    with tempfile.TemporaryDirectory(prefix="incastro-", ignore_cleanup_errors=True) as cartella:
        foto, jpeg = Path(cartella, "foto.heic"), Path(cartella, "foto.jpg")
        foto.write_bytes(dati if isinstance(dati, bytes) else dati.read_bytes())
        try:
            (_windows if sys.platform == "win32" else _mac)(foto, jpeg)
            return jpeg.read_bytes()
        except Exception as e:          # gli errori di Windows non hanno un tipo in comune
            raise NonSiApre(
                "Questo computer non sa aprire le foto HEIC dell'iPhone. Mandale dal telefono, con il codice da "
                "inquadrare: arrivano già nel formato giusto."
                + (" Oppure aggiungi a Windows «Estensioni video HEVC», dal Microsoft Store."
                   if sys.platform == "win32" else "")) from e


def _mac(foto: Path, jpeg: Path) -> None:
    subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", "-s", "formatOptions", "97", str(foto), "--out", str(jpeg)],
                   check=True, capture_output=True, timeout=120)


def _windows(foto: Path, jpeg: Path) -> None:
    """Windows la gira già dritta, e nel JPEG non resta scritto nessun verso."""
    import clr
    clr.AddReference("PresentationCore" + _LIBRERIE)
    clr.AddReference("WindowsBase" + _LIBRERIE)
    from System import GC, String, UInt16
    from System.IO import File
    from System.Windows.Media.Imaging import (
        BitmapCacheOption,
        BitmapCreateOptions,
        BitmapDecoder,
        BitmapFrame,
        BitmapMetadata,
        JpegBitmapEncoder,
    )
    dentro, fuori = File.OpenRead(str(foto)), File.Create(str(jpeg))
    try:
        quadro = BitmapDecoder.Create(dentro, BitmapCreateOptions.PreservePixelFormat,
                                      getattr(BitmapCacheOption, "None")).Frames[0]
        scatto = BitmapMetadata("jpg")
        for dato, tipo in ((41989, UInt16), (36867, String)):       # la focale e quando è stata scattata
            valore = quadro.Metadata and quadro.Metadata.GetQuery(f"/ifd/exif/{{ushort={dato}}}")
            if valore is not None:
                scatto.SetQuery(f"/app1/ifd/exif/{{ushort={dato}}}", tipo(valore))
        scrive = JpegBitmapEncoder()
        scrive.QualityLevel = 97
        scrive.Frames.Add(BitmapFrame.Create(quadro, None, scatto, None))
        scrive.Save(fuori)
    finally:
        dentro.Close()
        fuori.Close()
        quadro = scrive = None
        GC.Collect()            # centinaia di MB a foto: da solo aspetterebbe

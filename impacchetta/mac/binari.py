"""Quello che incastro.spec deve sapere dei programmi per Mac: come lasciare fuori i filmati, e quale macOS serve."""
import re
import shutil
from pathlib import Path

from macholib import mach_o
from macholib.MachO import MachO

FILMATI = "cv2/.dylibs/"        # FFmpeg, e quello che gli serve: OpenSSL, X11…


def senza_filmati(voci: list[tuple], lavoro: Path) -> list[tuple]:
    """Le voci da mettere nell'app, senza le librerie con cui OpenCV apre i filmati: qui non servono, e sono 26 MB."""
    voci = [v for v in voci if FILMATI not in v[0] and not (v[2] == "SYMLINK" and FILMATI in v[1])]
    return [(nome, _slegato(file, lavoro), tipo) if re.fullmatch(r"cv2/cv2\.[\w.-]+", nome) else (nome, file, tipo)
            for nome, file, tipo in voci]


def _slegato(modulo: str, lavoro: Path) -> str:
    """Una copia del modulo di OpenCV che parte anche se quelle librerie non ci sono: diventano facoltative, con le
    funzioni che ne prende, come se chi l'ha costruito avesse usato -weak_library. Non toccando i filmati non se ne accorge."""
    copia = lavoro / Path(modulo).name
    shutil.copyfile(modulo, copia)
    testa, = MachO(str(copia)).headers
    pezzi, librerie, funzioni = [], 0, 0
    for comando, dati, nome in testa.commands:
        if comando.cmd == mach_o.LC_LOAD_DYLIB and re.search(rb"/lib(av|sw)\w+\.", nome):
            comando.cmd = mach_o.LC_LOAD_WEAK_DYLIB
            librerie += 1
        elif comando.cmd == mach_o.LC_DYLD_INFO_ONLY:
            pezzi = [(dati.bind_off, dati.bind_size), (dati.lazy_bind_off, dati.lazy_bind_size)]
    with copia.open("r+b") as f:
        testa.write(f)
        for dove, quanto in pezzi:
            f.seek(dove)
            # 0x40 vuol dire «ecco il nome di una funzione», 0x41 «ecco una funzione che può mancare»
            nuovo, n = re.subn(rb"\x40(?=_(?:av|sws|swr)\w+\0)", b"\x41", f.read(quanto))
            f.seek(dove)
            f.write(nuovo)
            funzioni += n
    if not librerie or not funzioni:
        raise SystemExit("OpenCV non è più legato a FFmpeg come prima: guarda senza_filmati in impacchetta/mac/binari.py")
    return str(copia)


def macos_minimo(file: list[str]) -> str:
    """Il macOS più vecchio su cui gira tutto quello che c'è dentro: lo dice ogni libreria, vale la più esigente."""
    versioni = []
    for f in file:
        for testa in MachO(f).headers:
            versioni += [dati.minos if comando.cmd == mach_o.LC_BUILD_VERSION else dati.version
                         for comando, dati, _ in testa.commands
                         if comando.cmd in (mach_o.LC_BUILD_VERSION, mach_o.LC_VERSION_MIN_MACOSX)]
    return f"{max(versioni) >> 16}.{max(versioni) >> 8 & 255}"

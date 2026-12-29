"""Le prove pesanti una alla volta, dentro un recinto: il computer deve restare usabile.

    python -m prove.turno python -m prove.prova_soluzione cervo12

Aspetta il suo turno, in ordine d'arrivo, e che il computer sia libero: memoria e processore. Poi lancia il comando in un
recinto fatto da Windows, da cui non escono nemmeno i processi che lancia lui: al massimo un quarto del processore e 10 GB
di memoria, e se il turno finisce o viene fermato muore tutto insieme. Se la memoria del computer scende troppo la prova
si ferma da sola. Il 29/12/2026 le prove, tante e senza recinto, hanno bloccato il computer: non togliere questi limiti.
"""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path

import psutil

QUI = Path(tempfile.gettempdir())
POSTO, FILA = QUI / "incastro-prova-in-corso.txt", QUI / "incastro-fila"
PAZIENZA = 2400             # secondi
LIBERI, MINIMO = 12.0, 8.0  # GB liberi per partire, e per restare accesi
CARICO = 50.0               # per cento: se il processore è già più occupato di così si aspetta
QUOTA, TETTO = 25, 10       # per cento del processore e GB di memoria per tutta la prova
FILI = "4"


class _Limiti(ctypes.Structure):    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("tempi", ctypes.c_int64 * 2), ("cosa", w.DWORD), ("minimo", ctypes.c_size_t), ("massimo", ctypes.c_size_t),
                ("processi", w.DWORD), ("affinita", ctypes.c_size_t), ("priorita", w.DWORD), ("ordine", w.DWORD),
                ("io", ctypes.c_uint64 * 6), ("memoria_processo", ctypes.c_size_t), ("memoria", ctypes.c_size_t),
                ("picco_processo", ctypes.c_size_t), ("picco", ctypes.c_size_t)]


def recinto() -> None:
    """Chiude questo processo, e tutti quelli che lancerà, dentro i limiti. Se non ci riesce la prova non parte."""
    if sys.platform != "win32":
        return
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    lavoro = k.CreateJobObjectW(None, None)
    limiti = _Limiti(cosa=0x2000 | 0x200 | 0x20, priorita=0x4000, memoria=TETTO << 30)     # muore tutto insieme, memoria, priorità
    processore = (w.DWORD * 2)(0x1 | 0x4, QUOTA * 100)                                    # tetto rigido
    for ok in (lavoro, k.SetInformationJobObject(lavoro, 9, ctypes.byref(limiti), ctypes.sizeof(limiti)),
               k.SetInformationJobObject(lavoro, 15, ctypes.byref(processore), ctypes.sizeof(processore)),
               k.AssignProcessToJobObject(lavoro, k.GetCurrentProcess())):
        if not ok:
            sys.exit(f"turno: il recinto non si chiude (errore {ctypes.get_last_error()}), la prova non parte")


def _vivo(file: Path) -> bool:
    """Il numero di un processo può essere già di un altro, dopo un riavvio: conta anche quando è nato."""
    try:
        return psutil.Process(int(file.read_text().split()[0])).create_time() <= file.stat().st_mtime + 1
    except (OSError, ValueError, IndexError, psutil.Error):
        try:
            return time.time() - file.stat().st_mtime < 5
        except OSError:
            return False


def _libero() -> bool:
    return psutil.virtual_memory().available / 1e9 >= LIBERI and psutil.cpu_percent(4) <= CARICO


def _prendi(comando: list[str]) -> bool:
    if POSTO.exists() and not _vivo(POSTO):
        POSTO.unlink(missing_ok=True)
    if POSTO.exists() or not _libero():
        return False
    try:
        f = os.open(POSTO, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return False
    os.write(f, f"{os.getpid()} {' '.join(comando)[:200]}".encode())
    os.close(f)
    return True


def _lancia(comando: list[str]) -> int:
    recinto()
    p = subprocess.Popen(comando, env=os.environ | dict.fromkeys(
        ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"), FILI))
    while p.poll() is None:
        if psutil.virtual_memory().available / 1e9 < MINIMO:
            for q in psutil.Process(p.pid).children(recursive=True):
                q.kill()
            p.kill()
            print(f"[turno: prova fermata, sul computer restavano meno di {MINIMO:.0f} GB liberi]", flush=True)
            return 3
        time.sleep(0.5)
    return p.returncode


def main():
    comando = sys.argv[1:]
    if comando and comando[0] == "python":
        comando[0] = sys.executable
    inizio = time.time()
    FILA.mkdir(exist_ok=True)
    biglietto = FILA / f"{time.time_ns()}-{os.getpid()}"
    biglietto.write_text(str(os.getpid()))
    preso = False
    try:
        while not preso:
            davanti = [b for b in sorted(FILA.iterdir()) if b.name < biglietto.name]
            for b in [b for b in davanti if not _vivo(b)]:
                b.unlink(missing_ok=True)
                davanti.remove(b)
            preso = not davanti and _prendi(comando)
            if not preso:
                if time.time() - inizio > PAZIENZA:
                    sys.exit(f"turno: ho aspettato {(time.time() - inizio) // 60:.0f} minuti, riprova più tardi")
                time.sleep(2.0)
        biglietto.unlink(missing_ok=True)
        if time.time() - inizio > 6:
            print(f"[turno: ha aspettato {time.time() - inizio:.0f}s]", flush=True)
        codice = _lancia(comando)
    finally:
        biglietto.unlink(missing_ok=True)
        if preso:
            POSTO.unlink(missing_ok=True)
    sys.exit(codice)


if __name__ == "__main__":
    main()

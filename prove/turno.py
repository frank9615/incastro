"""Le prove pesanti a turno, anche se le lanciano in tanti: il computer deve restare usabile.

    python -m prove.turno python -m prove.prova_soluzione cervo12

Aspetta il suo turno, in ordine d'arrivo, e che ci sia memoria libera; poi lancia il comando a bassa
priorità. Due prove insieme solo se la memoria abbonda.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

QUI = Path(tempfile.gettempdir())
POSTI = ((QUI / "incastro-prova-in-corso.txt", 5.0), (QUI / "incastro-prova-in-corso-2.txt", 9.0))     # GB liberi per partire
FILA = QUI / "incastro-fila"
PAZIENZA = 2400     # secondi


def _vivo(file: Path) -> bool:
    try:
        return psutil.pid_exists(int(file.read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        try:
            return time.time() - file.stat().st_mtime < 5
        except OSError:
            return False


def _prendi(comando: list[str]) -> Path | None:
    libera = psutil.virtual_memory().available / 1e9
    for posto, serve in POSTI:
        if posto.exists() and not _vivo(posto):
            posto.unlink(missing_ok=True)
        if libera < serve:
            continue
        try:
            f = os.open(posto, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError:
            continue
        os.write(f, f"{os.getpid()} {' '.join(comando)[:200]}".encode())
        os.close(f)
        return posto
    return None


def main():
    comando = sys.argv[1:]
    if comando and comando[0] == "python":
        comando[0] = sys.executable
    inizio = time.time()
    FILA.mkdir(exist_ok=True)
    biglietto = FILA / f"{time.time_ns()}-{os.getpid()}"
    biglietto.write_text(str(os.getpid()))
    posto = None
    try:
        while posto is None:
            davanti = [b for b in sorted(FILA.iterdir()) if b.name < biglietto.name]
            for b in [b for b in davanti if not _vivo(b)]:
                b.unlink(missing_ok=True)
                davanti.remove(b)
            if not davanti:
                posto = _prendi(comando)
            if posto is None:
                if time.time() - inizio > PAZIENZA:
                    sys.exit(f"turno: ho aspettato {PAZIENZA // 60} minuti, riprova più tardi")
                time.sleep(1.0)
        biglietto.unlink(missing_ok=True)
        attesa = time.time() - inizio
        bassa = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if sys.platform == "win32" else {}
        codice = subprocess.run(comando, check=False, **bassa).returncode
    finally:
        biglietto.unlink(missing_ok=True)
        if posto is not None:
            posto.unlink(missing_ok=True)
    if attesa > 2:
        print(f"[turno: ha aspettato {attesa:.0f}s]", flush=True)
    sys.exit(codice)


if __name__ == "__main__":
    main()

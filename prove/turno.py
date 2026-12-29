"""Le prove pesanti una alla volta, anche se le lanciano in tanti: il computer deve restare usabile.

    python -m prove.turno python -m prove.prova_soluzione cervo12

Aspetta che finisca quella in corso e che ci sia memoria libera, poi lancia il comando.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

SEGNO = Path(tempfile.gettempdir()) / "incastro-prova-in-corso.txt"
MEMORIA = 5.0       # GB liberi per partire


def preso() -> bool:
    try:
        pid = int(SEGNO.read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return SEGNO.exists() and time.time() - SEGNO.stat().st_mtime < 5
    return psutil.pid_exists(pid)


def main():
    comando = sys.argv[1:]
    if comando and comando[0] == "python":
        comando[0] = sys.executable
    inizio = time.time()
    while True:
        if SEGNO.exists() and not preso():
            SEGNO.unlink(missing_ok=True)
        if psutil.virtual_memory().available / 1e9 >= MEMORIA:
            try:
                f = os.open(SEGNO, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(f, f"{os.getpid()} {' '.join(comando)[:200]}".encode())
                os.close(f)
                break
            except FileExistsError:
                pass
        if time.time() - inizio > 1500:
            sys.exit("turno: ho aspettato 25 minuti, riprova più tardi")
        time.sleep(1.0)
    attesa = time.time() - inizio
    try:
        bassa = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if sys.platform == "win32" else {}
        codice = subprocess.run(comando, check=False, **bassa).returncode
    finally:
        SEGNO.unlink(missing_ok=True)
    if attesa > 2:
        print(f"[turno: ha aspettato {attesa:.0f}s]", flush=True)
    sys.exit(codice)


if __name__ == "__main__":
    main()

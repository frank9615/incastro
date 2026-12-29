"""Le prove pesanti a turno, anche se le lanciano in tanti: il computer deve restare usabile.

    python -m prove.turno python -m prove.prova_soluzione cervo12

Aspetta il suo turno, in ordine d'arrivo, e che ci sia memoria libera; poi lancia il comando a bassa
priorità. Due prove insieme solo se la memoria abbonda. Con `--memoria 12` davanti al comando si parte
solo con 12 GB liberi: si aspetta in testa alla fila, ma non più di dieci minuti.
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
IN_TESTA = 600      # quanto si può stare in testa alla fila ad aspettare la memoria, bloccando gli altri


def _vivo(file: Path) -> bool:
    try:
        return psutil.pid_exists(int(file.read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        try:
            return time.time() - file.stat().st_mtime < 5
        except OSError:
            return False


def _prendi(comando: list[str], almeno: float) -> Path | None:
    libera = psutil.virtual_memory().available / 1e9
    for posto, serve in POSTI:
        if posto.exists() and not _vivo(posto):
            posto.unlink(missing_ok=True)
        if libera < max(serve, almeno):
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
    almeno = 0.0
    if comando[:1] == ["--memoria"]:
        almeno, comando = float(comando[1]), comando[2:]
    if comando and comando[0] == "python":
        comando[0] = sys.executable
    inizio = time.time()
    FILA.mkdir(exist_ok=True)
    biglietto = FILA / f"{time.time_ns()}-{os.getpid()}"
    biglietto.write_text(str(os.getpid()))
    posto, in_testa = None, None
    try:
        while posto is None:
            davanti = [b for b in sorted(FILA.iterdir()) if b.name < biglietto.name]
            for b in [b for b in davanti if not _vivo(b)]:
                b.unlink(missing_ok=True)
                davanti.remove(b)
            if not davanti:
                in_testa = in_testa or time.time()
                posto = _prendi(comando, almeno)
            if posto is None:
                if time.time() - inizio > PAZIENZA or (almeno and in_testa and time.time() - in_testa > IN_TESTA):
                    sys.exit(f"turno: ho aspettato {(time.time() - inizio) // 60:.0f} minuti, riprova più tardi")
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

"""Incastro: risolve i puzzle dalle foto dei pezzi e guida a montarli."""

import importlib.metadata
import os
import sys
from pathlib import Path

try:
    VERSIONE = importlib.metadata.version("incastro")
except importlib.metadata.PackageNotFoundError:
    VERSIONE = "0.0.0"

# Le librerie dei conti prenderebbero tutti i processori, e il computer si bloccherebbe: gliene bastano pochi.
# Va deciso qui, prima che qualcuno le apra: dopo non ascoltano più.
FILI = max(1, min(4, (os.cpu_count() or 4) // 4))
for _nome in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_nome, str(FILI))


def casa() -> Path:
    """Dove stanno i puzzle: nella cartella dati dell'utente, fuori dai documenti."""
    if os.environ.get("INCASTRO_CASA"):
        return Path(os.environ["INCASTRO_CASA"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Incastro"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Incastro"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "incastro"

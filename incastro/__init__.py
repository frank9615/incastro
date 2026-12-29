"""Incastro: risolve i puzzle dalle foto dei pezzi e guida a montarli."""

import os
import sys
from pathlib import Path


def casa() -> Path:
    """Dove stanno i puzzle: nella cartella dati dell'utente, fuori dai documenti."""
    if os.environ.get("INCASTRO_CASA"):
        return Path(os.environ["INCASTRO_CASA"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Incastro"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Incastro"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "incastro"

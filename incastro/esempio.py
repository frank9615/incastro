"""Il puzzle di esempio che arriva con l'app: per vedere come funziona senza avere mille pezzi sul tavolo."""

from __future__ import annotations

import json
from pathlib import Path

from .progetto import Archivio, Puzzle, apri_immagine

CARTELLA = Path(__file__).parent / "esempio"


def disponibile() -> bool:
    return (CARTELLA / "esempio.json").exists()


def crea(archivio: Archivio) -> Puzzle:
    """Un puzzle nuovo con la figura e tutte le foto già dentro, come se le avesse scattate chi usa l'app."""
    dati = json.loads((CARTELLA / "esempio.json").read_text(encoding="utf-8"))
    p = archivio.nuovo(dati["nome"])
    figura = CARTELLA / "figura.jpg"
    p.metti_figura(figura)
    larga, alta = apri_immagine(figura, 1e9)[0].size
    with p as d:
        k = d["figura"]["larghezza"] / larga
        # la figura è già il disegno e basta: angoli e numero dei pezzi si sanno, anche senza Claude
        d["figura"] |= {"da": "mano", "dichiarati": dati["pezzi"], "titolo": dati["nome"],
                        "angoli": [[0, 0], [larga * k, 0], [larga * k, alta * k], [0, alta * k]]}
    for f in sorted(CARTELLA.glob("foto_*.jpg")):
        p.aggiungi_foto(f, f.name)
    return p

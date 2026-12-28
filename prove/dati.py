"""I puzzle veri usati per le prove: pezzi scansionati uno a uno, con la soluzione nota.

Stanno fuori dal progetto (cartella `incastro-prove` accanto a questa): sono grandi e non sono nostri.
I set vengono da https://github.com/byWulf/jigsawlutioner-cli (licenza MIT).
"""

import copy
import json
import pickle
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

CARTELLA = Path(__file__).resolve().parents[2] / "incastro-prove"
CASELLA_MM = (19.44, 17.86)  # 70 x 50 cm divisi in 36 x 28


@dataclass
class PuzzleVero:
    nome: str
    contorni: list  # px, scala delle scansioni ridotte
    forme: list
    ritagli: list   # (png colore, png alfa, origine)
    righe: int
    colonne: int
    pezzo: np.ndarray
    giro: np.ndarray
    px_mm: float

    def ritaglio(self, p):
        c, a, o = self.ritagli[p]
        return cv2.imdecode(c, 1), cv2.imdecode(a, 0).astype(np.float32) / 255, o


def carica(nome: str) -> PuzzleVero:
    with open(CARTELLA / "cache" / f"forme_{nome}.pkl", "rb") as f:
        F = pickle.load(f)
    with open(CARTELLA / "cache" / f"ritagli_{nome}.pkl", "rb") as f:
        R = pickle.load(f)
    v = json.loads((CARTELLA / "verita" / f"{nome}.json").read_text())
    forme = []
    for _, _, f in F:
        g = copy.copy(f)
        g.contorno, g.angoli, g.lunghezze, g.profili, g.lato = (
            f.contorno / 2, f.angoli / 2, f.lunghezze / 2, f.profili / 2, f.lato / 2)
        forme.append(g)
    lung = np.array([f.lunghezze for f in forme])
    px_mm = float(np.median(lung) / np.mean(CASELLA_MM))
    return PuzzleVero(nome, [c / 2 for _, c, _ in F], forme,
                      [(a, b, np.array(o) / 2) for _, a, b, o in R],
                      v["righe"], v["colonne"], np.array(v["pezzo"]), np.array(v["giro"]), px_mm)

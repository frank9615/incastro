"""Le figure di riferimento dei puzzle di prova: (immagine, angoli della figura, quarti di giro dalla soluzione)."""
import json

import cv2
import numpy as np

from .dati import CARTELLA


def figura(nome: str):
    if nome == "deer":  # la foto ufficiale della scatola
        im = cv2.imdecode(np.fromfile(CARTELLA / "scatole" / "deer_scatola.webp", np.uint8), 1)
        return im, np.array([[302, 202.5], [984.5, 202], [984, 1152.5], [302, 1152.5]]), 3
    j = json.loads((CARTELLA / "scatole" / f"{nome}.json").read_text())
    im = cv2.imdecode(np.fromfile(CARTELLA / "scatole" / j["file"], np.uint8), 1)
    return im, np.array(j["angoli"], float), j["giri"]

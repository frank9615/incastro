"""Finge la foto di una scatola: la figura ricomposta dai pezzi scansionati, coi colori della stampa,
storta, un po' sfocata e coperta dai loghi. Serve per i puzzle di cui non abbiamo la scatola.

    python -m prove.fingi_scatola venice
"""
import json
import sys

import cv2
import numpy as np

from incastro import montaggio

from .dati import CARTELLA, carica


def main():
    nome = sys.argv[1]
    P = carica(nome)
    M, nodi = montaggio.pose(P.forme, P.pezzo, P.giro, P.righe, P.colonne)
    img, sc, orig = montaggio.disegna(P.ritaglio, M, nodi, P.pezzo, 34)
    # via i tagli fra i pezzi, che nella figura vera non ci sono e svelerebbero le forme
    tagli = np.zeros(img.shape[:2], np.uint8)
    for c, p in enumerate(P.pezzo):
        if p >= 0:
            q = (P.contorni[p] @ M[c][:, :2].T + M[c][:, 2]) * sc + orig
            cv2.polylines(tagli, [np.round(q).astype(np.int32)], True, 255, 5)
    img = cv2.inpaint(img, tagli, 3, cv2.INPAINT_TELEA)
    m = int(0.35 * 34)
    img = img[m:-m, m:-m].astype(np.float32)
    # la stampa della scatola è più satura e contrastata, e non ha i tagli fra i pezzi
    img = cv2.medianBlur(np.clip(img, 0, 255).astype(np.uint8), 5).astype(np.float32)
    lab = cv2.cvtColor(img / 255, cv2.COLOR_BGR2LAB)
    lab[..., 0] = 100 * np.clip(lab[..., 0] / 100, 0, 1) ** 1.18 * 1.04
    lab[..., 1] = lab[..., 1] * 1.22 + 2
    lab[..., 2] = lab[..., 2] * 1.18 - 3
    img = np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR), 0, 1) * 255
    h, w = img.shape[:2]
    img = np.ascontiguousarray(img.astype(np.uint8))
    # loghi: marchio in alto a sinistra, numero dei pezzi in basso a destra
    cv2.rectangle(img, (int(w * 0.03), int(h * 0.02)), (int(w * 0.17), int(h * 0.12)), (170, 60, 20), -1)
    cv2.putText(img, "PUZZLE", (int(w * 0.04), int(h * 0.08)), cv2.FONT_HERSHEY_DUPLEX, 0.9, (255, 255, 255), 2)
    cv2.circle(img, (int(w * 0.90), int(h * 0.92)), int(w * 0.055), (40, 40, 200), -1)
    cv2.putText(img, "1000", (int(w * 0.862), int(h * 0.93)), cv2.FONT_HERSHEY_DUPLEX, 0.9, (255, 255, 255), 2)
    # la foto della scatola: storta, un po' piccola, su un piano grigio
    W, H = int(w * 1.25), int(h * 1.22)
    q = np.array([[0.11, 0.12], [0.905, 0.085], [0.93, 0.90], [0.085, 0.93]]) * (W, H)
    A = cv2.getPerspectiveTransform(np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32) - 0.5, q.astype(np.float32))
    foto = cv2.warpPerspective(cv2.GaussianBlur(img, (0, 0), 0.8), A, (W, H), flags=cv2.INTER_AREA,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=(118, 122, 126))
    rng = np.random.default_rng(3)
    gx = np.linspace(0.9, 1.08, W)[None, :, None]
    foto = np.clip(foto * gx + rng.standard_normal(foto.shape) * 3, 0, 255).astype(np.uint8)
    s = min(1.0, 1500 / max(W, H))
    foto = cv2.resize(foto, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    cv2.imencode(".jpg", foto, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tofile(CARTELLA / "scatole" / f"{nome}_scatola.jpg")
    (CARTELLA / "scatole" / f"{nome}.json").write_text(json.dumps(
        {"file": f"{nome}_scatola.jpg", "angoli": (q * s).tolist(), "giri": 0}))
    print(nome, P.righe, "righe", P.colonne, "colonne", foto.shape, "px per casella", round(w * 0.8 / 1.25 / P.colonne * 1.25 * s, 1))


if __name__ == "__main__":
    main()

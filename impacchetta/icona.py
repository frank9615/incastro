"""L'icona di Incastro: l'ultimo pezzo, blu, che sta per entrare nel suo posto di cartone.

    python impacchetta/icona.py

Le curve sono archi tangenti fra loro, calcolati: niente punti messi a occhio. Fino a 32 punti il disegno
cambia proporzioni e cade sulla griglia dei pixel, perché rimpicciolire quello grande lo impasta.
Scrive `icona/incastro.ico`, `icona/incastro.icns`, `icona/incastro.png` e, per le pagine,
`incastro/web/icona.svg` e `incastro/web/icona.png` (l'iPhone non accetta SVG sulla schermata Home).
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

QUI = Path(__file__).resolve().parent
WEB = QUI.parent / "incastro" / "web"
BLU, CARTONE = "#2342C9", "#DDE3E4"
#         lato: margine, inizio del pezzo blu, gioco, raggio del dente, altezza del suo centro, raccordo, angoli
MISURE = {16: (0, 7, 1, 2.05, 2.55, 0.95, 3),
          20: (0, 9, 1, 2.55, 3.1, 1.1, 3.5),
          24: (0, 10, 1, 3.1, 3.7, 1.4, 4),
          32: (1, 14, 1.25, 3.7, 4.4, 1.7, 4.5)}
GRANDE = (16, 214, 19, 56, 66, 27, 60)      # su 512


class Tratto:
    """Un contorno fatto di segmenti e archi: diventa un percorso SVG oppure un poligono fitto."""

    def __init__(self, x: float, y: float):
        self.comandi, self.punti = [f"M{x:.2f} {y:.2f}"], [(x, y)]

    def linea(self, x: float, y: float) -> None:
        self.comandi.append(f"L{x:.2f} {y:.2f}")
        self.punti.append((x, y))

    def arco(self, r: float, lungo: int, orario: int, x: float, y: float) -> None:
        self.comandi.append(f"A{r:.2f} {r:.2f} 0 {lungo} {orario} {x:.2f} {y:.2f}")
        x0, y0 = self.punti[-1]
        dx, dy = (x - x0) / 2, (y - y0) / 2
        k = math.sqrt(max(r * r / (dx * dx + dy * dy) - 1, 0)) * (1 if lungo != orario else -1)
        cx, cy = (x0 + x) / 2 - k * dy, (y0 + y) / 2 + k * dx
        a, b = math.atan2(y0 - cy, x0 - cx), math.atan2(y - cy, x - cx)
        b += math.tau * ((orario and b < a) - (not orario and b > a))
        self.punti += [(cx + r * math.cos(t), cy + r * math.sin(t)) for t in np.linspace(a, b, 60)[1:]]

    def dente(self, m: tuple, d: tuple, fuori: bool, r: float, h: float, f: float, gioco: float = 0.0) -> None:
        """Il dente a metà di un lato che va nel verso `d`. `gioco` lo allarga: così si fa l'incavo che lo accoglie."""
        m, d = np.array(m, float), np.array(d, float)
        n = np.array([d[1], -d[0]]) * (1 if fuori else -1)
        a = math.sqrt((r + f) ** 2 - (h - f) ** 2)       # dove il raccordo tocca il lato
        testa, c1, c2 = m + h * n, m - a * d + f * n, m + a * d + f * n
        base, o = m + gioco * n, int(fuori)
        self.linea(*(base - a * d))
        self.arco(f - gioco, 0, 1 - o, *(c1 + (f - gioco) * (testa - c1) / (r + f)))
        self.arco(r + gioco, 1, o, *(c2 + (f - gioco) * (testa - c2) / (r + f)))
        self.arco(f - gioco, 0, 1 - o, *(base + a * d))

    def svg(self, colore: str) -> str:
        return f'  <path fill="{colore}" d="{"".join(self.comandi)}Z"/>'


def forme(lato: float, misure: tuple) -> list[tuple[Tratto, str]]:
    """Il cartone con gli incavi e, nell'angolo in basso a destra, il pezzo blu coi suoi due denti."""
    margine, x, g, r, h, f, c = misure
    a, b, k, s = margine, lato - margine, (x + lato - margine) / 2, 0.5 * f
    blu = Tratto(x + s, x)
    blu.dente((k, x), (1, 0), True, r, h, f)
    blu.linea(b, x)
    blu.linea(b, b - c)
    blu.arco(c, 0, 1, b - c, b)
    blu.linea(x, b)
    blu.dente((x, k), (0, -1), True, r, h, f)
    blu.linea(x, x + s)
    blu.arco(s, 0, 1, x + s, x)
    cartone = Tratto(a + c, a)
    cartone.linea(b - c, a)
    cartone.arco(c, 0, 1, b, a + c)
    cartone.linea(b, x - g)
    cartone.dente((k, x), (-1, 0), False, r, h, f, g)
    cartone.linea(x + s, x - g)
    cartone.arco(s + g, 0, 0, x - g, x + s)
    cartone.dente((x, k), (0, 1), False, r, h, f, g)
    cartone.linea(x - g, b)
    cartone.linea(a + c, b)
    cartone.arco(c, 0, 1, a, b - c)
    cartone.linea(a, a + c)
    cartone.arco(c, 0, 1, a + c, a)
    return [(cartone, CARTONE), (blu, BLU)]


def disegna(n: int, misure: tuple | None = None, lato: float = 512, fondo: str | None = None) -> Image.Image:
    """L'icona in n x n punti, con lo sfondo trasparente (o pieno, per l'iPhone)."""
    if misure is None:
        misure, lato = (MISURE[n], n) if n in MISURE else (GRANDE, 512)
    piu = 16 if n <= 64 else 8 if n <= 256 else 4
    tela = np.zeros((n * piu, n * piu, 4), np.float32)          # colore già moltiplicato per l'opacità
    if fondo:
        tela[:] = (*_rgb(fondo), 1)
    for t, colore in forme(lato, misure):
        m = np.zeros(tela.shape[:2], np.uint8)
        cv2.fillPoly(m, [np.round(np.array(t.punti) * n * piu / lato * 256).astype(np.int32)], 255, cv2.LINE_AA, 8)
        a = m[..., None].astype(np.float32) / 255
        tela = tela * (1 - a) + np.array([*_rgb(colore), 1], np.float32) * a
    tela = cv2.resize(tela, (n, n), interpolation=cv2.INTER_AREA)
    tela[..., :3] /= np.maximum(tela[..., 3:], 1e-6)
    return Image.fromarray(np.round(np.clip(tela, 0, 1) * 255).astype(np.uint8), "RGBA")


def _rgb(colore: str) -> tuple:
    return tuple(int(colore[i:i + 2], 16) / 255 for i in (1, 3, 5))


def main() -> None:
    (QUI / "icona").mkdir(exist_ok=True)
    righe = "\n".join(t.svg(c) for t, c in forme(512, GRANDE))
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">\n  <title>Incastro</title>\n{righe}\n</svg>\n'
    (WEB / "icona.svg").write_text(svg, encoding="utf-8", newline="\n")
    x, *resto = GRANDE[1:]
    # iOS riempie da solo gli angoli e li arrotonda: qui il disegno arriva fino al bordo
    disegna(180, (0, x - 8, *resto[:-1], 1), fondo="#FFFFFF").convert("RGB").save(WEB / "icona.png")
    disegna(512).save(QUI / "icona" / "incastro.png")
    lati = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
    grande, *altre = [disegna(n) for n in reversed(lati)]
    grande.save(QUI / "icona" / "incastro.ico", sizes=[(n, n) for n in lati], append_images=altre)
    # su Mac le icone stanno in un quadrato di 824 su 1024, con gli angoli più tondi
    q = 412 / 480
    mac = (50, 256 + (x - 256) * q, *(v * q for v in resto[:-1]), 92)
    disegna(1024, mac).save(QUI / "icona" / "incastro.icns", append_images=[disegna(n, mac) for n in (32, 64, 128, 256, 512)])


if __name__ == "__main__":
    main()

"""La guida da stampare, per montare il puzzle lontano dallo schermo.

La figura divisa nelle caselle, la mappa coi numeri dei pezzi, il tavolo a riquadri, l'indice e l'ordine.
Testo e linee sono veri, non disegnati in un'immagine: un numero si può cercare nel PDF e si stampa nitido.
Qui le misure sono in millimetri e l'origine è in alto a sinistra, come si legge.
"""

from __future__ import annotations

import io
import json
import secrets
import time
from dataclasses import dataclass
from functools import cache
from itertools import pairwise
from pathlib import Path
from unicodedata import normalize

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .motore import NonPronto
from .progetto import Puzzle
from .soluzione import DUBBIO, ordine
from .tavolo import leggi_zona

QUI = Path(__file__).resolve().parent
LARGA, ALTA, MARGINE = 210.0, 297.0, 13.0
UTILE = LARGA - 2 * MARGINE
MM = 72 / 25.4
PUNTO = 25.4 / 72                   # un punto tipografico in millimetri
CIFRA = 0.70                        # altezza delle cifre di Rubik rispetto al corpo
SU = 0.24                           # di quanto il numero sta sopra il centro, per far posto alla lettera (sul corpo)

INCHIOSTRO, GRAFITE, FILO = "#18242b", "#53626a", "#c9d2d4"
CARTONE, CARTA, PENNA, SPENTO = "#dde3e4", "#f3f5f5", "#2342c9", "#a7b2b6"
NORMALE, MEDIO, FORTE = "normale", "medio", "forte"

CASELLA_MINIMA = 12.0               # sotto, un numero di quattro cifre non si legge da mezzo metro
PEZZO_MINIMO = 7.4                  # lato di un pezzo nella foto del tavolo
PUNTI_MM = 8.5                      # immagini a 216 punti per pollice
MAPPA_LARGA, MAPPA_ALTA = LARGA - 34, ALTA - 54     # lo spazio per le caselle, tolti testata e coordinate
TAVOLO_ALTO, INDICE_ALTO = ALTA - 48, ALTA - 53
PER_FILA = 14                       # caselle per riga nell'ordine consigliato

MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
        "novembre", "dicembre")


class Foglio:
    """Le pagine A4, con quello che serve a riempirle."""

    def __init__(self, uscita: Path, nome: str):
        from reportlab import rl_config
        from reportlab.lib.colors import HexColor
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen.canvas import Canvas
        rl_config.useA85 = 0        # le foto dentro così come sono: un quarto di peso in meno
        for peso in (NORMALE, MEDIO, FORTE):
            if peso not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(peso, str(QUI / "caratteri" / f"rubik-{peso}.ttf")))
        self.misura, self.tinta = pdfmetrics.stringWidth, cache(HexColor)
        # quello che il carattere non sa scrivere (faccine, altri alfabeti) diventa una lettera simile o sparisce
        lettere = pdfmetrics.getFont(FORTE).face.charToGlyph
        nome = "".join(next((x for x in (c, normalize("NFKD", c)[0]) if ord(x) in lettere), "") for c in nome)
        self.nome, self.pagina, self.pagine = " ".join(nome.split()) or "Il tuo puzzle", 1, 0
        self.c = Canvas(str(uscita), pagesize=(LARGA * MM, ALTA * MM), pageCompression=1, lang="it-IT")
        self.c.setTitle(f"{self.nome}: la guida per montarlo")
        self.c.setSubject("Mappa coi numeri, tavolo a riquadri, indice e ordine dei pezzi")
        self.c.setAuthor("Incastro")
        self.c.setCreator("Incastro")
        self.c.setViewerPreference("PrintScaling", "None")

    # --- segni -------------------------------------------------------------------------------
    def testo(self, x: float, y: float, cosa: str, corpo: float, peso: str = NORMALE, colore: str = INCHIOSTRO,
              dove: str = "sinistra") -> None:
        """Una riga di testo; `y` è la linea su cui poggiano le lettere."""
        self.c.setFont(peso, corpo)
        self.c.setFillColor(self.tinta(colore))
        scrivi = {"sinistra": self.c.drawString, "centro": self.c.drawCentredString, "destra": self.c.drawRightString}
        scrivi[dove](x * MM, (ALTA - y) * MM, cosa)

    def largo(self, cosa: str, corpo: float, peso: str = NORMALE) -> float:
        return self.misura(cosa, peso, corpo) / MM

    def brano(self, x: float, y: float, w: float, cosa: str, corpo: float, peso: str = NORMALE, colore: str = INCHIOSTRO,
              passo: float = 1.38) -> float:
        """Un paragrafo che va a capo da solo. Restituisce la `y` della riga dopo l'ultima."""
        from reportlab.lib.utils import simpleSplit
        for riga in simpleSplit(cosa, peso, corpo, w * MM):
            self.testo(x, y, riga, corpo, peso, colore)
            y += corpo * PUNTO * passo
        return y

    def penna(self, bordo: str | None, spesso: float, riempi: str | None = None, tratti: tuple = ()) -> dict:
        if bordo:
            self.c.setStrokeColor(self.tinta(bordo))
            self.c.setLineWidth(spesso * MM)
            self.c.setDash([t * MM for t in tratti])
        if riempi:
            self.c.setFillColor(self.tinta(riempi))
        return {"stroke": int(bordo is not None), "fill": int(riempi is not None)}

    def forma(self, punti: np.ndarray, riempi: str | None = None, bordo: str | None = None, spesso: float = 0.15,
              chiusa: bool = True, tratti: tuple = ()) -> None:
        modo = self.penna(bordo, spesso, riempi, tratti)
        p = self.c.beginPath()
        q = np.asarray(punti, float) * (MM, -MM) + (0, ALTA * MM)
        p.moveTo(*q[0])
        for v in q[1:]:
            p.lineTo(*v)
        if chiusa:
            p.close()
        self.c.drawPath(p, **modo)

    def linea(self, x0: float, y0: float, x1: float, y1: float, colore: str = FILO, spesso: float = 0.2) -> None:
        self.forma([(x0, y0), (x1, y1)], None, colore, spesso, chiusa=False)

    def riquadro(self, x: float, y: float, w: float, h: float, riempi: str | None = None, bordo: str | None = None,
                 spesso: float = 0.2, tondo: float = 0.0) -> None:
        modo = self.penna(bordo, spesso, riempi)
        self.c.roundRect(x * MM, (ALTA - y - h) * MM, w * MM, h * MM, tondo * MM, **modo)

    def freccia(self, x0: float, y0: float, x1: float, y1: float, colore: str = PENNA, spesso: float = 0.45) -> None:
        a, b = np.array([x0, y0], float), np.array([x1, y1], float)
        d = (b - a) / np.hypot(*(b - a))
        n, punta = np.array([-d[1], d[0]]), 1.1 + 2.2 * spesso
        self.forma([a, b - d * punta * 0.7], None, colore, spesso, chiusa=False)
        self.forma([b, b - d * punta + n * punta * 0.5, b - d * punta - n * punta * 0.5], colore)

    def immagine(self, img: np.ndarray, x: float, y: float, w: float, h: float, qualita: int = 88) -> None:
        from reportlab.lib.utils import ImageReader
        jpeg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, qualita])[1].tobytes()
        self.c.drawImage(ImageReader(io.BytesIO(jpeg)), x * MM, (ALTA - y - h) * MM, w * MM, h * MM)

    # --- pagine ------------------------------------------------------------------------------
    def nuova(self, titolo: str, sotto: str, indice: str | None = None) -> None:
        """Volta pagina e scrive la testata. `indice` è la voce fra i segnalibri del PDF."""
        self.c.showPage()
        self.pagina += 1
        self.testo(MARGINE, 18.5, titolo, 17, FORTE)
        self.testo(MARGINE, 24.8, sotto, 10, NORMALE, GRAFITE)
        self.testo(LARGA - MARGINE, ALTA - 7.5, f"{self.pagina} di {self.pagine}", 8, NORMALE, GRAFITE, "destra")
        self.testo(MARGINE, ALTA - 7.5, self.nome, 8, NORMALE, GRAFITE)
        if indice:
            self.segnalibro(indice)

    def segnalibro(self, nome: str) -> None:
        self.c.bookmarkPage(f"p{self.pagina}")
        self.c.addOutlineEntry(nome, f"p{self.pagina}", 0)

    def dove_siamo(self, colonne: int, nomi: list[str], qui: int, proporzione: float) -> None:
        """In alto a destra, piccolo: quale parte del tutto si vede in questa pagina, e come si chiamano le altre."""
        if len(nomi) == 1:
            return
        righe = len(nomi) // colonne
        h = min(16.0, 34.0 / proporzione)
        w = h * proporzione
        x, y, dx, dy = LARGA - MARGINE - w, 10.0, w / colonne, h / righe
        for k, nome in enumerate(nomi):
            j, i = divmod(k, colonne)
            self.riquadro(x + i * dx, y + j * dy, dx, dy, PENNA if k == qui else CARTA, "#ffffff", 0.35)
            if min(dx, dy) > 3:
                self.testo(x + (i + 0.5) * dx, y + (j + 0.5) * dy + 1.0, nome, 8, MEDIO, "#ffffff" if k == qui else GRAFITE,
                           "centro")


@dataclass
class Parte:
    """Un riquadro del tavolo, in punti dell'immagine unica, coi pezzi che ci stanno (per numero)."""
    lettera: str
    dove: int                               # il suo posto fra tutti i riquadri, contati per righe
    zona: tuple[float, float, float, float]
    pezzi: list[int]


def lettera(k: int) -> str:
    return chr(65 + k) if k < 26 else chr(64 + k // 26) + chr(65 + k % 26)


def guida(puzzle: Puzzle, uscita: Path) -> None:
    """Scrive in `uscita` la guida del puzzle risolto, in PDF."""
    d = puzzle.copia()
    if (d["soluzione"] or {}).get("stato") != "pronta" or not puzzle.file("montato.json").exists():
        raise NonPronto("La guida si può stampare solo quando il puzzle è risolto.")
    Guida(puzzle, d).scrivi(Path(uscita))


class Guida:
    def __init__(self, puzzle: Puzzle, d: dict):
        self.puzzle, self.d = puzzle, d
        self.m, self.t = (json.loads(puzzle.file(f"{n}.json").read_text(encoding="utf-8")) for n in ("montato", "tavolo"))
        self.righe, self.colonne = self.m["righe"], self.m["colonne"]
        self.caselle = self.m["caselle"]
        self.posto = {k["n"]: c for c, k in enumerate(self.caselle) if k.get("n")}
        self.messi = set(d["montaggio"]["messi"])
        C = np.array([k["c"] for k in self.caselle], float).reshape(self.righe, self.colonne, 2)
        C = np.pad(C, ((1, 1), (1, 1), (0, 0)), mode="reflect", reflect_type="odd")
        self.nodi = (C[:-1, :-1] + C[1:, :-1] + C[:-1, 1:] + C[1:, 1:]) / 4      # gli incroci fra le caselle
        self.passo = (self.nodi[-1, -1] - self.nodi[0, 0]) / (self.colonne, self.righe)
        self.parti, self.griglia = dividi_tavolo(self.t)
        self.parte = {n: p.lettera for p in self.parti for n in p.pezzi}
        self.mappe = dividi_mappa(self.colonne, self.righe, self.passo)
        self.nome = d["nome"] or (d["figura"] or {}).get("titolo") or ""

    def scrivi(self, uscita: Path) -> None:
        provvisorio = uscita.with_name(f"{uscita.name}.{secrets.token_hex(3)}.tmp")
        self.f = f = Foglio(provvisorio, self.nome)
        quante_mappe, quanti_tavoli = len(self.mappe[0]) * len(self.mappe[1]), len(self.parti)
        fogli_indice, (fogli_ordine, alta) = self.pagine_indice(), self.pagine_ordine(self.tappe())
        self.pagina_mappa = 2
        self.pagina_tavolo = self.pagina_mappa + quante_mappe
        self.pagina_indice = self.pagina_tavolo + quanti_tavoli
        self.pagina_ordine = self.pagina_indice + len(fogli_indice)
        f.pagine = self.pagina_ordine + len(fogli_ordine) - 1
        try:
            self.copertina()
            self.mappa()
            self.tavolo()
            self.indice(fogli_indice)
            self.ordine(fogli_ordine, alta)
            f.c.save()
            provvisorio.replace(uscita)
        finally:
            provvisorio.unlink(missing_ok=True)

    # --- copertina ---------------------------------------------------------------------------
    def copertina(self) -> None:
        f = self.f
        f.segnalibro("Come si legge")
        logo = cv2.imdecode(np.fromfile(QUI / "web" / "icona.png", np.uint8), cv2.IMREAD_COLOR)
        f.immagine(logo, MARGINE, 12, 8, 8, 95)
        f.testo(MARGINE + 11, 17.4, "Incastro", 11, MEDIO)
        o = time.localtime()
        f.testo(LARGA - MARGINE, 17.4, f"{o.tm_mday} {MESI[o.tm_mon - 1]} {o.tm_year}", 9, NORMALE, GRAFITE, "destra")
        corpo = next((c for c in (30, 26, 22) if f.largo(f.nome, c, FORTE) <= UTILE), 19)
        y = f.brano(MARGINE, 35, UTILE, f.nome, corpo, FORTE, passo=1.12) - corpo * PUNTO * 1.12 + 7.5
        f.testo(MARGINE, y, f"{conta(len(self.posto))} pezzi, {self.righe} righe per {self.colonne} colonne", 12, NORMALE, GRAFITE)
        y += 7.5
        larga, alta = (self.nodi[-1, -1] - self.nodi[0, 0])
        if larga < 0.95 * alta:
            w = min(126.0, (ALTA - y - 44) * larga / alta)
            self.figura_divisa(MARGINE + 5, y + 5, w)
            self.sommario(MARGINE + 5, y + 5 + w * alta / larga + 9, w)
            self.come_si_legge(MARGINE + 5 + w + 9, y + 5, UTILE - w - 14, in_colonna=True)
        else:
            w = min(UTILE - 5, (ALTA - y - 112) * larga / alta)
            self.figura_divisa(MARGINE + 5, y + 5, w)
            sotto = y + 5 + w * alta / larga + 9
            self.come_si_legge(MARGINE, sotto, UTILE, in_colonna=False)
            self.sommario(MARGINE, ALTA - 34, UTILE)

    def figura_divisa(self, x: float, y: float, w: float) -> None:
        """La figura con le caselle, le coordinate e, in blu, i pezzi di mappa che stanno su ogni pagina."""
        f = self.f
        a, b = self.nodi[0, 0], self.nodi[-1, -1]
        s = w / (b - a)[0]
        h = (b - a)[1] * s
        img, _ = leggi_zona(self.puzzle.file("figura"), (self.m["larghezza"], self.m["altezza"]), *a, *(b - a),
                            int(max(w, h) * 9.5))
        f.immagine(img, x, y, w, h, 90)
        q = (self.nodi - a) * s + (x, y)
        f.c.saveState()
        f.c.setStrokeAlpha(0.75)
        for i in range(1, self.righe):
            f.linea(x, q[i, 0, 1], x + w, q[i, 0, 1], "#ffffff", 0.12)
        for j in range(1, self.colonne):
            f.linea(q[0, j, 0], y, q[0, j, 0], y + h, "#ffffff", 0.12)
        f.c.restoreState()
        corpo = min(7.0, 0.62 * min(self.passo) * s / PUNTO)
        for j in range(self.colonne):
            f.testo(q[0, j:j + 2, 0].mean(), y - 1.5, str(j + 1), corpo, NORMALE, GRAFITE, "centro")
        for i in range(self.righe):
            f.testo(x - 1.5, q[i:i + 2, 0, 1].mean() + corpo * PUNTO * CIFRA / 2, str(i + 1), corpo, NORMALE, GRAFITE, "destra")
        cc, rr = self.mappe
        for k, (r0, r1, c0, c1) in enumerate((*r, *c) for r in rr for c in cc):
            u, v = q[r0, c0], q[r1, c1]
            f.riquadro(*u, *(v - u), None, "#ffffff", 1.1)
            f.riquadro(*u, *(v - u), None, PENNA, 0.55)
        for k, (r0, _, c0, _) in enumerate((*r, *c) for r in rr for c in cc):
            u, scritta = q[r0, c0], f"pagina {self.pagina_mappa + k}"
            f.riquadro(*u, f.largo(scritta, 9, MEDIO) + 4, 6, PENNA)
            f.testo(u[0] + 2, u[1] + 4.2, scritta, 9, MEDIO, "#ffffff")

    def sommario(self, x: float, y: float, w: float) -> None:
        f = self.f
        voci = [("La mappa coi numeri", self.pagina_mappa), ("Il tavolo a riquadri", self.pagina_tavolo),
                ("Dove va ogni numero", self.pagina_indice), ("L'ordine consigliato", self.pagina_ordine)]
        for k, (nome, pagina) in enumerate(voci):
            yy = y + 6.6 * k
            f.testo(x, yy, nome, 10.5, MEDIO)
            f.testo(x + w, yy, f"pagina {pagina}", 10.5, NORMALE, GRAFITE, "destra")
            if k:
                f.linea(x, yy - 4.6, x + w, yy - 4.6, FILO, 0.15)

    def come_si_legge(self, x: float, y: float, w: float, in_colonna: bool) -> None:
        """Tre passi con un pezzo vero di questo puzzle, e che cosa vuol dire il punto interrogativo."""
        f = self.f
        n = self.esempio()
        dubbi = [k["n"] for k in self.caselle if k.get("s") == DUBBIO]
        passi = {
            "Leggi il numero": "In ogni casella della mappa c'è il numero del suo pezzo. La lettera sotto è il riquadro del "
                               f"tavolo dove cercarlo: qui il {n}, riquadro {self.parte[n]}.",
            "Trovalo sul tavolo": "Nel riquadro con quella lettera ogni pezzo ha il suo numero scritto sopra. Vanno in fila, "
                                  "da sinistra a destra.",
            "Giralo e mettilo": "Giralo finché è come la sagoma grigia della mappa. Se non entra, segnalo nell'app: "
                                "ricalcola e ti dice che cosa provare.",
        }
        if dubbi:
            passi["Che cos'è il «?»"] = (f"{conta(len(dubbi))} pezzi sono dubbi. Lasciali" if len(dubbi) > 1 else
                                         "Un pezzo è dubbio. Lascialo") + " per dopo: coi vicini a posto si capisce subito."
        largo = w if in_colonna else (w - 6 * (len(passi) - 1)) / len(passi)
        for k, (titolo, testo) in enumerate(passi.items()):
            self.disegnino(k, n if k < 3 else dubbi[len(dubbi) // 2], x, y)
            fine = f.brano(x, y + 24, largo, titolo, 11, FORTE)
            fine = f.brano(x, fine + 0.8, largo, testo, 9, NORMALE, GRAFITE, 1.42)
            if in_colonna:
                y = fine + 5
            else:
                x += largo + 6

    def esempio(self) -> int:
        """Un pezzo sicuro, all'interno, con un numero lungo quanto gli altri: fa da esempio."""
        t = {p["n"]: p for p in self.t["pezzi"]}
        dentro = [k["n"] for c, k in enumerate(self.caselle) if k.get("s") == 3 and k.get("g") is not None
                  and 0 < c // self.colonne < self.righe - 1 and 0 < c % self.colonne < self.colonne - 1
                  and "avviso" not in t[k["n"]] and abs(k["g"]) > 35]
        return dentro[len(dentro) // 3] if dentro else next(iter(self.posto))

    def disegnino(self, k: int, n: int, x: float, y: float) -> None:
        """I quattro disegni della spiegazione: la casella, la foto, il giro, il dubbio."""
        f, lato, v, p = self.f, 13.0, self.caselle[self.posto[n]], self.t["pezzi"][n - 1]
        forma = punti(v["p"]) - v["c"]
        forma *= lato / self.passo.mean()
        st = lato / self.t["casella"]
        sul_tavolo = (punti(p["p"]) - p["c"]) * st
        if k == 1:
            zona = (*(punti(p["p"]).min(0) - 4), *(np.ptp(punti(p["p"]), axis=0) + 8))
            w, h = zona[2] * st, zona[3] * st
            f.immagine(self.foto_tavolo(zona, w, [n], 12, vicini=False), x, y + 9 - h / 2, w, h, 92)
            c = (np.array(p["c"]) - zona[:2]) * st
            f.testo(x + c[0], y + 9 - h / 2 + c[1] + 12 * PUNTO * CIFRA / 2, str(n), 12, MEDIO, PENNA, "centro")
        elif k == 2:
            a = np.array([x - sul_tavolo[:, 0].min(), y + 9.0])
            destra = a[0] + sul_tavolo[:, 0].max()
            f.forma(sul_tavolo + a, None, GRAFITE, 0.2, tratti=(0.8, 0.6))
            f.freccia(destra + 2, a[1], destra + 9, a[1])
            f.forma(forma + (destra + 11 - forma[:, 0].min(), a[1]), CARTONE)
        else:
            mezzo = np.array([x - forma[:, 0].min(), y + 9.0])
            f.forma(forma + mezzo, CARTONE)
            self.numero(mezzo, v, 12)

    # --- mappa -------------------------------------------------------------------------------
    def numero(self, centro: np.ndarray, v: dict, corpo: float, messo: bool = False) -> None:
        """Quello che sta scritto in una casella: il numero a penna e, piccolo, il riquadro del tavolo."""
        f, piccolo = self.f, 0.6 * corpo
        if not v.get("n"):
            f.testo(centro[0], centro[1] + 0.8, "manca", piccolo, NORMALE, GRAFITE, "centro")
            return
        dubbio = v["s"] == DUBBIO and not messo
        y = centro[1] + corpo * PUNTO * (CIFRA / 2 - SU)
        f.testo(centro[0], y, str(v["n"]), corpo, NORMALE if dubbio or messo else MEDIO, SPENTO if messo else PENNA, "centro")
        sotto = "messo" if messo else self.parte[v["n"]] + (" ?" if dubbio else "")
        f.testo(centro[0], y + corpo * PUNTO * 0.72, sotto, piccolo, FORTE if dubbio else NORMALE,
                SPENTO if messo else INCHIOSTRO if dubbio else GRAFITE, "centro")

    def mappa(self) -> None:
        f, (cc, rr) = self.f, self.mappe
        cifre = len(str(max(self.posto, default=1)))
        for k, (r0, r1, c0, c1) in enumerate((*r, *c) for r in rr for c in cc):
            f.nuova("La mappa", f"Righe da {r0 + 1} a {r1}, colonne da {c0 + 1} a {c1}", "La mappa coi numeri" if k == 0 else None)
            f.dove_siamo(len(cc), [str(self.pagina_mappa + i) for i in range(len(cc) * len(rr))], k,
                         self.colonne * self.passo[0] / (self.righe * self.passo[1]))
            a, b = self.nodi[r0, c0], self.nodi[r1, c1]
            s = min(MAPPA_LARGA / (b - a)[0], MAPPA_ALTA / (b - a)[1], 20 / self.passo.min())
            corpo = min(15.0, 0.90 * self.passo[0] * s / (cifre * 0.641 * PUNTO))
            qui = [r * self.colonne + j for r in range(r0, r1) for j in range(c0, c1)]
            forme = [punti(self.caselle[c]["p"]) * s for c in qui]
            sposta = np.array([(LARGA - (b - a)[0] * s) / 2 - a[0] * s, 35.5 - np.concatenate(forme)[:, 1].min()])
            forme = [q + sposta for q in forme]
            for c, forma in zip(qui, forme, strict=True):
                if self.caselle[c].get("n"):
                    f.forma(forma, CARTA if c in self.messi else CARTONE, "#ffffff", 0.35)
                else:
                    f.forma(forma, None, FILO, 0.2, tratti=(0.8, 0.8))
            for c, centro in zip(qui, in_riga(self.nodi[r0:r1 + 1, c0:c1 + 1]) * s + sposta, strict=True):
                self.numero(centro, self.caselle[c], corpo, c in self.messi)
            tutte = np.concatenate(forme)
            self.coordinate(self.nodi[r0:r1 + 1, c0:c1 + 1] * s + sposta, r0, c0, tutte.min(0) - 1.6, tutte.max(0) + 1.6,
                            corpo * PUNTO * SU)

    def coordinate(self, q: np.ndarray, r0: int, c0: int, prima: np.ndarray, dopo: np.ndarray, su: float) -> None:
        """I numeri delle righe ai due lati e quelli delle colonne in alto, fuori dai denti dei pezzi. `su`: di quanto
        i numeri dei pezzi stanno sopra il centro della casella."""
        for j in range(q.shape[1] - 1):
            self.f.testo(q[0, j:j + 2, 0].mean(), prima[1], str(c0 + j + 1), 9, MEDIO, INCHIOSTRO, "centro")
        for i in range(q.shape[0] - 1):
            y = q[i:i + 2, 0, 1].mean() + 9 * PUNTO * CIFRA / 2 - su
            self.f.testo(prima[0], y, str(r0 + i + 1), 9, MEDIO, INCHIOSTRO, "destra")
            self.f.testo(dopo[0], y, str(r0 + i + 1), 9, MEDIO, INCHIOSTRO)

    # --- tavolo ------------------------------------------------------------------------------
    def foto_tavolo(self, zona: tuple, larga_mm: float, numeri: list[int], corpo: float, vicini: bool = True) -> np.ndarray:
        """Una zona del tavolo su fondo bianco: i pezzi di `numeri` a colori, col posto per il numero, i vicini spenti.
        Il legno e la tovaglia non si stampano: sarebbero inchiostro sprecato e numeri illeggibili."""
        x, y, w, h = zona
        x0, y0 = (int(v // 64) * 64 for v in (max(x, 0), max(y, 0)))        # su un multiplo le tessere combaciano
        x1, y1 = min(x + w, self.t["larghezza"]), min(y + h, self.t["altezza"])
        sc = larga_mm * PUNTI_MM / w
        img, s = leggi_zona(self.puzzle.file("tavolo"), (self.t["larghezza"], self.t["altezza"]), x0, y0, x1 - x0, y1 - y0,
                            max(8, int(max(x1 - x0, y1 - y0) * sc)))
        W, H = round(w * sc), round(h * sc)
        A = np.array([[sc / s, 0, (x0 - x) * sc], [0, sc / s, (y0 - y) * sc]])
        img = cv2.warpAffine(img, A, (W, H), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255)).astype(np.float32)
        pieno, spento = np.zeros((H, W), np.uint8), np.zeros((H, W), np.uint8)
        scelti = set(numeri)
        for p in self.t["pezzi"]:
            q = (punti(p["p"]) - (x, y)) * sc
            meta = (np.array(p["c"]) - (x, y)) * sc
            if p["n"] in scelti or (vicini and (meta > 0).all() and (meta < (W, H)).all()):
                cv2.fillPoly(pieno if p["n"] in scelti else spento, [np.round(q * 16).astype(np.int32)], 255, cv2.LINE_AA, 4)
        velo = Image.new("L", (W, H), 0)
        penna = ImageDraw.Draw(velo)
        px = corpo * PUNTO * PUNTI_MM
        carattere = ImageFont.truetype(str(QUI / "caratteri" / "rubik-medio.ttf"), px)
        for n in numeri:
            c = (np.array(self.t["pezzi"][n - 1]["c"], float) - (x, y)) * sc
            penna.text((c[0], c[1] + px * CIFRA / 2), str(n), fill=255, font=carattere, anchor="ms",
                       stroke_width=max(1, round(px * 0.14)))
        alone = cv2.GaussianBlur(np.asarray(velo, np.float32) / 255, (0, 0), px * 0.03)[..., None] * 0.94
        alfa = np.maximum(pieno / 255.0, 0.30 * (spento / 255.0))[..., None].astype(np.float32)
        img = img * alfa + 255 * (1 - alfa)
        img = img * (1 - alone) + 255 * alone
        return np.clip(img, 0, 255).astype(np.uint8)

    def tavolo(self) -> None:
        f = self.f
        s = min(min(UTILE / (p.zona[2] - p.zona[0]), TAVOLO_ALTO / (p.zona[3] - p.zona[1])) for p in self.parti)
        s = min(s, 18 / self.t["casella"])
        cifre = len(str(len(self.t["pezzi"])))
        corpo = min(11.0, 0.98 * self.t["casella"] * s / (cifre * 0.641 * PUNTO))
        nomi = [""] * (self.griglia[0] * self.griglia[1])
        for p in self.parti:
            nomi[p.dove] = p.lettera
        for k, p in enumerate(self.parti):
            f.nuova(f"Il tavolo, riquadro {p.lettera}" if len(self.parti) > 1 else "Il tavolo", f"{conta(len(p.pezzi))} pezzi."
                    + (" Quelli sbiaditi sono nei riquadri vicini." if len(self.parti) > 1 else ""),
                    "Il tavolo a riquadri" if k == 0 else None)
            f.dove_siamo(self.griglia[0], nomi, p.dove, self.t["larghezza"] / self.t["altezza"])
            x0, y0, x1, y1 = p.zona
            w, h = (x1 - x0) * s, (y1 - y0) * s
            X, Y = (LARGA - w) / 2, 34.0
            f.immagine(self.foto_tavolo((x0, y0, x1 - x0, y1 - y0), w, p.pezzi, corpo), X, Y, w, h)
            for n in p.pezzi:
                c = (np.array(self.t["pezzi"][n - 1]["c"], float) - (x0, y0)) * s + (X, Y)
                f.testo(c[0], c[1] + corpo * PUNTO * CIFRA / 2, str(n), corpo, MEDIO, PENNA, "centro")

    # --- indice ------------------------------------------------------------------------------
    def pagine_indice(self) -> list[list[int]]:
        """I numeri divisi per pagina, in modo che l'ultima non resti con due righe."""
        n = len(self.t["pezzi"])
        fogli = -(-n // (6 * int(INDICE_ALTO / 4.2)))
        per_pagina = 6 * max(12, -(-n // (6 * fogli)))
        return [list(range(i + 1, min(i + per_pagina, n) + 1)) for i in range(0, n, per_pagina)]

    def indice(self, fogli: list[list[int]]) -> None:
        f, dx = self.f, (UTILE + 5) / 6
        in_colonna = -(-len(fogli[0]) // 6)
        passo = min(5.0, INDICE_ALTO / in_colonna)
        for k, numeri in enumerate(fogli):
            f.nuova("Dove va ogni numero", f"Pezzi da {numeri[0]} a {numeri[-1]}: la lettera è il riquadro del tavolo, poi riga e "
                    "colonna del puzzle.", "Dove va ogni numero" if k == 0 else None)
            for i, n in enumerate(numeri):
                j, r = divmod(i, in_colonna)
                x, y = MARGINE + j * dx, 39.5 + r * passo
                if r == 0:
                    for xx, cosa in ((8.2, "pezzo"), (19, "riga"), (26.5, "col.")):
                        f.testo(x + xx, 34.3, cosa, 7, NORMALE, GRAFITE, "destra")
                if (r // 5) % 2 == 0:
                    f.riquadro(x - 1, y - 1.1 - passo / 2, dx - 3.5, passo + 0.05, CARTA)
                f.testo(x + 8.2, y, str(n), 9, MEDIO, PENNA, "destra")
                f.testo(x + 11.4, y, self.parte[n], 8.5, NORMALE, GRAFITE, "centro")
                c = self.posto.get(n)
                if c is None:
                    f.testo(x + 26.5, y, "senza posto", 6.5, NORMALE, GRAFITE, "destra")
                else:
                    f.testo(x + 19, y, str(c // self.colonne + 1), 9, NORMALE, INCHIOSTRO, "destra")
                    f.testo(x + 26.5, y, str(c % self.colonne + 1), 9, NORMALE, INCHIOSTRO, "destra")

    # --- ordine ------------------------------------------------------------------------------
    def tappe(self) -> list[tuple[str, str, list[int]]]:
        """L'ordine di montaggio a tratti: i quattro lati della cornice, poi una riga alla volta."""
        R, C = self.righe, self.colonne
        modo = self.d["montaggio"].get("ordine", "bordo")
        fila = ordine(R, C, modo)
        if modo == "righe" or R < 3 or C < 3:
            return [(f"Riga {r + 1}", "", fila[r * C:(r + 1) * C]) for r in range(R)]
        lati = [("Lato alto", "verso destra", C), ("Lato destro", "verso il basso", R - 1),
                ("Lato basso", "verso sinistra", C - 1), ("Lato sinistro", "verso l'alto", R - 2)]
        fuori, i = [], 0
        for nome, verso, n in lati:
            fuori.append((nome, verso, fila[i:i + n]))
            i += n
        return fuori + [(f"Riga {r + 1}", "dalla colonna 2", fila[i + (r - 1) * (C - 2):i + r * (C - 2)])
                        for r in range(1, R - 1)]

    def pagine_ordine(self, tappe: list) -> tuple[list[list], float]:
        """Dove cade ogni tappa e quanto sono alte le caselle: più alte possibile col minor numero di pagine."""
        prove = []
        for alta in (8.0, 7.6, 7.2, 6.8, 6.4):
            fogli, y = [[]], 66.0
            for t in tappe:
                h = -(-len(t[2]) // PER_FILA) * alta + 3.0
                if y + h > ALTA - 13:
                    fogli.append([])
                    y = 32.0
                fogli[-1].append((y, t))
                y += h
            prove.append((len(fogli), -alta, fogli))
        _, alta, fogli = min(prove, key=lambda p: p[:2])
        return fogli, -alta

    def ordine(self, fogli: list[list], h: float) -> None:
        f, w = self.f, (UTILE - 25) / PER_FILA
        for k, foglio in enumerate(fogli):
            f.nuova("L'ordine consigliato", "Metti una croce sui pezzi già a posto.", "L'ordine consigliato" if k == 0 else None)
            if k == 0:
                self.disegno_ordine(MARGINE, 34, self.d["montaggio"].get("ordine", "bordo") != "righe")
            for y, (nome, verso, caselle) in foglio:
                f.testo(MARGINE, y + h / 2 + 1.2, nome, 10, MEDIO)
                if verso:
                    f.testo(MARGINE, y + h / 2 + 5.2, verso, 7.5, NORMALE, GRAFITE)
                for i, c in enumerate(caselle):
                    r, j = divmod(i, PER_FILA)
                    x, yy, v = MARGINE + 25 + j * w, y + r * h, self.caselle[c]
                    f.riquadro(x, yy, w, h, None if v.get("n") else CARTA, FILO, 0.2)
                    self.numero(np.array([x + w / 2, yy + h / 2]), v, 10.5, c in self.messi)

    def disegno_ordine(self, x: float, y: float, cornice: bool) -> None:
        f, w, h = self.f, 32.0, 22.0
        f.riquadro(x, y, w, h, CARTONE)
        if cornice:
            f.riquadro(x + 4, y + 4, w - 8, h - 8, CARTA)
            m = 2.0
            for a, b in (((m, m), (w - m, m)), ((w - m, m), (w - m, h - m)), ((w - m, h - m), (m, h - m)), ((m, h - m), (m, m + 2.5))):
                f.freccia(x + a[0], y + a[1], x + b[0], y + b[1])
        for k in range(3):
            f.freccia(x + 6.5, y + 7.5 + 3.5 * k, x + w - 6.5, y + 7.5 + 3.5 * k, GRAFITE, 0.3)
        testo = ("Prima la cornice, girando in senso orario dall'angolo in alto a sinistra. Poi l'interno, una riga alla volta "
                 "da sinistra a destra: ogni pezzo nuovo tocca sempre almeno due pezzi già messi." if cornice else
                 "Una riga alla volta, dall'alto in basso e da sinistra a destra.")
        yy = f.brano(x + w + 6, y + 3.6, UTILE - w - 6, testo, 10, NORMALE, INCHIOSTRO, 1.45)
        f.brano(x + w + 6, yy + 1.6, UTILE - w - 6, "La lettera piccola è il riquadro del tavolo. Conviene raccogliere una tappa "
                "intera, un riquadro dopo l'altro, e poi metterla giù.", 10, NORMALE, GRAFITE, 1.45)


def conta(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def in_riga(nodi: np.ndarray) -> np.ndarray:
    """I centri delle caselle, per righe, su linee dritte: i pezzi veri ballano di un millimetro, i numeri no."""
    C = (nodi[:-1, :-1] + nodi[1:, :-1] + nodi[:-1, 1:] + nodi[1:, 1:]) / 4
    r, c = (np.arange(n) - (n - 1) / 2 for n in C.shape[:2])
    x, y = C[..., 0], C[..., 1]
    storta_x = (r @ (x - x.mean(0))).mean() / max(r @ r, 1e-9)
    storta_y = ((y - y.mean(1, keepdims=True)) @ c).mean() / max(c @ c, 1e-9)
    return np.stack([x.mean(0) + storta_x * r[:, None], y.mean(1, keepdims=True) + storta_y * c], -1).reshape(-1, 2)


def punti(p: list) -> np.ndarray:
    """Una sagoma delle scene (x, y, x, y...) come coppie."""
    return np.array(p, float).reshape(-1, 2)


# --- come si divide -------------------------------------------------------------------------------

def _fette(n: int, quante: int) -> list[tuple[int, int]]:
    tagli = [round(i * n / quante) for i in range(quante + 1)]
    return list(pairwise(tagli))


def dividi_mappa(colonne: int, righe: int, passo: np.ndarray) -> tuple[list, list]:
    """Il minor numero di pagine che lascia caselle grandi abbastanza. A parità, le caselle più grandi."""
    prove = []
    for kc in range(1, colonne + 1):
        for kr in range(1, righe + 1):
            c, r = -(-colonne // kc), -(-righe // kr)
            s = min(MAPPA_LARGA / (c * passo[0]), MAPPA_ALTA / (r * passo[1]))
            prove.append((s * passo[0] < CASELLA_MINIMA, kc * kr, -s, kc, kr))
    *_, kc, kr = min(prove)
    return _fette(colonne, kc), _fette(righe, kr)


def dividi_tavolo(t: dict) -> tuple[list[Parte], tuple[int, int]]:
    """Il tavolo a riquadri, tagliato dove passano meno pezzi, e la loro griglia (in largo, in alto). Ogni pezzo sta
    in un riquadro solo; quelli senza pezzi non si stampano."""
    lato = t["casella"]
    P = [punti(p["p"]) for p in t["pezzi"]]
    basso, alto = np.array([p.min(0) for p in P]), np.array([p.max(0) for p in P])
    centri = np.array([p["c"] for p in t["pezzi"]], float)
    o, dim = basso.min(0), alto.max(0) - basso.min(0)
    prove = []
    for nx in range(1, 13):
        for ny in range(1, 13):
            s = min(UTILE / (dim[0] / nx + 1.2 * lato), TAVOLO_ALTO / (dim[1] / ny + 1.2 * lato))
            prove.append((s * lato < PEZZO_MINIMO, nx * ny, -s, nx, ny))
    *_, nx, ny = min(prove)
    tagli = []
    for asse, n in ((0, nx), (1, ny)):
        qui = [-np.inf]
        for k in range(1, n):
            x = o[asse] + dim[asse] * k / n + np.linspace(-0.9, 0.9, 37) * lato
            attraversati = ((basso[:, asse, None] < x) & (alto[:, asse, None] > x)).sum(0)
            qui.append(float(x[np.lexsort((np.abs(x - x[18]), attraversati))[0]]))
        tagli.append([*qui, np.inf])
    parti = []
    for j in range(ny):
        for i in range(nx):
            dentro = np.nonzero((centri[:, 0] >= tagli[0][i]) & (centri[:, 0] < tagli[0][i + 1])
                                & (centri[:, 1] >= tagli[1][j]) & (centri[:, 1] < tagli[1][j + 1]))[0]
            if len(dentro):
                zona = (*(basso[dentro].min(0) - 0.25 * lato), *(alto[dentro].max(0) + 0.25 * lato))
                parti.append(Parte(lettera(len(parti)), j * nx + i, zona, [int(k) + 1 for k in dentro]))
    return parti, (nx, ny)

"""Gli strumenti con cui Claude guarda il puzzle, lo corregge e risponde a chi lo monta.

Claude legge solo i nomi, le docstring di `crea` e le risposte: devono bastargli. Una casella si scrive «r3
c12», un pezzo si chiama col suo numero, come li vede chi usa l'app.

Quello che Claude decide guardando (`visti`, `esclusi`) resta separato da quello che si è provato con le mani
(`messi`, `fissi`, `vietati`): pesa più di ogni calcolo, ma cede davanti alle mani, e un pezzo messo non si
tocca.
"""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

import cv2
import numpy as np

from . import guida, tavolo, viste
from . import solutore as so
from .forma import DRITTO, IGNOTO, INCAVO, SPORGENZA
from .mcp import ErroreStrumento, Immagine, ServerMCP, Strumento
from .motore import Caldo, Motore, NonPronto
from .progetto import Archivio, Puzzle
from .soluzione import DUBBIO, OCCHIO, PROBABILE, SICURO, VUOTA, Montato

if TYPE_CHECKING:
    from .aiutante import Aiutante

VERSIONE = "1"
BILICO = 15.0           # sotto questi punti il calcolo non sa scegliere: tre volte il margine di un «probabile»
CONFRONTI, FOGLIO = 12, 24                      # caselle in un confronto, pezzi in un foglio
NOMI = {VUOTA: "vuota", DUBBIO: "dubbio", PROBABILE: "probabile", SICURO: "sicuro"}
LATI = ("su", "destra", "giù", "sinistra")

REGOLE = """\
Incastro risolve puzzle veri a partire dalle foto: ha numerato i pezzi sparsi sul tavolo e ha calcolato dove \
va ognuno.

NUMERI
I pezzi si chiamano col numero che hanno nella foto del tavolo, da 1 in su, da sinistra a destra e dall'alto \
in basso. Il numero non dice dove va il pezzo. Le caselle del puzzle finito si contano da 1 a partire \
dall'alto a sinistra: negli strumenti si scrivono «r3 c12», a chi usa l'app si dicono «riga 3, colonna 12».

QUANTO FIDARSI
Ogni casella è sicura, probabile, dubbia o vuota. Dubbia vuol dire che il calcolo non è convinto, non che è \
sbagliata: spesso il pezzo è giusto, ma nella foto ne toccava un altro o era tagliato dal bordo, e il suo \
contorno è venuto male. Quello che l'utente ha già messo con le mani è certo e non si sposta.

IMMAGINI
«Figura» è la stampa (la scatola), «montato» sono le foto dei pezzi messi al loro posto: stessa scala, \
stesse caselle, colori simili ma non identici. Sulla scatola possono esserci marchi, scritte e bollini che \
sui pezzi non ci sono: lì figura e pezzi sono diversi e va bene così. Una macchia del colore del tavolo \
dentro un incavo, o un bordo un po' smangiato, è il contorno venuto male nella foto: non è un pezzo \
sbagliato."""


# --- quello che Claude ha deciso --------------------------------------------------------------

def occhio(d: dict) -> dict:
    """Le decisioni di Claude su questo tavolo. Se foto o griglia sono cambiate, quelle di prima non valgono
    più."""
    r, s = d["raccolta"] or {}, d["soluzione"] or {}
    segno = [r.get("versione"), s.get("righe"), s.get("colonne")]
    o = d["claude"].get("occhio")
    if not o or o["segno"] != segno:
        o = d["claude"]["occhio"] = {"segno": segno, "visti": {}, "esclusi": [], "nuove": 0}
    return o


def con_occhio(puzzle: Puzzle, U: np.ndarray) -> np.ndarray:
    """Quanto ogni pezzo somiglia a ogni casella, corretto da quello che Claude ha visto."""
    o = occhio(puzzle.copia())
    if not o["visti"] and not o["esclusi"]:
        return U
    U = U.copy()
    for c, (p, g) in o["visti"].items():
        U[int(c), p, g] -= OCCHIO
    for c, p in o["esclusi"]:
        U[c, p] += OCCHIO
    return U


def _decidi(puzzle: Puzzle, visti: dict[int, tuple[int, int]], esclusi: list[tuple[int, int]] = ()) -> None:
    """Scrive subito le decisioni: se il lavoro si interrompe restano."""
    with puzzle as d:
        o = occhio(d)
        for c, p in esclusi:
            if o["visti"].get(str(c), [None])[0] == p:
                del o["visti"][str(c)]
            if [c, p] not in o["esclusi"]:
                o["esclusi"].append([int(c), int(p)])
        for c, (p, g) in visti.items():     # un pezzo sta in un posto solo: vale l'ultima decisione
            o["visti"] = {k: v for k, v in o["visti"].items() if v[0] != p} | {str(c): [int(p), int(g)]}
            o["esclusi"] = [x for x in o["esclusi"] if x != [c, p]]
        o["nuove"] += len(visti) + len(esclusi)


def applica(puzzle: Puzzle, motore: Motore) -> dict:
    """Un solo ricalcolo con tutte le decisioni prese finora: ogni volta costa qualche secondo."""
    d = puzzle.copia()
    nuove, dubbi_prima = occhio(d)["nuove"], d["soluzione"]["dubbi"]
    prima = motore.caldo(puzzle).montato
    motore.ricalcola(puzzle)
    dopo = motore.caldo(puzzle).montato
    with puzzle as d:
        o = occhio(d)
        o["nuove"] = max(0, o["nuove"] - nuove)
        visti, dubbi_dopo = dict(o["visti"]), d["soluzione"]["dubbi"]
    cambiate = np.nonzero(prima.pezzo != dopo.pezzo)[0]
    return {"dubbi": (dubbi_prima, dubbi_dopo),
            "cambiate": [(int(c), int(prima.pezzo[c]), int(dopo.pezzo[c])) for c in cambiate],
            "perse": [(int(c), p) for c, (p, _) in visti.items() if dopo.pezzo[int(c)] != p]}


def _adesso(m: Montato, o: dict) -> tuple[np.ndarray, np.ndarray]:
    """Chi sta dove, contando anche gli scambi non ancora ricalcolati."""
    pezzo, giro = m.pezzo.copy(), m.giro.copy()
    for k, (p, g) in o["visti"].items():
        c = int(k)
        if pezzo[c] != p:
            da = np.nonzero(pezzo == p)[0]
            if len(da):
                pezzo[da[0]], giro[da[0]] = pezzo[c], giro[c]
            pezzo[c] = p
        giro[c] = g
    return pezzo, giro


# --- i conti che servono a giudicare ----------------------------------------------------------

class Occhi:
    """I numeri con cui si giudica una casella, preparati una volta per ogni soluzione."""

    def __init__(self, c: Caldo):
        self.r, self.ind, self.m, self.U = c.raccolta, c.indizi, c.montato, c.U
        m = self.m
        self.sol = so.Solutore(m.righe, m.colonne, self.ind.tipi, self.ind.S, self.U)
        self.tutti = np.stack([self.sol.costi_casella(k, m.pezzo, m.giro).min(1) for k in range(self.sol.N)])
        pieno = np.nonzero(m.pezzo >= 0)[0]
        self.propri = np.zeros(self.sol.N, np.float32)
        self.propri[pieno] = self.tutti[pieno, m.pezzo[pieno]]
        self.dove = np.full(self.sol.P, -1)
        self.dove[m.pezzo[pieno]] = pieno
        self.rovinati = {a["pezzo"] for a in self.r.avvisi}
        self.tavolo = tavolo.Tavolo(self.r)
        self._posa: viste.Posa | None = None

    @property
    def posa(self) -> viste.Posa:
        if self._posa is None:
            self._posa = viste.Posa(self.ind, self.m)
        return self._posa

    def dal_tavolo(self, p: int) -> np.ndarray:
        """Dai punti dell'immagine del tavolo al piano del pezzo `p`."""
        a, _, x = self.tavolo.spazi[self.r.pezzi[p].gruppo]
        return np.array([[1 / self.tavolo.scala, 0, a[0] - x], [0, 1 / self.tavolo.scala, a[1]]])

    def nome(self, c: int) -> str:
        return f"r{c // self.m.colonne + 1} c{c % self.m.colonne + 1}"

    def casella(self, testo) -> int:
        return leggi_casella(testo, self.m.righe, self.m.colonne)

    def perdite(self, c: int) -> np.ndarray:
        """Per ogni pezzo: di quanto peggiora il conto di tutto il puzzle mettendolo qui, e chi c'era al posto suo."""
        p, altrove = self.m.pezzo[c], self.dove >= 0
        t = self.tutti[c] - self.propri[c]
        if p < 0:
            t[altrove] += so.CASELLA_VUOTA - self.propri[self.dove[altrove]]
            return t
        t[altrove] += self.tutti[self.dove[altrove], p] - self.propri[self.dove[altrove]]
        t[p] = 0.0
        for v in self.sol.vicini[c]:
            if v >= 0 and self.m.pezzo[v] >= 0:     # due caselle che si toccano: il conto va fatto insieme
                q = self.m.pezzo[v]
                t[q] = max(t[q], self.sol._scambio(c, int(v), self.m))
        return t

    def incastri(self, c: int, p: int, g: int) -> tuple[list[str], int, int]:
        """I quattro lati a parole, quanti non combaciano, e quanti di questi li spiega una foto venuta
        male."""
        parole, rotti, spiegati = [], 0, 0
        for d, lato in enumerate(LATI):
            v, mio = int(self.sol.vicini[c, d]), int(self.sol.tipi[p][(d + g) % 4])
            if v < 0:
                giusto = mio in (DRITTO, IGNOTO)
                parole.append(f"{lato} bordo" + ("" if giusto else " NO (il lato non è dritto)"))
                rotti += not giusto
                continue
            q, h = int(self.m.pezzo[v]), int(self.m.giro[v])
            if q < 0 or q == p:
                parole.append(f"{lato} vuoto")
                continue
            suo = int(self.sol.tipi[q][(d + 2 + h) % 4])
            costo = float(self.ind.S[4 * p + (d + g) % 4, 4 * q + (d + 2 + h) % 4])
            if IGNOTO in (mio, suo):
                parole.append(f"{lato} non si vede nella foto")
                continue
            if costo < 6:
                parole.append(f"{lato} bene")
                continue
            if mio == suo:
                perche = {SPORGENZA: "due sporgenze", INCAVO: "due incavi", DRITTO: "due lati dritti"}[mio]
            else:
                perche = "un lato dritto" if DRITTO in (mio, suo) else "forma o colore diversi"
            rovinati = [f"il {x + 1}" for x in (p, q) if x in self.rovinati]
            if rovinati:
                perche += f", ma nella foto {' e '.join(rovinati)} {'è venuto' if len(rovinati) == 1 else 'sono venuti'} male"
            parole.append(f"{lato} {'NO' if costo >= 12 else 'così così'} ({perche})")
            rotti += costo >= 12
            spiegati += costo >= 12 and bool(rovinati)
        return parole, rotti, spiegati

    def gravita(self, c: int) -> float:
        """Quanto una casella merita di essere guardata per prima."""
        p, g = int(self.m.pezzo[c]), int(self.m.giro[c])
        _, rotti, spiegati = self.incastri(c, p, g)
        return (1.2 * min(float(self.U[c, p, g]), 20.0) + 5.0 * (rotti - spiegati) + 1.5 * spiegati
                + 2.0 * max(0.0, 12.0 - float(self.m.margine[c])))

    def descrivi(self, c: int, p: int, g: int) -> str:
        u = float(self.U[c, p, g])
        return (f"figura {'somiglia' if u < 5 else 'somiglia poco' if u < 12 else 'NON somiglia'}; "
                f"incastri: {', '.join(self.incastri(c, p, g)[0])}")

    def riga(self, c: int) -> str:
        """Una casella in una riga: il pezzo che c'è, quanto torna, chi potrebbe sostituirlo."""
        p, g = int(self.m.pezzo[c]), int(self.m.giro[c])
        if p < 0:
            return f"{self.nome(c)}: vuota"
        t = self.perdite(c)
        t[p] = np.inf
        q = int(t.argmin())
        return (f"{self.nome(c)}: pezzo {p + 1}, {NOMI[int(self.m.sicurezza[c])]}; {self.descrivi(c, p, g)}; "
                f"{'IN BILICO con' if t[q] < BILICO else 'miglior sostituto'} {q + 1} ({self.stanza(q)}) {t[q]:+.0f}")

    def stanza(self, p: int) -> str:
        c = int(self.dove[p])
        return f"ora in {self.nome(c)}, {NOMI[int(self.m.sicurezza[c])]}" if c >= 0 else "senza posto"


def occhi(puzzle: Puzzle, motore: Motore) -> Occhi:
    """I conti della soluzione di adesso. Vivono insieme ai dati del motore: quando lui li lascia vanno via
    anche loro."""
    c = motore.caldo(puzzle)
    if c.montato is None or c.indizi is None or (puzzle.dati["soluzione"] or {}).get("stato") != "pronta":
        raise ErroreStrumento("Il puzzle non è ancora risolto: servono la figura e le foto dei pezzi, poi l'utente "
                              "lo fa risolvere dall'app. Per ora funzionano stato, guarda_figura, imposta_figura e "
                              "guarda_tavolo.")
    if c.U is None:
        motore.ricalcola(puzzle)        # risolto da una versione vecchia: manca il confronto con la figura
        c = motore.caldo(puzzle)
    with motore.pesante:
        o = getattr(c, "occhi", None)
        if o is None or o.m is not c.montato:
            o = c.occhi = Occhi(c)
    return o


def dubbi(puzzle: Puzzle, motore: Motore) -> list[int]:
    """Le caselle da guardare, dalla più sospetta: prima quelle in bilico, dove un altro pezzo starebbe bene
    quasi uguale, poi quelle in cui qualcosa stona. Quelle già decise non tornano."""
    o, d = occhi(puzzle, motore), puzzle.copia()
    fatte = {int(c) for c in occhio(d)["visti"]} | set(d["montaggio"]["messi"])
    quali = [int(c) for c in np.nonzero(np.isin(o.m.sicurezza, (DUBBIO, PROBABILE)))[0] if int(c) not in fatte]
    return sorted(quali, key=lambda c: (o.m.margine[c] >= BILICO, -o.gravita(c)))


# --- la figura --------------------------------------------------------------------------------

def raffina(im: np.ndarray, angoli: np.ndarray, raggio: float = 0.006) -> tuple[np.ndarray, list[bool]]:
    """Porta ogni lato sul bordo della stampa, se ce n'è uno netto lì vicino: Claude vede bene qual è la
    figura e sbaglia di pochi punti, ma il confine della stampa è una riga dritta e si misura. Dice su quali
    lati l'ha trovato; dove non c'è resta la proposta."""
    q = np.asarray(angoli, float)
    h, w = im.shape[:2]
    diagonale = np.hypot(*(q[2] - q[0]))
    s = min(1.0, 1500 / max(h, w))
    piccola = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else im
    lab = cv2.cvtColor(cv2.GaussianBlur(piccola, (0, 0), 0.8), cv2.COLOR_BGR2LAB).astype(np.float32)
    linee, trovati = [], []
    for k in range(4):
        a, b = q[k], q[(k + 1) % 4]
        n = np.array([a[1] - b[1], b[0] - a[0]]) / max(np.hypot(*(b - a)), 1e-6)       # guarda verso il disegno
        margine = _sul_margine(a, b, w, h)
        scarti = _bordo_netto(lab, a * s, b * s, n, raggio * diagonale * s, solo_tinta_unita=margine)
        if scarti is not None:
            linee.append((a + n * scarti[0] / s, b + n * scarti[1] / s))
        else:       # senza niente attorno il disegno arriva al margine dell'immagine
            linee.append((_al_margine(a, w, h), _al_margine(b, w, h)) if margine else (a, b))
        trovati.append(scarti is not None or margine)
    nuovi = np.array([_incrocio(linee[k - 1], linee[k]) for k in range(4)])
    lontano = np.hypot(*(nuovi - q).T) > 2.5 * raggio * diagonale
    nuovi[lontano] = q[lontano]
    return np.clip(nuovi, 0, (w, h)), trovati


def _bordo_netto(lab: np.ndarray, a: np.ndarray, b: np.ndarray, n: np.ndarray, ampio: float,
                 solo_tinta_unita: bool = False) -> tuple[float, float] | None:
    """Di quanto spostare i due capi di un lato perché corra sul bordo della stampa: un salto di colore lungo
    quasi tutto il lato. Attorno a una figura ci sono spesso più righe parallele (cornice, filetto, margine
    bianco): quella buona ha il disegno da una parte e una tinta unita dall'altra."""
    r = max(4, int(np.ceil(ampio)))
    t = np.linspace(0.05, 0.95, 180)
    P = a + (b - a) * t[:, None, None] + n * np.arange(-r - 7, r + 8)[None, :, None]
    striscia = cv2.remap(lab, P[..., 0].astype(np.float32), P[..., 1].astype(np.float32), cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REPLICATE)
    # fra una colonna e l'altra: i tre punti prima contro i tre dopo
    somma = np.cumsum(np.pad(striscia, ((0, 0), (1, 0), (0, 0))), axis=1)
    medie = (somma[:, 3:] - somma[:, :-3]) / 3
    salto = np.linalg.norm(medie[:, 3:] - medie[:, :-3], axis=2)[:, 4:-4]
    m, x = salto.shape[1], (t - t[0]) / (t[-1] - t[0])
    posto = np.arange(m) - (m - 1) / 2
    da, fino = np.meshgrid(np.arange(m), np.arange(m), indexing="ij")
    # quanto è forte, e quanto è proprio lì il punto più forte: una riga di traverso incrocia il bordo e basta
    forza = np.clip((salto - 5) / 15, 0, 1)
    cima = salto / np.maximum(cv2.dilate(salto, np.ones((1, 7), np.uint8)), 1e-3)
    voti, buoni = np.zeros((m, m)), np.zeros((m, m))
    for f, k, u in zip(forza, cima, x, strict=True):
        qui = np.round(da * (1 - u) + fino * u).astype(int)
        voti += f[qui]
        buoni += (f * k)[qui]
    lontano = (posto[:, None] + posto[None]) / 2 / r
    buoni *= (buoni > 0.72 * voti) * (np.abs(da - fino) <= max(3, 0.6 * r)) * np.exp(-((lontano / 0.6) ** 2) / 2)
    voti /= len(t)
    scelta = None
    for _ in range(6):
        i, j = np.unravel_index(np.argmax(buoni), buoni.shape)
        if voti[i, j] < 0.55:
            break
        colonne = np.round(i + (j - i) * x).astype(int) + 4       # la prima delle tre medie prima del salto
        righe = np.arange(len(t))
        fuori, dentro = (np.median(np.abs(v - np.median(v, 0)), 0).sum() for v in
                         (medie[righe, colonne - 1], medie[righe, colonne + 4]))
        disegno = float(np.clip((dentro - fuori) / 10, 0, 1))
        voto = buoni[i, j] * (1 + 0.6 * disegno)
        if solo_tinta_unita and fuori > 4:
            pass        # al margine dell'immagine: fuori c'è ancora disegno, quindi non è il bordo
        elif disegno < 0.2 and abs(lontano[i, j]) > 0.4:
            pass        # tinta unita anche dentro: è un filetto della cornice
        elif scelta is None or voto > scelta[0]:
            scelta = (voto, i, j)
        buoni[max(0, i - 3):i + 4, max(0, j - 3):j + 4] = 0
    if scelta is None:
        return None
    _, i, j = scelta
    pende = (posto[j] - posto[i]) / (t[-1] - t[0])      # la striscia non arriva ai capi: si prolunga
    return float(posto[i] - pende * t[0]), float(posto[j] + pende * (1 - t[-1]))


def _sul_margine(a: np.ndarray, b: np.ndarray, w: int, h: int, quanto: float = 0.02) -> bool:
    """Un lato che corre lungo il margine dell'immagine."""
    return any(max(abs(a[k] - v), abs(b[k] - v)) < quanto * lato for k, lato in ((0, w), (1, h)) for v in (0, lato))


def _al_margine(p: np.ndarray, w: int, h: int, quanto: float = 0.02) -> np.ndarray:
    return np.array([0.0 if x < quanto * lato else lato if x > (1 - quanto) * lato else x
                     for x, lato in zip(p, (w, h), strict=True)], float)


def _incrocio(a: tuple, b: tuple) -> np.ndarray:
    da, db, d = a[1] - a[0], b[1] - b[0], b[0] - a[0]
    det = da[0] * db[1] - da[1] * db[0]
    return b[0] if abs(det) < 1e-9 else a[0] + da * ((d[0] * db[1] - d[1] * db[0]) / det)


def _quadro_storto(q: np.ndarray, w: int, h: int) -> str | None:
    """Che cosa non va in quattro angoli, o None."""
    if (q < (-0.05 * w, -0.05 * h)).any() or (q > (1.05 * w, 1.05 * h)).any():
        return "qualche angolo cade fuori dall'immagine"
    lati = np.roll(q, -1, 0) - q
    giri = lati[:, 0] * np.roll(lati[:, 1], -1) - lati[:, 1] * np.roll(lati[:, 0], -1)
    ordine = "l'ordine è alto a sinistra, alto a destra, basso a destra, basso a sinistra"
    if (giri < 0).all():
        return f"girano al contrario; {ordine}"
    if not (giri > 0).all():
        return f"i lati si incrociano; {ordine}"
    if giri.sum() / 4 < 0.05 * w * h:
        return "la figura verrebbe piccolissima"
    return None


# --- parole -----------------------------------------------------------------------------------

def leggi_casella(testo, righe: int, colonne: int) -> int:
    """Da «r3 c12» (o «riga 3, colonna 12») al numero della casella."""
    s = str(testo).lower()
    r, c, due = re.search(r"r\D*(\d+)", s), re.search(r"c\D*(\d+)", s), re.findall(r"\d+", s)
    if r and c:
        due = [r[1], c[1]]
    if len(due) != 2:
        raise ErroreStrumento(f"Non capisco la casella «{testo}»: si scrive «r3 c12» (riga 3, colonna 12).")
    r, c = map(int, due)
    if not (1 <= r <= righe and 1 <= c <= colonne):
        raise ErroreStrumento(f"La casella r{r} c{c} non esiste: il puzzle ha {righe} righe e {colonne} colonne.")
    return (r - 1) * colonne + c - 1


def _a_voce(casella) -> str:
    n = re.findall(r"\d+", str(casella))
    return f"riga {n[0]}, colonna {n[1]}" if len(n) == 2 else str(casella)


def _elenca(cose: list, quante: int = 6) -> str:
    v = [str(x) for x in cose[:quante]]
    if len(cose) > quante:
        return f"{', '.join(v)} e altri {len(cose) - quante}"
    return f"{', '.join(v[:-1])} e {v[-1]}" if len(v) > 1 else "".join(v)


def _quanti(n: int, uno: str, tanti: str) -> str:
    return f"{n} {uno if n == 1 else tanti}"


def _i_pezzi(numeri: list[int]) -> str:
    return f"il pezzo {numeri[0]}" if len(numeri) == 1 else f"i pezzi {_elenca(numeri, 4)}"


def _girato(g: float) -> str:
    g = round((g + 180) % 360 - 180)
    if abs(g) < 8:
        return "va bene com'è girato sul tavolo"
    if abs(g) > 172:
        return "va capovolto rispetto a com'è sul tavolo (mezzo giro)"
    return f"va girato di circa {abs(g)} gradi in senso {'orario' if g > 0 else 'antiorario'}"


def _sul_tavolo(t: dict, n: int) -> str:
    """Dove cercare un pezzo, a parole."""
    P = np.array([p["c"] for p in t["pezzi"]], float)
    x, y = P[n - 1] / (t["larghezza"], t["altezza"])
    i, j = min(2, int(3 * x)), min(2, int(3 * y))
    dove = (("in alto a sinistra", "in alto al centro", "in alto a destra"),
            ("a sinistra a metà altezza", "in mezzo", "a destra a metà altezza"),
            ("in basso a sinistra", "in basso al centro", "in basso a destra"))[j][i]
    vicini = (np.argsort(np.hypot(*(P - P[n - 1]).T))[1:4] + 1).tolist()
    return f"sul tavolo sta {dove} (parte {i + 1 + 3 * min(1, int(2 * y))}), vicino ai pezzi {_elenca(vicini)}"


def _esistono(quanti: int, numeri: list[int]) -> list[int]:
    for n in numeri:
        if not 1 <= n <= quanti:
            raise ErroreStrumento(f"Il pezzo {n} non esiste: i pezzi vanno da 1 a {quanti}.")
    return list(dict.fromkeys(numeri))


def racconta_stato(puzzle: Puzzle, motore: Motore) -> str:
    """A che punto è il puzzle, in poche righe."""
    d = puzzle.copia()
    f, r, s = d["figura"], d["raccolta"] or {}, d["soluzione"] or {}
    righe = [f"Puzzle «{d['nome'] or 'senza nome'}»."]
    if f:
        chi = {"prova": "non ancora trovati", "claude": "trovati da te", "mano": "messi a mano dall'utente"}[f["da"]]
        righe.append(f"Figura: immagine {f['larghezza']}x{f['altezza']}, angoli {chi}; titolo {f.get('titolo') or '?'}, "
                     f"marca {f.get('marca') or '?'}, pezzi dichiarati {f.get('dichiarati') or '?'}.")
    else:
        righe.append("Figura: non ancora caricata.")
    in_attesa = sum(x["stato"] in ("attesa", "analisi") for x in d["foto"])
    righe.append(f"Foto dei pezzi: {len(d['foto'])}" + (f", {in_attesa} ancora da guardare." if in_attesa else "."))
    if r.get("stato") == "pronta":
        a = r.get("avvisi") or {}
        note = [f"{a[k]} {v}" for k, v in (("attaccato", "ne toccavano un altro"), ("tagliato", "tagliati dal bordo"))
                if a.get(k)]
        righe.append(f"Tavolo: {r['pezzi']} pezzi numerati, {r['bordo']} di bordo"
                     + (f"; nella foto {', '.join(note)}." if note else "."))
    if s.get("stato") == "pronta":
        righe += _racconta_soluzione(puzzle, d, s)
    elif s.get("stato") == "in corso":
        righe.append("Soluzione: la sta calcolando adesso.")
    else:
        righe.append(f"Soluzione: non ancora calcolata. {s.get('errore') or ''}".strip())
    lavoro = motore.lavori.get(puzzle.id)
    if lavoro:
        righe.append(f"In corso: {lavoro['testo']} ({round(100 * lavoro['quota'])}%).")
    return "\n".join(righe)


def _racconta_soluzione(puzzle: Puzzle, d: dict, s: dict) -> list[str]:
    righe = [(f"Soluzione: {s['righe']} righe per {s['colonne']} colonne. {_quanti(s['sicuri'], 'casella sicura', 'caselle sicure')}, "
             f"{_quanti(s['probabili'], 'probabile', 'probabili')}, {_quanti(s['dubbi'], 'dubbia', 'dubbie')}, "
             f"{_quanti(s['vuote'], 'vuota', 'vuote')}; {_quanti(s['avanzati'], 'pezzo', 'pezzi')} senza posto.")]
    if occhio(d)["nuove"]:
        righe.append(f"Tue decisioni non ancora ricalcolate: {occhio(d)['nuove']}.")
    caselle, m = viste.scena(puzzle, "montato")["caselle"], d["montaggio"]

    def voce(c: int) -> str:
        return f"{caselle[c].get('n')} (r{c // s['colonne'] + 1} c{c % s['colonne'] + 1})"

    resto = guida.da_fare(d, caselle)
    avanti = f"Adesso tocca al pezzo {voce(resto[0])}" if resto else "Il puzzle è finito"
    if len(resto) > 1:
        avanti += f"; poi {', '.join(voce(c) for c in resto[1:9])}"
    messi = len(m["messi"])
    righe.append(f"Montaggio: {messi} {'pezzo messo' if messi == 1 else 'pezzi messi'} dall'utente su "
                 f"{sum('n' in c for c in caselle)}. {avanti}.")
    if m.get("saltati"):
        righe.append(f"Saltati perché l'utente non li trova: {_elenca([voce(c) for c in m['saltati']])}.")
    return righe


def racconta_dubbi(puzzle: Puzzle, motore: Motore, quanti: int = 60) -> str:
    tutti, o = dubbi(puzzle, motore), occhi(puzzle, motore)
    if not tutti:
        return "Non ci sono dubbi da guardare."
    n, fuori = sum(o.m.margine[c] < BILICO for c in tutti), []
    fuori.append(f"Caselle da guardare: {len(tutti)}" + (f", queste sono le prime {quanti}." if len(tutti) > quanti else "."))
    for titolo, quali in (
            ("IN BILICO: c'è un altro pezzo che per il calcolo ci starebbe quasi uguale. È qui che si sbaglia di più.",
             tutti[:min(n, quanti)]),
            (("QUALCOSA STONA: nessun altro pezzo ci sta bene, ma la figura o gli incastri non tornano. Quasi sempre il "
             "pezzo è giusto e nella foto è venuto male; a volte manca dalle foto quello vero."), tutti[n:quanti])):
        if quali:
            fuori += [titolo, *map(o.riga, quali)]
    return "\n".join(fuori)


# --- gli strumenti ----------------------------------------------------------------------------

CASELLA = {"type": "string", "description": "Una casella: «r3 c12» è riga 3, colonna 12.", "examples": ["r3 c12"]}
CASELLE = {"type": "array", "items": CASELLA, "minItems": 1, "examples": [["r3 c12", "r4 c12"]]}
PEZZO = {"type": "integer", "minimum": 1, "description": "Il numero di un pezzo."}
PEZZI = {"type": "array", "items": PEZZO, "minItems": 1, "examples": [[231, 45]]}
PUNTO = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
GIRO = {"type": "integer", "minimum": 1, "maximum": 4,
        "description": "Quale lato sta in alto, come dice candidati. Se manca si prende il giro che combacia meglio."}


def _mosse(**altro) -> dict:
    return {"type": "array", "minItems": 1, "maxItems": 60, "examples": [[{"pezzo": 231, "casella": "r3 c12"}]],
            "items": {"type": "object", "required": ["pezzo", "casella"],
                      "properties": {"pezzo": PEZZO, "casella": CASELLA} | altro}}


def _controlla_mani(o: Occhi, d: dict, c: int, p: int | None = None) -> None:
    """Quello che l'utente ha provato con le mani non si discute."""
    m = d["montaggio"]
    if c in m["messi"] or str(c) in m["fissi"]:
        raise ErroreStrumento(f"In {o.nome(c)} l'utente ha già messo il pezzo {o.m.pezzo[c] + 1} con le mani: non si "
                              "tocca.")
    altrove = next((int(k) for k, (q, _) in m["fissi"].items() if q == p), None)
    if altrove is not None:
        raise ErroreStrumento(f"Il pezzo {p + 1} l'utente l'ha già messo in {o.nome(altrove)} con le mani: non si tocca.")
    if [c, p] in m["vietati"]:
        raise ErroreStrumento(f"L'utente ha già provato il pezzo {p + 1} in {o.nome(c)} e non entra.")


def _dalle_mani(puzzle: Puzzle, motore: Motore, o: Occhi, d: dict, quali: list[tuple[int, int]]) -> list[int]:
    """L'utente ha messo un pezzo dove l'app ne prevedeva un altro, ed entra: le mani hanno ragione e i conti
    si adeguano. Si rifiuta solo quello che è impossibile, un lato dritto in mezzo o un lato coi denti sul
    bordo."""
    mosse = {}
    for c, n in quali:
        _controlla_mani(o, d, c, n)
        costi = o.sol.costi_casella(c, o.m.pezzo, o.m.giro)[n]
        giri = [g for g in range(4) if all(
            (o.sol.tipi[n][(k + g) % 4] in (DRITTO, IGNOTO)) if v < 0 else o.sol.tipi[n][(k + g) % 4] != DRITTO
            for k, v in enumerate(o.sol.vicini[c]))]
        if not giri:
            perche = "lì servono i lati dritti" if (o.sol.vicini[c] < 0).any() else "ha un lato dritto, quindi va sul bordo"
            raise ErroreStrumento(f"Il pezzo {n + 1} non può stare in {o.nome(c)}: {perche}. Forse l'utente ha letto male il "
                                  "numero o ha contato male la casella: diglielo e chiedi di ricontrollare.")
        mosse[c] = (n, min(giri, key=lambda g: costi[g]))
    pezzi = {n for n, _ in mosse.values()}
    with puzzle as dati:
        m = dati["montaggio"]
        m["fissi"] = {k: v for k, v in m["fissi"].items() if v[0] not in pezzi} | {str(c): list(v) for c, v in mosse.items()}
        m["vietati"] = [x for x in m["vietati"] if (x[0], x[1]) not in {(c, n) for c, (n, _) in mosse.items()}]
    return motore.ricalcola(puzzle)


def crea(archivio: Archivio, motore: Motore, aiutante: Aiutante | None = None) -> ServerMCP:
    """Il server MCP con tutti gli strumenti. Ogni strumento riceve per primo il puzzle su cui lavorare."""

    def apri(ident: str | None) -> Puzzle:
        if ident:
            try:
                return archivio.apri(ident)
            except KeyError:
                raise ErroreStrumento("Questo puzzle non c'è più nell'app.") from None
        elenco = archivio.elenco()
        if not elenco:
            raise ErroreStrumento("Nell'app non c'è ancora nessun puzzle: l'utente deve crearne uno.")
        return elenco[0]

    def prima(p: Puzzle, s: Strumento, argomenti: dict) -> None:
        testo = s.racconto(argomenti) if callable(s.racconto) else s.racconto
        if aiutante and testo:
            aiutante.racconta(p, testo)

    def annota(p: Puzzle, frase: str = "", confermate: int = 0, pezzi: list[int] = ()) -> None:
        if aiutante:
            aiutante.annota(p, frase, confermate, list(pezzi))

    def risolto(p: Puzzle) -> tuple[Occhi, dict]:
        try:
            return occhi(p, motore), p.copia()
        except NonPronto as e:
            raise ErroreStrumento(str(e)) from e

    def scena_tavolo(p: Puzzle) -> dict:
        if (p.dati["raccolta"] or {}).get("stato") != "pronta" or not p.file("tavolo.json").exists():
            raise ErroreStrumento("L'immagine del tavolo non è pronta: mancano le foto dei pezzi, o le sta ancora "
                                  "unendo.")
        return viste.scena(p, "tavolo")

    mcp = ServerMCP("incastro", VERSIONE, REGOLE, apri=apri, prima=prima)

    # --- guardare
    @mcp.strumento("stato", racconto="Guarda a che punto è il puzzle")
    def stato(p):
        """A che punto è il puzzle, in poche righe: figura, foto, pezzi trovati, righe e colonne, quante
        caselle sono sicure o dubbie, quanti pezzi l'utente ha già messo e quali vengono dopo. Comincia da qui
        se non sai ancora niente di questo puzzle."""
        return racconta_stato(p, motore)

    @mcp.strumento("guarda_figura", proprieta={
        "griglia": {"type": "boolean", "description": "true: la figura divisa nelle caselle del puzzle."}},
        racconto=lambda a: "Guarda la figura divisa in caselle" if a.get("griglia") else "Guarda la figura")
    def guarda_figura(p, griglia=False):
        """La figura del puzzle finito. Senza griglia è l'immagine caricata dall'utente, com'è: può essere la
        foto di una scatola, e serve a trovarne gli angoli. Con griglia=true (solo a puzzle risolto) è
        raddrizzata e divisa nelle caselle, coi numeri di riga e di colonna sui margini: serve a sapere in che
        casella cade un particolare del disegno."""
        f = p.copia()["figura"]
        if not f:
            raise ErroreStrumento("L'utente non ha ancora caricato la figura del puzzle finito.")
        if griglia:
            o, _ = risolto(p)
            return [f"La figura in {o.m.righe} righe e {o.m.colonne} colonne. Le linee gialle sono ogni 5.",
                    Immagine(viste.figura_a_caselle(p))]
        dati, s = viste.figura(p)
        testo = (f"Immagine larga {round(f['larghezza'] * s)} e alta {round(f['altezza'] * s)} punti. Le coordinate "
                 "partono da (0, 0) in alto a sinistra: x verso destra, y verso il basso.")
        if f["da"] != "prova":
            angoli = np.round(np.array(f["angoli"]) * s).astype(int).tolist()
            testo += f" Angoli già salvati ({'dall utente, a mano' if f['da'] == 'mano' else 'da te'}): {angoli}."
        return [testo, Immagine(dati)]

    @mcp.strumento("imposta_figura", proprieta={
        "angoli": {"type": "array", "minItems": 4, "maxItems": 4, "items": PUNTO,
                   "examples": [[[210, 180], [905, 176], [911, 1130], [204, 1138]]],
                   "description": "I quattro angoli come [x, y]: alto a sinistra, alto a destra, basso a destra, basso a "
                   "sinistra del disegno visto dritto (se la foto è girata, l'alto è quello del disegno)."},
        "titolo": {"type": "string", "description": "Il titolo scritto sulla scatola. Se non c'è, due o quattro parole che "
                   "dicono che cosa si vede: è il nome con cui l'utente ritroverà questo puzzle nell'app."},
        "marca": {"type": "string", "description": "Chi fa il puzzle, se si legge."},
        "pezzi_dichiarati": {"type": "integer", "minimum": 4, "maximum": 60000,
                             "description": "Quanti pezzi dice la scatola, se si legge."}}, solo_lettura=False,
        racconto=lambda a: "Segna gli angoli della figura" if a.get("angoli") else "Scrive titolo e numero di pezzi")
    def imposta_figura(p, angoli=None, titolo=None, marca=None, pezzi_dichiarati=None):
        """Salva quello che hai letto nell'immagine caricata. Passa solo le voci che conosci davvero. Gli
        angoli sono quelli del disegno che si ottiene montando il puzzle, non quelli della scatola, in punti
        dell'immagine di guarda_figura. La prima volta l'app li porta sul bordo netto più vicino, se ce n'è
        uno; poi ti rimanda i quattro angoli ingranditi, con le linee verdi che devono correre sul confine del
        disegno. Se la richiami, gli angoli nuovi restano esattamente come li dai."""
        f = p.copia()["figura"]
        if not f:
            raise ErroreStrumento("L'utente non ha ancora caricato la figura del puzzle finito.")
        w, h, nuovi, esito = f["larghezza"], f["altezza"], None, []
        if angoli is not None and f["da"] == "mano":
            esito.append("Gli angoli li ha già messi l'utente a mano: restano i suoi.")
        elif angoli is not None:
            s = viste.scala_vista(w, h)
            q = np.array(angoli, float) / s
            guaio = _quadro_storto(q, w, h)
            if guaio:
                raise ErroreStrumento(f"Questi angoli non tornano: {guaio}. L'immagine di guarda_figura è larga "
                                      f"{round(w * s)} e alta {round(h * s)} punti.")
            nuovi = np.clip(q, 0, (w, h))
            if f["da"] == "prova":      # dopo, Claude sta correggendo guardando da vicino: ha ragione lui
                nuovi, _ = raffina(p.leggi_figura(), nuovi)
        voci = {k: v.strip()[:120] if isinstance(v, str) else v for k, v in
                (("titolo", titolo), ("marca", marca), ("dichiarati", pezzi_dichiarati)) if v}
        with p as d:
            d["figura"] |= voci
            if nuovi is not None and d["figura"]["da"] != "mano":
                d["figura"] |= {"angoli": nuovi.round(1).tolist(), "da": "claude"}
            if voci.get("titolo") and d["nome"].strip() in ("", "Puzzle nuovo"):      # così lo chiama il server finché non ha un nome
                d["nome"] = voci["titolo"][:80]
        motore.evento("puzzle", {"puzzle": p.id})
        esito += [f"Salvato: {', '.join(f'{k} {v}' for k, v in voci.items())}."] if voci else []
        if nuovi is None:
            return " ".join(esito) or "Non hai passato niente da salvare."
        annota(p, "Segnati gli angoli della figura")
        salvati = np.round(nuovi * viste.scala_vista(w, h)).astype(int).tolist()
        esito.append(f"Angoli salvati: {salvati}. Eccoli ingranditi: il disegno del puzzle deve stare tutto dentro le linee "
                     "verdi e arrivarci contro. Uno scarto di qualche punto non conta. Solo se una linea corre su una "
                     "cornice, su un margine bianco o in mezzo al disegno richiama imposta_figura con gli angoli corretti: "
                     "resteranno come li dai.")
        return [" ".join(esito), Immagine(viste.angoli_da_vicino(p, nuovi))]

    @mcp.strumento("guarda_tavolo", proprieta={
        "pezzi": PEZZI | {"maxItems": 60}, "parte": {"type": "integer", "minimum": 1, "maximum": viste.PARTI}},
        racconto=lambda a: f"Cerca sul tavolo {_i_pezzi(a['pezzi'])}" if a.get("pezzi") else "Guarda il tavolo")
    def guarda_tavolo(p, pezzi=None, parte=None):
        """Il tavolo visto dall'alto, coi pezzi numerati e sparsi come nella foto. Con `pezzi` mostra la zona
        dove stanno quelli, cerchiati in giallo. Con `parte` (1, 2, 3 la metà alta da sinistra a destra; 4, 5,
        6 quella bassa) una parte ingrandita, dove si leggono tutti i numeri. Senza niente, tutto il tavolo in
        piccolo."""
        t = scena_tavolo(p)
        numeri = _esistono(len(t["pezzi"]), pezzi or [])
        testo = [f"Pezzo {n}: {_sul_tavolo(t, n)}." for n in numeri[:12]] or [
            f"Il tavolo coi suoi {len(t['pezzi'])} pezzi" + (f", parte {parte} di {viste.PARTI}." if parte else ".")]
        return ["\n".join(testo), Immagine(viste.tavolo(p, numeri or None, None if numeri else parte))]

    @mcp.strumento("guarda_pezzi", proprieta={"pezzi": PEZZI | {"maxItems": FOGLIO}}, obbligatori=["pezzi"],
                   racconto=lambda a: f"Guarda da vicino {_i_pezzi(a['pezzi'])}")
    def guarda_pezzi(p, pezzi):
        """Alcuni pezzi grandi, uno accanto all'altro, ognuno col suo numero e la casella dove va. Quelli che
        hanno un posto sono girati come staranno nel puzzle."""
        return Immagine(viste.pezzi(p, _esistono(len(scena_tavolo(p)["pezzi"]), pezzi)))

    @mcp.strumento("guarda_zona", proprieta={
        "da": CASELLA | {"description": "L'angolo in alto a sinistra della zona, per esempio «r3 c5»."},
        "a": CASELLA | {"description": "L'angolo in basso a destra. Se manca, si vede `da` con due caselle attorno."}},
        obbligatori=["da"], racconto=lambda a: f"Guarda la zona {_a_voce(a['da'])}")
    def guarda_zona(p, da, a=None):
        """Una zona del puzzle finito, due volte alla stessa scala: la figura e i pezzi montati, coi loro
        numeri. Numero bianco: sicuro; giallo: probabile; rosso: dubbio; verde: già messo dall'utente. I
        numeri arrivano anche come testo, riga per riga. Per vedere bene i particolari resta sotto le 8 righe
        per 8 colonne; al massimo 14 per 28."""
        o, d = risolto(p)
        n = o.casella(da)
        (r0, c0), (r1, c1) = divmod(n, o.m.colonne), divmod(o.casella(a) if a else n, o.m.colonne)
        attorno = 0 if a else 2
        r0, r1 = max(0, min(r0, r1) - attorno), min(o.m.righe, max(r0, r1) + attorno + 1)
        c0, c1 = max(0, min(c0, c1) - attorno), min(o.m.colonne, max(c0, c1) + attorno + 1)
        if r1 - r0 > 14 or c1 - c0 > 28:
            raise ErroreStrumento(f"La zona è troppo grande ({r1 - r0} righe per {c1 - c0} colonne): al massimo 14 per "
                                  "28. Per vedere tutto il disegno usa guarda_figura con griglia=true.")
        righe, messi = ["I pezzi di questa zona (? dubbio, * già messo dall'utente):"], set(d["montaggio"]["messi"])
        for r in range(r0, r1):
            voci = []
            for c in range(c0, c1):
                k = r * o.m.colonne + c
                segno = "*" if k in messi else "?" if o.m.sicurezza[k] == DUBBIO else ""
                voci.append(f"c{c + 1} {o.m.pezzo[k] + 1}{segno}" if o.m.pezzo[k] >= 0 else f"c{c + 1} vuota")
            righe.append(f"r{r + 1}: {', '.join(voci)}")
        return ["\n".join(righe), Immagine(viste.zona(p, r0, c0, r1, c1, None if a else [n]))]

    @mcp.strumento("confronta", proprieta={"caselle": CASELLE | {"maxItems": CONFRONTI}}, obbligatori=["caselle"],
                   racconto=lambda a: (f"Confronta {len(a['caselle'])} caselle con la figura" if len(a["caselle"]) > 1
                                       else f"Confronta con la figura {_a_voce(a['caselle'][0])}"))
    def confronta(p, caselle):
        """Fino a 12 caselle in una sola immagine: è il modo più veloce di controllare i dubbi. Per ogni
        casella due riquadri di 3x3 caselle, a sinistra la figura e a destra i pezzi montati; la casella in
        esame è quella in mezzo, fra gli angolini gialli. Se il pezzo è giusto, dentro gli angolini il disegno
        è lo stesso della figura e continua nei pezzi vicini. Il testo dà, per ogni casella, i numeri del
        calcolo come in dubbi."""
        o, _ = risolto(p)
        quali = list(dict.fromkeys(o.casella(c) for c in caselle))
        return ["\n".join(o.riga(c) for c in quali), Immagine(viste.confronti(p, quali))]

    @mcp.strumento("dubbi", proprieta={"quanti": {"type": "integer", "minimum": 1, "maximum": 150,
                                        "description": "Quante caselle al massimo (di solito 60)."}},
                   racconto="Apre l'elenco dei dubbi")
    def elenco_dubbi(p, quanti=60):
        """Le caselle di cui il calcolo non è convinto, dalla più sospetta. Per ognuna: il pezzo che c'è, se somiglia
        alla figura, come combaciano i quattro lati, e il miglior sostituto coi punti. I punti dicono di quanto
        peggiora il conto di tutto il puzzle scambiandoli: negativi, il sostituto è migliore; fino a 5, quasi pari;
        oltre 15, il calcolo lo esclude. Due caselle che si indicano a vicenda come sostituto possono essere scambiate
        fra loro."""
        risolto(p)
        return racconta_dubbi(p, motore, quanti)

    @mcp.strumento("candidati", proprieta={"casella": CASELLA, "pezzi": PEZZI | {"maxItems": 6}},
                   obbligatori=["casella"],
                   racconto=lambda a: f"Prova altri pezzi in {_a_voce(a['casella'])}")
    def candidati(p, casella, pezzi=None):
        """I pezzi che potrebbero stare in una casella. L'immagine mostra prima la figura, poi ogni candidato
        disegnato davvero al suo posto fra i vicini di adesso: a righe viola dove finisce sopra un vicino,
        nero dove resta un buco. Il testo dà i numeri del calcolo. Usalo sulle caselle che ti sembrano
        sbagliate, non su tutte. Con `pezzi` provi quelli che vuoi tu."""
        o, _ = risolto(p)
        c, m = o.casella(casella), o.m
        costi, t, ora = o.sol.costi_casella(c, m.pezzo, m.giro), o.perdite(c), int(m.pezzo[c])
        if pezzi:
            scelti = [n - 1 for n in _esistono(o.sol.P, pezzi)]
        else:       # chi converrebbe scambiare, e chi starebbe meglio qui anche se il suo posto sembra un altro
            scelti = np.argsort(t)[:5].tolist() + np.argsort(costi.min(1))[:7].tolist()
        scelti = [q for q in dict.fromkeys(([ora] if ora >= 0 else []) + scelti) if o.ind.forme[q] is not None][:7]
        if not scelti:
            raise ErroreStrumento("Di questi pezzi non si legge la forma: non posso disegnarli al loro posto.")
        righe, disegni = [f"Casella {o.nome(c)}:"], []
        for q in scelti:
            g = int(m.giro[c]) if q == ora else int(costi[q].argmin())
            disegni.append((q + 1, g, "adesso" if q == ora else f"{t[q]:+.0f}"))
            righe.append(f"{q + 1}: quello di adesso; {o.descrivi(c, q, g)}" if q == ora else
                         f"{q + 1}: {o.stanza(q)}; {o.descrivi(c, q, g)}; scambiandoli {t[q]:+.0f} punti; lato_su {g + 1}")
            altro = next(int(k) for k in np.argsort(costi[q]) if k != g)
            peggio = float(costi[q][altro] - costi[q][g])
            if q == ora and peggio < 2.5 * BILICO:      # i lati permettono anche di girarlo in un altro modo
                disegni.append((q + 1, altro, f"girato {peggio:+.0f}"))
                righe.append(f"{q + 1}: lo stesso di adesso girato in un altro modo; {o.descrivi(c, q, altro)}; "
                             f"{peggio:+.0f} punti; lato_su {altro + 1}")
        return ["\n".join(righe), Immagine(viste.candidati(p, o.posa, o.dal_tavolo, c, disegni))]

    @mcp.strumento("trova", proprieta={"pezzi": PEZZI | {"maxItems": 40}, "caselle": CASELLE | {"maxItems": 40}},
                   racconto=lambda a: (f"Cerca {_i_pezzi(a['pezzi'])}" if a.get("pezzi") else
                                       f"Cerca il pezzo di {_a_voce(a['caselle'][0])}" if a.get("caselle") else ""))
    def trova(p, pezzi=None, caselle=None):
        """Dove sta un pezzo sul tavolo e dove va nel puzzle; oppure, data una casella, quale pezzo ci va.
        Dice anche quanto è sicuro, di quanto va girato, quali pezzi avrà attorno e se l'utente l'ha già
        messo. Solo testo, risponde subito."""
        t = scena_tavolo(p)
        if not pezzi and not caselle:
            raise ErroreStrumento("Dimmi quali: `pezzi` con i numeri, oppure `caselle`.")
        numeri, righe = _esistono(len(t["pezzi"]), pezzi or []), []
        if (p.dati["soluzione"] or {}).get("stato") != "pronta":
            return "\n".join([f"Pezzo {n}: {_sul_tavolo(t, n)}." for n in numeri]
                             + ["Il puzzle non è ancora risolto: non si sa dove vanno i pezzi."])
        o, d = risolto(p)
        scena, messi = viste.scena(p, "montato"), set(d["montaggio"]["messi"])
        for c in dict.fromkeys(o.casella(x) for x in caselle or []):
            if o.m.pezzo[c] >= 0:
                numeri.append(int(o.m.pezzo[c]) + 1)
            else:
                righe.append(f"In {o.nome(c)} non c'è nessun pezzo: la casella è rimasta vuota.")
        for n in dict.fromkeys(numeri):
            c = int(o.dove[n - 1])
            if c < 0:
                righe.append(f"Pezzo {n}: {_sul_tavolo(t, n)}. Non ha trovato posto nel puzzle.")
                continue
            vicini = [f"{lato} {o.m.pezzo[v] + 1}" for lato, v in zip(LATI, o.sol.vicini[c], strict=True)
                      if v >= 0 and o.m.pezzo[v] >= 0]
            messo = ", già messo dall'utente" if c in messi else ""
            righe.append(f"Pezzo {n}: va in {o.nome(c)} ({NOMI[int(o.m.sicurezza[c])]}{messo}); {_sul_tavolo(t, n)}; "
                         f"{_girato(scena['caselle'][c].get('g', 0.0))}. Attorno: {', '.join(vicini)}.")
        return "\n".join(righe)

    # --- decidere
    @mcp.strumento("metti", proprieta={"mosse": _mosse(lato_su=GIRO)}, obbligatori=["mosse"], solo_lettura=False,
                   racconto=lambda a: (f"Sposta il pezzo {a['mosse'][0]['pezzo']} in {_a_voce(a['mosse'][0]['casella'])}"
                                       if len(a["mosse"]) == 1 else f"Sposta {len(a['mosse'])} pezzi"))
    def metti(p, mosse):
        """Mette un pezzo in una casella, scambiandolo con quello che c'era. Serve quando hai visto che il
        pezzo di adesso è sbagliato e questo è giusto. Metti tutte le mosse che puoi in una chiamata sola. Non
        ricalcola: alla fine chiama ricalcola una volta."""
        o, d = risolto(p)
        fatte = []
        for x in mosse:
            c, n = o.casella(x["casella"]), _esistono(o.sol.P, [x["pezzo"]])[0] - 1
            _controlla_mani(o, d, c, n)
            pezzo, giro = _adesso(o.m, occhio(p.copia()))
            g = x["lato_su"] - 1 if x.get("lato_su") else int(o.sol.costi_casella(c, pezzo, giro)[n].argmin())
            cera, da = int(pezzo[c]), np.nonzero(pezzo == n)[0]
            _decidi(p, {c: (n, g)}, [(c, cera)] if cera not in (-1, n) else [])
            frase = f"{n + 1} in {o.nome(c)}"
            if cera not in (-1, n):
                frase += f" al posto del {cera + 1}, che " + (f"passa in {o.nome(int(da[0]))}" if len(da) else "resta fuori")
            peggio = float(o.perdite(c)[n]) if o.m.pezzo[c] == cera else 0.0
            if peggio > 25:
                frase += f" (attenzione: per il calcolo peggiora di {peggio:.0f} punti, riguardalo con candidati)"
            fatte.append(frase)
            annota(p, f"Spostato il pezzo {n + 1} in {_a_voce(o.nome(c))}", pezzi=[n + 1])
        return f"Segnato: {'; '.join(fatte)}. Quando hai finito con tutte le decisioni chiama ricalcola."

    @mcp.strumento("vieta", proprieta={"mosse": _mosse()}, obbligatori=["mosse"], solo_lettura=False,
                   racconto=lambda a: (f"Esclude il pezzo {a['mosse'][0]['pezzo']} da {_a_voce(a['mosse'][0]['casella'])}"
                                       if len(a["mosse"]) == 1 else f"Esclude {len(a['mosse'])} pezzi dal loro posto"))
    def vieta(p, mosse):
        """Dice che un pezzo NON sta in una casella: serve quando vedi che è sbagliato ma non sai quale sia
        quello giusto. Al prossimo ricalcola l'app ne cerca un altro."""
        o, d = risolto(p)
        coppie = [(o.casella(x["casella"]), _esistono(o.sol.P, [x["pezzo"]])[0] - 1) for x in mosse]
        for c, _ in coppie:
            _controlla_mani(o, d, c)
        _decidi(p, {}, coppie)
        for c, n in coppie:
            annota(p, f"Tolto il pezzo {n + 1} da {_a_voce(o.nome(c))}", pezzi=[n + 1])
        detto = "; ".join(f"{n + 1} non sta in {o.nome(c)}" for c, n in coppie)
        return f"Segnato: {detto}. Quando hai finito chiama ricalcola."

    @mcp.strumento("conferma", proprieta={"caselle": CASELLE | {"maxItems": 150}}, obbligatori=["caselle"],
                   solo_lettura=False,
                   racconto=lambda a: (f"Conferma {len(a['caselle'])} caselle" if len(a["caselle"]) > 1
                                       else f"Conferma {_a_voce(a['caselle'][0])}"))
    def conferma(p, caselle):
        """Dice che il pezzo che c'è adesso in una casella è giusto, perché l'hai guardato e torna. Metti più
        caselle in una chiamata. Se non riesci a distinguere non confermare: resta un dubbio, e lo proverà
        l'utente con le mani."""
        o, d = risolto(p)
        quali = list(dict.fromkeys(o.casella(c) for c in caselle))
        pezzo, giro = _adesso(o.m, occhio(d))
        vuote = [o.nome(c) for c in quali if pezzo[c] < 0]
        if vuote:
            raise ErroreStrumento(f"In {_elenca(vuote)} non c'è nessun pezzo da confermare. Non ho confermato niente: "
                                  "ripeti senza queste.")
        nuove = {c: (int(pezzo[c]), int(giro[c])) for c in quali if str(c) not in d["montaggio"]["fissi"]}
        _decidi(p, nuove)
        annota(p, confermate=len(nuove))
        return (f"Confermate: {_quanti(len(nuove), 'casella', 'caselle')}."
                + (" Le altre le aveva già messe l'utente." if len(nuove) < len(quali) else ""))

    @mcp.strumento("ricalcola", solo_lettura=False, racconto="Ricalcola il puzzle")
    def ricalcola(p):
        """Rifà i conti con tutte le decisioni prese con metti, vieta e conferma, e dice che cosa è cambiato.
        Ci mette qualche secondo: chiamalo una volta sola, quando hai finito di decidere. Dopo, le immagini
        mostrano il puzzle nuovo."""
        o, _ = risolto(p)
        inizio = time.monotonic()
        try:
            e = applica(p, motore)
        except NonPronto as x:
            raise ErroreStrumento(str(x)) from x
        testo = [(f"Ricalcolato in {time.monotonic() - inizio:.0f} secondi. Caselle dubbie: prima {e['dubbi'][0]}, adesso "
                 f"{e['dubbi'][1]}.")]
        voci = [f"{o.nome(c)} da {a + 1 or 'vuota'} a {b + 1 or 'vuota'}" for c, a, b in e["cambiate"][:40]]
        testo.append(f"Caselle cambiate ({len(e['cambiate'])}): {'; '.join(voci)}." if voci else
                     "Nessun pezzo ha cambiato posto.")
        if e["perse"]:
            perse = "; ".join(f"{q + 1} in {o.nome(c)}" for c, q in e["perse"])
            testo.append(f"Non ho potuto tenere: {perse}. Vanno contro quello che ha provato l'utente, o contro un'altra "
                         "tua decisione.")
        return " ".join(testo)

    # --- quello che succede sul tavolo
    @mcp.strumento("montaggio", proprieta={
        "azione": {"type": "string", "enum": ["messo", "tolto", "non_entra", "salta"]},
        "pezzi": PEZZI | {"maxItems": 60}, "caselle": CASELLE | {"maxItems": 60}}, obbligatori=["azione"], solo_lettura=False,
        racconto=lambda a: {"messo": "Segna i pezzi messi", "tolto": "Segna i pezzi tolti",
                            "non_entra": "Cerca il pezzo giusto", "salta": "Rimanda alla fine"}[a["azione"]])
    def montaggio(p, azione, pezzi=None, caselle=None):
        """Segna quello che l'utente ha fatto con le mani. messo: il pezzo è al suo posto e ci sta. tolto:
        l'ha levato. non_entra: l'ha provato e non entra; l'app lo esclude da lì, ricalcola e dice quale
        provare. salta: non lo trova, tornerà alla fine. Usalo solo se l'utente ti ha detto di averlo fatto.
        Basta il pezzo oppure la casella; se l'utente li ha detti tutti e due passali tutti e due, nello
        stesso ordine."""
        o, d = risolto(p)
        numeri, quali = _esistono(o.sol.P, pezzi or []), [o.casella(c) for c in caselle or []]
        if not numeri and not quali:
            raise ErroreStrumento("Dimmi quale pezzo (`pezzi`) o quale casella (`caselle`).")
        if numeri and quali and len(numeri) != len(quali):
            raise ErroreStrumento("Pezzi e caselle devono essere tanti uguali, oppure passa solo gli uni o solo le altre.")
        diversi = [(c, n - 1) for n, c in zip(numeri, quali, strict=False) if o.m.pezzo[c] != n - 1]
        if diversi and azione != "messo":
            c, n = diversi[0]
            va = f"va in {o.nome(int(o.dove[n]))}" if o.dove[n] >= 0 else "non ha ancora un posto"
            raise ErroreStrumento(f"In {o.nome(c)} l'app prevede il pezzo {o.m.pezzo[c] + 1}, non il {n + 1}, che {va}. Forse "
                                  "l'utente ha letto male il numero o ha contato male la casella: diglielo, con tutti e due i "
                                  "numeri, e chiedi di ricontrollare.")
        spostati = []
        if diversi:
            spostati = _dalle_mani(p, motore, o, d, diversi)
            o, d = risolto(p)
        if not quali:
            senza = [n for n in numeri if o.dove[n - 1] < 0]
            if senza:
                raise ErroreStrumento(f"Il pezzo {senza[0]} non ha un posto nel puzzle: serve la casella.")
            quali = [int(o.dove[n - 1]) for n in numeri]
        nomi = _elenca([f"pezzo {o.m.pezzo[c] + 1} ({_a_voce(o.nome(c))})" for c in quali])
        try:
            cambiate = guida.azione(p, motore, azione, caselle=quali)
        except NonPronto as e:
            raise ErroreStrumento(str(e)) from e
        motore.evento("puzzle", {"puzzle": p.id})
        annota(p, {"messo": "Messo: ", "tolto": "Tolto: ", "non_entra": "Non entra: ", "salta": "Rimandato: "}[azione] + nomi)
        o, _ = risolto(p)
        altre = [f"{o.nome(c)} ora {o.m.pezzo[c] + 1 or 'vuota'}" for c in [*cambiate, *spostati] if c not in quali]
        anche = f" Sono cambiate anche: {_elenca(altre, 12)}." if altre else ""
        if azione != "non_entra":
            return f"Fatto.{anche}\n" + "\n".join(_racconta_soluzione(p, p.copia(), p.dati["soluzione"])[1:])
        testo = []
        for c in quali:
            n = int(o.m.pezzo[c]) + 1
            testo.append(f"Escluso. In {o.nome(c)} adesso prova il pezzo {n} ({NOMI[int(o.m.sicurezza[c])]}), "
                         f"{_sul_tavolo(scena_tavolo(p), n)}." if n else
                         f"Escluso. Per {o.nome(c)} non resta nessun pezzo che ci stia: forse quello di prima era giusto ma "
                         "girato male, o è sbagliato uno dei vicini già messi. Se l'utente lo riprova ed entra, segnalo messo "
                         "con pezzo e casella.")
            annota(p, pezzi=[n] if n else [])
        return " ".join(testo) + anche

    @mcp.strumento("segnala", proprieta={
        "pezzi": PEZZI | {"maxItems": 60},
        "testo": {"type": "string", "description": "Una frase corta per l'utente, in italiano semplice."}},
        obbligatori=["pezzi", "testo"], solo_lettura=False, racconto=lambda a: f"Indica {_i_pezzi(a['pezzi'])}")
    def segnala(p, pezzi, testo):
        """Accende alcuni pezzi sullo schermo dell'utente, così li trova subito sul tavolo e nel puzzle. I
        pezzi che nomini nella risposta finale si accendono già da soli: usa segnala quando sono tanti, o se
        stai lavorando fuori dall'app."""
        numeri = _esistono(len(scena_tavolo(p)["pezzi"]), pezzi)
        if aiutante:
            aiutante.segnala(p, testo, numeri)
        return "Fatto: l'utente li vede accesi."

    return mcp

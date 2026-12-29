"""Claude al lavoro davvero, dentro il server vero: quanto sbaglia gli angoli, quanti pezzi scambiati ritrova,
che cosa risponde. Ogni prova lancia Claude Code con l'abbonamento di chi la fa partire: poche e mirate.

    python -m prove.prova_claude scatola foto.jpg ...       (accanto, foto.json con gli angoli veri)
    python -m prove.prova_claude rovina <puzzle risolto> <dove metterlo> [bilico|nascoste]      (senza Claude)
    python -m prove.prova_claude controllo <cartella rovinata>
    python -m prove.prova_claude chat <puzzle risolto> "Dove va il 231?" "Da dove comincio?"
    python -m prove.prova_claude ferma <cartella rovinata>      (alla prima decisione di Claude)

Il puzzle si copia in una cartella provvisoria: l'originale non cambia.
"""

import base64
import json
import logging
import pickle
import shutil
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
import psutil

from incastro import server, soluzione, strumenti
from incastro import solutore as so
from incastro.motore import Motore
from incastro.progetto import Archivio, leggi_dati
from incastro.soluzione import DUBBIO, SICURO

DIARI = Path(tempfile.gettempdir()) / "incastro-diari"      # le immagini che Claude ha guardato


class Prova:
    """Il server con dentro un solo puzzle, e il diario di quello che fa Claude."""

    def __init__(self, puzzle: Path | None = None, diario: Path | None = None):
        self.casa = Path(tempfile.mkdtemp(prefix="incastro-prova-"))
        if puzzle:
            shutil.copytree(puzzle, self.casa / "puzzle" / puzzle.name)
        self.server = server.Server(server.crea(self.casa), porta=0)
        self.s = self.server.servizio
        self.s.aiutante.da_solo = False
        self.puzzle = self.s.archivio.apri(puzzle.name) if puzzle else None
        self.diario, self.inizio, self.chiamate, self.eventi = diario, time.time(), [], []
        vera, manda = self.s.mcp.chiama, self.s.aiutante.evento

        async def chiama(nome, argomenti, ident=None):
            t = time.time()
            r = await vera(nome, argomenti, ident)
            self.chiamate.append((nome, argomenti, r))
            testo = " / ".join(c["text"] for c in r["content"] if c["type"] == "text").replace("\n", " | ")
            immagini = [self._salva(nome, c["data"]) for c in r["content"] if c["type"] == "image"]
            dati = json.dumps(argomenti, ensure_ascii=False)
            self.di(f"{'ERRORE ' if r['isError'] else ''}{nome} {dati[:420]} -> {testo[:260]} "
                    f"{immagini or ''} [{time.time() - t:.1f}s]")
            return r

        def evento(tipo, dati):
            self.eventi.append((time.time(), tipo, dati))
            if tipo == "claude" and dati["evento"] != "azione":
                self.di(f"  ({dati['evento']}) {dati['testo'][:700]}")
            manda(tipo, dati)

        self.s.mcp.chiama, self.s.aiutante.evento = chiama, evento

    def _salva(self, nome: str, dati: str) -> str:
        b = base64.b64decode(dati)
        h, w = cv2.imdecode(np.frombuffer(b, np.uint8), 1).shape[:2]
        if self.diario:
            self.diario.mkdir(parents=True, exist_ok=True)
            (self.diario / f"{len(self.chiamate):02d}_{nome}.jpg").write_bytes(b)
        return f"{w}x{h}"

    def di(self, testo: str) -> None:
        print(f"[{time.time() - self.inizio:6.1f}] {testo}", flush=True)

    def __enter__(self):
        self.server.avvia()
        return self

    def __exit__(self, *_):
        self.server.ferma()
        shutil.rmtree(self.casa, ignore_errors=True)

    def lancia(self, compito: str, testo: str = "", ferma: bool = False) -> float:
        """Fa fare un compito a Claude e aspetta che finisca, o lo ferma appena ha deciso. Dà i secondi."""
        self.inizio = time.time()
        self.s.aiutante.chiedi(self.puzzle, compito, testo)
        while self.puzzle.dati["claude"].get("stato") == "al lavoro":
            time.sleep(0.2)
            if ferma and strumenti.occhio(self.puzzle.copia())["nuove"]:
                self._ferma()
                break
        durata = time.time() - self.inizio
        while self.s.aiutante._code.get(self.puzzle.id):    # dopo «ferma» applica quello che era già deciso
            time.sleep(0.2)
        m = self.puzzle.dati["claude"]["messaggi"][-1]
        self.di(f"MESSAGGIO ({m['da']}): {m['testo']}\n         azioni {m['azioni']}\n"
                f"         pezzi {m['pezzi']}")
        return durata

    def _ferma(self) -> None:
        io = psutil.Process()
        prima = [p for p in io.children(recursive=True) if "claude" in p.name().lower()]
        t = time.time()
        self.s.aiutante.ferma(self.puzzle)
        self.di(f"FERMATO in {time.time() - t:.2f}s; processi di Claude prima {len(prima)}, dopo "
                f"{sum(p.is_running() for p in prima)}")


# --- la scatola -------------------------------------------------------------------------------------

def scatola(voci: list[str]) -> None:
    for v in voci:
        if v.endswith(".json"):
            continue
        foto = Path(v)
        with Prova(diario=DIARI / foto.stem) as p:
            p.puzzle = p.s.archivio.nuovo()
            p.puzzle.metti_figura(foto)
            durata = p.lancia("scatola")
            f = p.puzzle.dati["figura"]
            scala = strumenti.viste.scala_vista(f["larghezza"], f["altezza"])
            proposte = [np.array(a["angoli"], float) / scala for n, a, r in p.chiamate
                        if n == "imposta_figura" and a.get("angoli") and not r["isError"]]
            print(f"== {foto.stem}: {durata:.0f} s; titolo {f['titolo']!r}, marca {f['marca']!r}, "
                  f"pezzi {f['dichiarati']}")
            dati = foto.with_suffix(".json")
            if not dati.exists():
                continue
            veri = np.array(json.loads(dati.read_text())["angoli"])
            diagonale = np.hypot(*(veri[2] - veri[0]))
            tutti = [(f"proposta {k + 1}", q) for k, q in enumerate(proposte)]
            for nome, q in [*tutti, ("salvati", np.array(f["angoli"]))]:
                e = np.hypot(*(q - veri).T) / diagonale * 100
                print(f"   {nome}: errore medio {e.mean():.2f}% massimo {e.max():.2f}%  "
                      f"{np.round(e, 2).tolist()}")


# --- il controllo ------------------------------------------------------------------------------------

def rovina(da: Path, dove: Path, modo: str = "bilico", seme: int = 1) -> None:
    """Rovina di proposito un puzzle risolto, e convince il calcolo che vada bene così.

    `bilico`: quattro coppie scambiate e tre giuste, tutte quasi alla pari col loro rivale: i numeri dicono
    dove guardare ma non chi ha ragione. `nascoste`: due coppie e un giro a tre di cui il calcolo è convinto:
    stanno in mezzo ai dubbi giusti, e solo guardando ci si accorge.
    """
    shutil.rmtree(dove, ignore_errors=True)
    shutil.copytree(da, dove / "puzzle" / da.name)
    a = Archivio(dove)
    p, motore, rng = a.apri(da.name), Motore(a, lambda *x: None), np.random.default_rng(seme)
    c = motore.caldo(p)
    m, U = c.montato, c.U.astype(np.float32).copy()
    giusti, giro_giusto = m.pezzo.copy(), m.giro.copy()
    nome = [f"r{x // m.colonne + 1} c{x % m.colonne + 1}" for x in range(len(giusti))]
    sol = so.Solutore(m.righe, m.colonne, c.indizi.tipi, c.indizi.S, U)
    conti = strumenti.occhi(p, motore)
    dove_sta = np.full(sol.P, -1)
    dove_sta[m.pezzo[m.pezzo >= 0]] = np.nonzero(m.pezzo >= 0)[0]
    usate = set(np.nonzero(m.sicurezza == DUBBIO)[0].tolist())

    def gruppi(quanti: int, grandi: int):
        """Caselle lontane fra loro che si scambierebbero i pezzi col danno più piccolo."""
        for x in map(int, np.argsort(m.margine)):
            g = [x] if m.pezzo[x] >= 0 else []
            while 0 < len(g) < grandi:
                danno = conti.perdite(g[-1])
                danno[[m.pezzo[k] for k in g]] = np.inf
                y = int(dove_sta[danno.argmin()])
                if y < 0 or y in g:
                    break
                g.append(y)
            if len(g) == grandi and not set().union(*(sol._allarga([k], 2) for k in g)) & usate:
                usate.update(g)
                yield g
                quanti -= 1
                if not quanti:
                    return

    def scambia(g: list[int], quanto_convinto: float, davvero: bool) -> None:
        """Ognuna prende il pezzo della seguente. Il calcolo lo preferisce (o quasi) di `quanto_convinto`
        punti."""
        prima = sol.totale(m.pezzo, m.giro)
        pezzo, giro = m.pezzo.copy(), m.giro.copy()
        for k, x in enumerate(g):
            pezzo[x] = m.pezzo[g[(k + 1) % len(g)]]
            giro[x] = int(sol.costi_casella(x, m.pezzo, m.giro)[pezzo[x]].argmin())
        aiuto = (sol.totale(pezzo, giro) - prima + quanto_convinto) / len(g)
        for x in g:
            if modo == "bilico":        # il pezzo sbagliato sembra somigliare alla figura
                U[x, pezzo[x], giro[x]] -= aiuto
            else:       # quello giusto sembra non somigliare: un riflesso, un bollino sulla scatola
                U[x, m.pezzo[x]] += aiuto
        if davvero:
            m.pezzo[:], m.giro[:] = pezzo, giro

    if modo == "bilico":
        tutti = list(gruppi(7, 2))
        rng.shuffle(tutti)
        sbagliati, incerti = tutti[:4], tutti[4:]
    else:
        sbagliati, incerti = [*gruppi(2, 2), *gruppi(1, 3)], []
    # quanto è convinto il calcolo: meno di un caso in bilico, o di più
    poco, tanto = ([k * strumenti.BILICO for k in v] for v in ((0.07, 0.6), (1.2, 1.9)))
    for g in incerti:
        scambia(g, -float(rng.uniform(*poco)), davvero=False)
    for g in sbagliati:
        scambia(g, float(rng.uniform(*(poco if modo == "bilico" else tanto))), davvero=True)
    sol = so.Solutore(m.righe, m.colonne, c.indizi.tipi, c.indizi.S, U)
    # quello che il calcolo da solo rimetterebbe a posto non serve a provare gli occhi
    nuovo = soluzione.rifai(c.indizi, U, soluzione.descrivi(
        sol, so.Soluzione(m.pezzo, m.giro, sol.totale(m.pezzo, m.giro)), m.angoli))
    motore._pubblica(p, c, nuovo, U, p.leggi_figura(), p.dati["figura"]["file"], True, lambda *x: None)
    motore.chiudi()
    sbagliate = np.nonzero(nuovo.pezzo != giusti)[0].tolist()
    with open(dove / "verita.pkl", "wb") as f:
        pickle.dump({"giusti": giusti, "giri": giro_giusto, "sbagliate": sbagliate}, f)
    print("scambiate:", [[nome[x] for x in g] for g in sbagliati])
    print("giuste ma incerte:", [[nome[x] for x in g] for g in incerti])
    print("delle scambiate, sicurezza e margine:",
          [(nome[x], int(nuovo.sicurezza[x]), round(float(nuovo.margine[x]), 1)) for x in sbagliate])
    print("dubbi e probabili:", int((nuovo.sicurezza < SICURO).sum()))


def _misura(p: Prova, verita: dict, prima: np.ndarray, durata: float) -> None:
    m = leggi_dati(p.puzzle.file("montato.pkl"))
    giusti, sbagliate = verita["giusti"], verita["sbagliate"]
    nome = [f"r{x // m.colonne + 1} c{x % m.colonne + 1}" for x in range(len(giusti))]
    ora = m.pezzo == giusti
    o = strumenti.occhio(p.puzzle.copia())
    visti = {int(c): v[0] for c, v in o["visti"].items()}
    print(f"== {durata:.0f} s, {len(p.chiamate)} chiamate: aggiustate {sum(ora[x] for x in sbagliate)} su "
          f"{len(sbagliate)}, rotte {int(((prima == giusti) & ~ora).sum())}, "
          f"sbagliate in tutto {int((~ora).sum())}")
    print(f"   decise {len(visti)}: giuste {sum(giusti[c] == q for c, q in visti.items())}, sbagliate "
          f"{[(nome[c], q + 1) for c, q in visti.items() if giusti[c] != q]}; escluse {len(o['esclusi'])}, "
          f"di cui a torto {[(nome[c], q + 1) for c, q in o['esclusi'] if giusti[c] == q]}")
    print(f"   ancora sbagliate: {[(nome[x], int(m.sicurezza[x])) for x in np.nonzero(~ora)[0]]}")
    voci = ("vuote", "dubbi", "probabili", "sicuri")
    conta = {k: int((m.sicurezza == v).sum()) for v, k in enumerate(voci)}
    print(f"   adesso {conta}")


def _puzzle_in(cartella: Path) -> Path:
    return next((cartella / "puzzle").iterdir()) if (cartella / "puzzle").exists() else cartella


def controllo(cartella: Path, ferma: bool = False) -> None:
    dentro = _puzzle_in(cartella)
    with open(cartella / "verita.pkl", "rb") as f:
        verita = pickle.load(f)
    with Prova(dentro, DIARI / f"controllo-{time.strftime('%H%M%S')}") as p:
        prima = leggi_dati(p.puzzle.file("montato.pkl")).pezzo
        _misura(p, verita, prima, p.lancia("controllo", ferma=ferma))


def chat(cartella: Path, domande: list[str]) -> None:
    with Prova(_puzzle_in(cartella), DIARI / "chat") as p:
        for d in domande:
            print(f"\n>>> {d}")
            print(f"== {p.lancia('chat', d):.0f} s, montaggio {p.puzzle.dati['montaggio']}")


def main() -> None:
    logging.basicConfig(format="%(message)s")
    logging.getLogger("incastro.aiutante").setLevel(logging.INFO)       # turni, secondi e token di ogni volta
    cosa, resto = sys.argv[1], sys.argv[2:]
    if cosa == "scatola":
        scatola(resto)
    elif cosa == "rovina":
        rovina(Path(resto[0]), Path(resto[1]), *resto[2:3])
    elif cosa == "controllo":
        controllo(Path(resto[0]))
    elif cosa == "chat":
        chat(Path(resto[0]), resto[1:])
    elif cosa == "ferma":
        controllo(Path(resto[0]), ferma=True)


if __name__ == "__main__":
    main()

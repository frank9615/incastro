"""Il server: ogni rotta del contratto, chi può entrare, gli errori detti bene, le notizie in diretta, il telefono."""

from __future__ import annotations

import errno
import gzip
import http.client
import io
import json
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import httpx
import numpy as np
import pytest
from PIL import Image
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from incastro import difese, disegni, esempio, eventi, riconosci, server, stampa
from incastro.motore import NonPronto
from incastro.progetto import Puzzle, butta

from .attrezzi import aspetta, immagine
from .recita import A_FOTO, CASELLA, COLONNE, ORLO, colore

QUI, TELEFONO = "127.0.0.1", "127.0.0.2"
STATO = {"versione", "nuova", "puzzle", "claude", "rete", "impostazioni", "telefoni", "esempio"}
SCHEDA = {"id", "nome", "aggiornato", "figura", "pezzi", "fatti", "totale", "fase"}
PUZZLE = {"id", "nome", "creato", "aggiornato", "figura", "foto", "raccolta", "soluzione", "montaggio", "claude", "lavoro"}
FIGURA = {"url", "larghezza", "altezza", "angoli", "da", "dichiarati", "titolo", "marca", "righe", "colonne"}
FOTO = {"id", "nome", "larghezza", "altezza", "stato", "pezzi", "tagliati", "lato", "nitidezza", "avviso", "mini", "url"}
RACCOLTA = {"stato", "pezzi", "bordo", "gruppi", "avvisi", "larghezza", "altezza", "casella", "versione", "errore"}
SOLUZIONE = {"stato", "righe", "colonne", "messi", "sicuri", "probabili", "dubbi", "vuote", "avanzati", "angoli",
             "figura_riconosciuta", "versione", "errore"}
MONTAGGIO = {"ordine", "messi", "saltati", "prossima", "seguenti", "fatti", "totale"}
RETE = {"acceso", "indirizzo", "telefono", "qr", "avviso"}


class AiutanteFinto:
    """Al posto di quello vero: segna chi lo chiama e per che cosa."""

    def __init__(self, archivio, motore, evento):
        self.chiamate, self.evento = [], evento
        self.indirizzo_mcp = self.chiave = ""
        self.da_solo, self.no = None, None

    def stato(self) -> dict:
        return {"trovato": True, "versione": "2.1.300", "accesso": True, "piano": "abbonamento Max", "errore": None,
                "comando": f"claude mcp add incastro {self.indirizzo_mcp} --header {self.chiave}"}

    def chiedi(self, puzzle, compito, testo=""):
        if self.no:
            raise NonPronto(self.no)
        self.chiamate.append(("chiedi", puzzle.id, compito, testo))

    def ferma(self, puzzle):
        self.chiamate.append(("ferma", puzzle.id))

    def figura_cambiata(self, puzzle):
        self.chiamate.append(("figura", puzzle.id))

    def lavoro_finito(self, puzzle, tipo):
        self.chiamate.append(("finito", puzzle.id, tipo))

    def chiudi(self):
        self.chiamate.append(("chiudi",))


@pytest.fixture
def app(tmp_path, passi, monkeypatch):
    monkeypatch.setattr(server, "CALMA", 0.05)
    monkeypatch.setattr(eventi, "RITORNO", 0.3)
    return server.crea(tmp_path / "casa", indirizzo_rete=TELEFONO, aiutante=AiutanteFinto)


@pytest.fixture
def s(app) -> server.Servizio:
    return app.state.servizio


@pytest.fixture
def senza(app):
    """Chi arriva da questo computer ma la chiave non ce l'ha."""
    with TestClient(app, base_url=f"http://{QUI}:8377", client=(QUI, 50000), follow_redirects=False) as c:
        yield c


@pytest.fixture
def c(senza, s) -> TestClient:
    senza.headers["X-Chiave"] = s.chiave
    return senza


def nuovo(c, nome: str = "Il cervo") -> str:
    """Un puzzle: il pezzo di indirizzo che lo riguarda."""
    return f"/api/puzzle/{c.post('/api/puzzle', json={'nome': nome}).json()['id']}"


def errore(r, stato: int) -> str:
    """La frase di una risposta andata male: c'è sempre, ed è una frase."""
    che = f"{r.request.method} {r.request.url}: {r.status_code} {r.text[:300]}"
    assert r.status_code == stato, che
    frase = r.json()["errore"]
    assert frase[0].isupper() and frase[-1] in ".!?)", che
    assert "Traceback" not in r.text and "Error" not in r.text
    return frase


def tranquillo(c, s, p: str) -> dict:
    """Aspetta che i lavori finiscano; restituisce il puzzle come lo vede la pagina."""
    vero = s.archivio.apri(p.rpartition("/")[2])
    aspetta(lambda: not s.motore.occupato(vero), 20, "lavori in corso")
    return c.get(p).json()


@pytest.fixture
def risolto(c, s) -> str:
    """Venti pezzi da due foto, quattro righe per cinque colonne: ogni pezzo sta nella casella col suo numero."""
    p = nuovo(c)
    c.post(p + "/figura", content=immagine(200, 160))
    for k in range(2):
        c.post(p + "/foto", content=immagine(), headers={"X-Nome": f"foto {k}.jpg"})
    c.post(p + "/risolvi")
    assert tranquillo(c, s, p)["soluzione"]["stato"] == "pronta"
    return p


# --- il giro di chi usa l'app ----------------------------------------------------------------------

def test_dal_puzzle_nuovo_a_quello_finito(c, s):
    def scheda() -> dict:
        d = c.get("/api/stato").json()
        assert set(d) == STATO and set(d["rete"]) == RETE
        assert set(d["puzzle"][0]) == SCHEDA
        return d["puzzle"][0]

    d = c.post("/api/puzzle", json={"nome": "  Il cervo\n magico  "}).json()
    p = f"/api/puzzle/{d['id']}"
    assert set(d) == PUZZLE and set(d["montaggio"]) == MONTAGGIO
    assert (d["nome"], d["figura"], d["foto"], d["raccolta"], d["soluzione"]) == ("Il cervo magico", None, [], None, None)
    assert d["claude"] == {"stato": "fermo", "compito": None, "messaggi": []}
    assert scheda()["fase"] == "figura"

    d = c.post(p + "/figura", content=immagine(200, 160)).json()
    assert set(d["figura"]) == FIGURA and d["figura"]["da"] == "prova"
    assert (d["figura"]["larghezza"], d["figura"]["altezza"]) == (200, 160)
    assert scheda()["fase"] == "foto"

    r = c.post(p + "/foto", content=immagine(), headers={"X-Nome": quote("già sul tavolo.jpg")}).json()
    assert set(r) == {"foto"} and set(r["foto"]) == FOTO and r["foto"]["nome"] == "già sul tavolo.jpg"
    c.post(p + "/foto", content=immagine())
    d = tranquillo(c, s, p)
    assert [(f["stato"], f["pezzi"]) for f in d["foto"]] == [("pronta", A_FOTO)] * 2
    assert set(d["raccolta"]) == RACCOLTA and d["raccolta"]["pezzi"] == 2 * A_FOTO
    assert scheda() | {"aggiornato": 0, "figura": 0} == {
        "id": d["id"], "nome": "Il cervo magico", "aggiornato": 0, "figura": 0, "pezzi": 2 * A_FOTO, "fatti": 0, "totale": 0,
        "fase": "soluzione"}

    assert c.post(p + "/risolvi", json={}).json()["soluzione"]["stato"] in ("in corso", "pronta")
    d = tranquillo(c, s, p)
    assert set(d["soluzione"]) == SOLUZIONE
    assert [d["soluzione"][k] for k in ("righe", "colonne", "messi", "sicuri", "probabili", "dubbi", "vuote")] == [4, 5, 20, 18, 1, 1, 0]
    assert scheda()["fase"] == "montaggio"
    m = d["montaggio"]
    assert (m["ordine"], m["prossima"], len(m["seguenti"]), m["totale"]) == ("bordo", 0, server.SEGUENTI, 20)

    d = c.post(p + "/montaggio", json={"azione": "messo", "caselle": list(range(20))}).json()["puzzle"]
    assert (d["montaggio"]["prossima"], d["montaggio"]["seguenti"], d["montaggio"]["fatti"]) == (None, [], 20)
    assert scheda()["fase"] == "finito"

    assert c.patch(p, json={"nome": "Finito!"}).json()["nome"] == scheda()["nome"] == "Finito!"
    assert c.delete(p).json() == {"ok": True}
    assert c.get("/api/stato").json()["puzzle"] == []
    assert errore(c.get(p), 404) == "Questo puzzle non c'è più."


def test_quello_che_la_pagina_non_deve_sapere_resta_nel_server(c, risolto):
    testo = c.get(risolto).text + c.get("/api/stato").text
    assert not [k for k in ("fissi", "vietati", "figura-", ".pkl", "occhio", "casa") if k in testo]


def test_i_lavori_in_corso_si_vedono_e_si_fermano(c, s, passi):
    p = nuovo(c)
    c.post(p + "/figura", content=immagine(200, 160))
    via = passi.tieni("tavolo")
    c.post(p + "/foto", content=immagine())
    passi.aspetta("tavolo")
    lavoro = aspetta(lambda: (c.get(p).json()["lavoro"] or {}).get("testo") and c.get(p).json()["lavoro"])
    assert set(lavoro) == {"tipo", "testo", "quota", "iniziato"}
    assert lavoro["tipo"] == "raccolta" and 0 <= lavoro["quota"] <= 1
    c.post(p + "/ferma")
    d = tranquillo(c, s, p)
    via.set()
    assert d["lavoro"] is None and d["raccolta"]["stato"] == "fermato"


# --- chi può entrare ---------------------------------------------------------------------------------

def rotte(app) -> list[tuple[str, str]]:
    finti = {"id": "abcd1234", "foto": "f1.jpg", "numero:int": "1", "strato": "tavolo", "livello:int": "0",
             "tessera": "0_0.jpg", "percorso:path": "nucleo.js"}
    fuori = [(m, re.sub(r"\{([\w:]+)\}", lambda x: finti[x[1]], r.path)) for r in app.routes for m in sorted(r.methods - {"HEAD"})]
    assert len(fuori) > 35
    return fuori


def test_senza_chiave_non_risponde_nessuna_rotta(app, senza):
    for metodo, percorso in rotte(app):
        r = senza.request(metodo, percorso)
        assert r.status_code == 401, (metodo, percorso)
        assert "Chiudi" in r.text or "Chiave sbagliata" in r.text


def test_senza_chiave_la_pagina_dice_che_cosa_fare(senza):
    r = senza.get("/", headers={"Accept": "text/html"})
    assert r.status_code == 401 and r.headers["content-type"].startswith("text/html")
    assert "apri Incastro dal suo programma" in r.text


def test_una_chiave_sbagliata_non_apre(s, senza):
    for come in ({"headers": {"X-Chiave": "indovino"}}, {"headers": {"X-Chiave": ""}}, {"headers": {"X-Chiave": "è".encode()}},
                 {"headers": {"Cookie": "incastro=indovino"}}, {"headers": {"Cookie": "incastro="}},
                 {"headers": {"Cookie": f"altro={s.chiave}"}}, {"params": {"k": "indovino"}}, {"params": {"k": ""}},
                 {"params": {"chiave": s.chiave}}, {"headers": {"X-Chiave": s.chiave[:-1]}}):
        assert errore(senza.get("/api/stato", **come), 401) == difese.SENZA_CHIAVE, come
        r = senza.get("/", **come)
        assert r.status_code == 401 and "set-cookie" not in r.headers, come


def test_ogni_modo_di_portare_la_chiave(s, senza):
    assert senza.get("/api/stato", headers={"X-Chiave": s.chiave}).status_code == 200
    assert senza.get("/api/stato", params={"k": s.chiave}).status_code == 200
    # due copie di Incastro su porte diverse si dividono il biscotto: basta che uno dei due sia giusto
    assert senza.get("/api/stato", headers={"Cookie": f"incastro=altra; incastro={s.chiave}"}).status_code == 200


def test_la_prima_apertura_mette_il_biscotto_e_toglie_la_chiave_dall_indirizzo(s, senza):
    for pagina in ("/", "/t"):
        senza.cookies.clear()
        r = senza.get(pagina, params={"k": s.chiave, "da": "qr & co"})
        assert r.status_code == 303 and r.headers["location"] == f"{pagina}?da=qr+%26+co"
        biscotto = r.headers["set-cookie"].lower()
        assert "httponly" in biscotto and "samesite=lax" in biscotto
        r = senza.get(pagina)       # il biscotto adesso c'è
        assert r.status_code == 200 and "<html" in r.text
        # un vecchio segnalibro con la chiave di prima non chiude fuori chi è già dentro, e non gli cambia il biscotto
        r = senza.get(pagina, params={"k": "vecchia"})
        assert r.status_code == 303 and "set-cookie" not in r.headers


def test_un_sito_che_finge_di_essere_questo_computer_resta_fuori(c):
    for ospite in ("incastro.example", "127.0.0.1.example.com:8377", "192.168.1.5:8377", "127.0.0.2:8377", ""):
        assert "Indirizzo sconosciuto" in errore(c.get("/api/stato", headers={"Host": ospite}), 403)
        assert c.get("/", headers={"Host": ospite}).status_code == 403
    for ospite in ("127.0.0.1:8377", "localhost:8377", "LocalHost"):
        assert c.get("/api/stato", headers={"Host": ospite}).status_code == 200


@pytest.mark.parametrize("origine", ["https://example.com", "null", "http://127.0.0.1:9999", "https://127.0.0.1:8377"])
def test_un_altro_sito_non_comanda_anche_se_il_browser_ha_il_biscotto(app, s, senza, origine):
    h = {"Cookie": f"incastro={s.chiave}", "Origin": origine}
    for metodo, percorso in rotte(app):
        if metodo != "GET":
            assert "altro sito" in errore(senza.request(metodo, percorso, headers=h), 403), (metodo, percorso)
    assert senza.get("/api/stato", headers=h).json()["puzzle"] == []


def test_dalla_propria_pagina_si_comanda(c):
    assert c.post("/api/puzzle", json={}, headers={"Origin": f"http://{QUI}:8377"}).status_code == 200


def test_le_intestazioni_di_sicurezza_ci_sono_sempre(c, s, senza):
    risposte = [c.get("/api/stato"), c.get("/"), c.get("/web/nucleo.js"), c.get("/niente"), c.put("/api/stato"),
                c.get("/", params={"k": s.chiave}), c.get("/", headers={"Host": "example.com"})]
    del senza.headers["X-Chiave"]
    senza.cookies.clear()
    risposte.append(senza.get("/"))
    assert [r.status_code for r in risposte] == [200, 200, 200, 404, 405, 303, 403, 401]
    for r in risposte:
        regole = dict(x.strip().split(" ", 1) for x in r.headers["content-security-policy"].split(";"))
        assert regole["default-src"] == "'self'" and regole["frame-ancestors"] == regole["object-src"] == "'none'"
        assert "script-src" not in regole       # vale default-src: niente programmi scritti dentro la pagina
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "same-origin"
        assert "access-control-allow-origin" not in r.headers


def test_niente_websocket(c):
    with pytest.raises(WebSocketDisconnect) as e, c.websocket_connect("/api/eventi"):
        pass
    assert e.value.code == 1008


def test_gli_strumenti_di_claude_hanno_una_chiave_tutta_loro(c, s):
    def chiama(chiave, dove="/mcp", **altro):
        return c.post(dove, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                      headers={"Authorization": f"Bearer {chiave}"} | altro)

    p = nuovo(c)
    assert {t["name"] for t in chiama(s.chiave_mcp).json()["result"]["tools"]} >= {"stato", "metti", "vieta", "ricalcola"}
    assert chiama(s.chiave_mcp, f"/mcp/{p.rpartition('/')[2]}").status_code == 200
    assert errore(chiama(s.chiave_mcp, "/mcp/nonesiste"), 404) == "Questo puzzle non c'è più."
    for no in (s.chiave, "", s.chiave_mcp + "x"):
        errore(chiama(no), 401)
    assert errore(c.post("/mcp", json={}, headers={"Authorization": f"Basic {s.chiave_mcp}"}), 401)
    # e quella degli strumenti non apre la pagina
    assert c.get("/api/stato", headers={"X-Chiave": s.chiave_mcp}).status_code == 401
    assert s.chiave not in (s.chiave_mcp, "") and len(s.chiave) >= 20


def test_gli_strumenti_rispondono_solo_a_questo_computer(app, s):
    h = {"Authorization": f"Bearer {s.chiave_mcp}"}
    s.telefono.indirizzo = TELEFONO
    for porta, chi in ((TELEFONO, "192.168.1.7"), (TELEFONO, QUI), (QUI, "192.168.1.7")):
        fuori = TestClient(app, base_url=f"http://{porta}:8377", client=(chi, 50000))
        assert "solo a questo computer" in errore(fuori.post("/mcp", json={}, headers=h), 403)
    s.telefono.indirizzo = None


# --- indirizzi strani --------------------------------------------------------------------------------

DA_NESSUNA_PARTE = [
    "/web/%2e%2e/server.py", "/web/..%2fserver.py", "/web/%2e%2e%5cserver.py", "/web/fasi/%2e%2e/%2e%2e/server.py",
    "/web/C:%5cWindows%5cwin.ini", "/web//etc/passwd", "/web/%5c%5cserver%5cdisco", "/web/nucleo.js%00", "/web/nucleo.js%0a",
    "/web/", "/web/fasi", "/web/fasi/", "/web/nucleo.js/", "/web/.nascosto", "/web/non-c-e.js", "/web/nucleo.js:flusso",
    "/api/puzzle/%2e%2e", "/api/puzzle/%2e", "/api/puzzle/C:", "/api/puzzle/..%5c..", "/api/puzzle/abcd1234", "/api/puzzle/",
    "/api/stato/", "/api", "/index.html", "/favicon.ico"]
NEL_PUZZLE = [
    "/foto/%2e%2e%2fpuzzle.json", "/foto/..%5cpuzzle.json", "/foto/puzzle.json", "/foto/f9.jpg", "/foto/f9.mini.jpg",
    "/tavolo/0/%2e%2e%2f%2e%2e%2fpuzzle.json", "/tavolo/0/..%5c..%5cpuzzle.json", "/tavolo/0/0_0.png", "/tavolo/0/99_0.jpg",
    "/tavolo/0/0_0.jpg.bak", "/tavolo/9/0_0.jpg", "/tavolo/-1/0_0.jpg", "/tavolo/x/0_0.jpg", "/foto/0/0_0.jpg",
    "/%2e%2e/0/0_0.jpg", "/tavolo/0/٣_0.jpg", "/puzzle.json", "/raccolta.pkl", "/pezzo/0.png", "/pezzo/21.png", "/pezzo/-1.png",
    "/pezzo/uno.png"]


def test_dove_non_c_e_niente_si_dice(c, risolto):
    for percorso in DA_NESSUNA_PARTE + [risolto + x for x in NEL_PUZZLE]:
        r = c.get(percorso)
        errore(r, 404)
        assert "import" not in r.text


def test_il_modo_sbagliato_di_chiedere(c):
    p = nuovo(c)
    for metodo, percorso in (("PUT", "/api/stato"), ("GET", "/api/puzzle"), ("POST", p), ("DELETE", p + "/figura"),
                             ("GET", p + "/risolvi"), ("POST", "/"), ("GET", p + "/montaggio")):
        r = c.request(metodo, percorso)
        assert errore(r, 405) == "Questa richiesta non si può fare così."
        assert metodo not in r.headers["allow"]


# --- corpi sbagliati ---------------------------------------------------------------------------------

def test_un_corpo_che_non_si_capisce(c):
    p = nuovo(c)
    for corpo in (b"{", b"[1]", b"null", b'"ciao"', b"\xff\xfe\x00", b"[" * 50_000, b'{"nome": "a"} x'):
        for metodo, percorso in (("POST", "/api/puzzle"), ("PATCH", p), ("PUT", p + "/figura"), ("POST", p + "/montaggio"),
                                 ("POST", p + "/claude"), ("POST", "/api/impostazioni"), ("POST", "/api/telefono")):
            assert errore(c.request(metodo, percorso, content=corpo), 400) == "Non capisco questa richiesta."
    assert len(c.get("/api/stato").json()["puzzle"]) == 1


def test_un_corpo_enorme_si_rifiuta_senza_leggerlo_tutto(c, monkeypatch):
    monkeypatch.setattr(server, "CORPO_MASSIMO", 1000)
    letti = []

    def corpo():
        for k in range(100):
            letti.append(k)
            yield b" " * 500

    assert "troppo grande" in errore(c.post("/api/puzzle", content=corpo()), 413)


# --- impostazioni --------------------------------------------------------------------------------------

def test_le_impostazioni_e_le_chiavi_restano(tmp_path, c, s):
    assert s.aiutante.da_solo is True and s.aiutante.chiave == s.chiave_mcp
    d = c.post("/api/impostazioni", json={"claude_da_solo": False}).json()
    assert d["impostazioni"] == {"claude_da_solo": False, "avvisa_versioni": True} and s.aiutante.da_solo is False
    dopo = server.crea(tmp_path / "casa", aiutante=AiutanteFinto).state.servizio
    assert (dopo.chiave, dopo.chiave_mcp, dopo.aiutante.da_solo) == (s.chiave, s.chiave_mcp, False)


def test_impostazioni_che_non_esistono(c, s):
    for corpo in ({}, {"claude_da_solo": "no"}, {"claude_da_solo": 0}, {"claude_da_solo": None}, {"altro": True}, {"chiave": "x"},
                  {"claude_da_solo": False, "chiave": "x"}, {"versione_saltata": 2}, {"versione_saltata": "<b>1.0</b>"}):
        errore(c.post("/api/impostazioni", json=corpo), 400)
    assert s.aiutante.da_solo is True and s._impostazioni["claude_da_solo"] is True


@pytest.mark.parametrize("rotto", ["", "{", "[]", "null", '{"chiave": ', '{"chiave": 3, "versione_uscita": null, "versione_chiesta": "ieri"}'])
def test_un_file_di_impostazioni_rovinato_non_impedisce_di_partire(tmp_path, rotto):
    (tmp_path / "impostazioni.json").write_text(rotto, encoding="utf-8")
    s = server.crea(tmp_path, aiutante=AiutanteFinto).state.servizio
    assert len(s.chiave) >= 20 and s.chiave != s.chiave_mcp
    assert json.loads((tmp_path / "impostazioni.json").read_text(encoding="utf-8"))["chiave"] == s.chiave


def test_la_finestra_si_porta_avanti_solo_se_c_e(c, s):
    assert c.post("/api/finestra").json() == {"finestra": False}
    s.finestra = lambda: True
    assert c.post("/api/finestra").json() == {"finestra": True}
    s.finestra = lambda: False
    assert "si sta chiudendo" in errore(c.post("/api/finestra"), 409)


# --- puzzle -------------------------------------------------------------------------------------------

def test_i_nomi_si_ripuliscono(c):
    for scritto, diventa in ((None, "Puzzle nuovo"), ("", "Puzzle nuovo"), ("   ", "Puzzle nuovo"), (7, "Puzzle nuovo"),
                             (["a"], "Puzzle nuovo"), ("a\r\nb\tc\x00\u200bd", "a b c d"), ("x" * 300, "x" * 80),
                             ("<b>CON</b> \"è\" 🧩", "<b>CON</b> \"è\" 🧩")):
        d = c.post("/api/puzzle", json={"nome": scritto}).json()
        assert d["nome"] == diventa == c.get(f"/api/puzzle/{d['id']}").json()["nome"]


def test_un_puzzle_senza_nome_non_resta_senza_nome(c):
    p = nuovo(c)
    for corpo in ({}, {"nome": ""}, {"nome": " \n "}, {"nome": 3}, {"nome": None}):
        assert "nome" in errore(c.patch(p, json=corpo), 400)
    assert c.get(p).json()["nome"] == "Il cervo"


def test_eliminare_ferma_tutto_e_libera_il_disco(c, s, passi):
    p = nuovo(c)
    ident = p.rpartition("/")[2]
    cartella = s.archivio.apri(ident).cartella
    c.post(p + "/figura", content=immagine(200, 160))
    passi.tieni("tavolo")
    c.post(p + "/foto", content=immagine())
    passi.aspetta("tavolo")
    assert c.delete(p).json() == {"ok": True}
    assert not cartella.exists() and ident not in s.motore.lavori
    assert ("ferma", ident) in s.aiutante.chiamate
    for metodo, coda in (("GET", ""), ("DELETE", ""), ("POST", "/risolvi"), ("GET", "/figura.jpg"), ("POST", "/foto")):
        assert errore(c.request(metodo, p + coda), 404) == "Questo puzzle non c'è più."


def test_se_un_file_e_ancora_aperto_il_puzzle_non_sparisce_a_meta(c, s, monkeypatch):
    p = nuovo(c)

    def no(ident):
        raise PermissionError("Un altro programma sta usando i file di questo puzzle: chiudilo e riprova.")
    monkeypatch.setattr(s.archivio, "elimina", no)
    assert "altro programma" in errore(c.delete(p), 409)
    assert c.get(p).status_code == 200


def test_il_puzzle_di_esempio(c, s, tmp_path, monkeypatch):
    dove = tmp_path / "esempio"
    monkeypatch.setattr(esempio, "CARTELLA", dove)
    assert c.get("/api/stato").json()["esempio"] is False
    errore(c.post("/api/esempio"), 404)
    dove.mkdir()
    (dove / "esempio.json").write_text(json.dumps({"nome": "Il porto", "pezzi": 20}), encoding="utf-8")
    for nome in ("figura.jpg", "foto_01.jpg", "foto_02.jpg"):
        (dove / nome).write_bytes(immagine(200, 160))
    assert c.get("/api/stato").json()["esempio"] is True
    d = c.post("/api/esempio", json={}).json()
    assert (d["nome"], d["figura"]["dichiarati"], len(d["foto"])) == ("Il porto", 20, 2)
    assert d["figura"]["angoli"] == [[0, 0], [200, 0], [200, 160], [0, 160]]
    d = tranquillo(c, s, f"/api/puzzle/{d['id']}")      # le foto si guardano da sole
    assert d["raccolta"]["pezzi"] == 2 * A_FOTO


# --- figura --------------------------------------------------------------------------------------------

def test_la_figura_arriva_e_si_rivede(c, s):
    p = nuovo(c)
    errore(c.get(p + "/figura.jpg"), 404)
    errore(c.get(p + "/anteprima.jpg"), 404)
    f = c.post(p + "/figura", content=immagine(300, 200)).json()["figura"]
    r = c.get(f["url"])
    assert r.headers["content-type"] == "image/jpeg" and "immutable" in r.headers["cache-control"]
    assert Image.open(io.BytesIO(r.content)).size == (300, 200)
    assert s.aiutante.chiamate == [("figura", p.rpartition("/")[2])]        # Claude legge la scatola
    # una figura nuova ha un indirizzo nuovo: la pagina non mostra quella di prima
    assert c.post(p + "/figura", content=immagine(100, 200)).json()["figura"]["url"] != f["url"]


def test_un_file_che_non_e_un_immagine_lascia_tutto_com_era(c, s):
    p = nuovo(c)
    prima = c.post(p + "/figura", content=immagine(200, 160)).json()["figura"]
    for dati in (b"%PDF-1.7 non sono una foto", immagine()[:200], b"\x00" * 5000):
        errore(c.post(p + "/figura", content=dati), 415)
        errore(c.post(p + "/foto", content=dati), 415)
    assert "nessuna immagine" in errore(c.post(p + "/foto", content=b""), 400)
    d = c.get(p).json()
    assert d["figura"] == prima and d["foto"] == []
    assert not list(s.arrivi.iterdir())


def test_un_immagine_troppo_grande_non_riempie_il_disco(c, s, monkeypatch):
    p = nuovo(c)
    monkeypatch.setattr(server, "IMMAGINE_MASSIMA", 1)
    assert "al massimo 1 MB" in errore(c.post(p + "/foto", content=b"x" * 1_100_000), 413)
    # chi non dice quanto è grande si scopre mentre arriva
    pesi = []

    def a_pezzi():
        for _ in range(20):
            yield b"x" * 100_000
            pesi.append(sum(f.stat().st_size for f in s.arrivi.iterdir()))

    assert "al massimo 1 MB" in errore(c.post(p + "/figura", content=a_pezzi()), 413)
    assert not list(s.arrivi.iterdir()) and max(pesi, default=0) <= 1_100_000


DRITTI = [[10, 10], [190, 12], [185, 150], [8, 148]]


def test_gli_angoli_messi_a_mano(c):
    p = nuovo(c)
    assert "Manca la figura" in errore(c.put(p + "/figura", json={"angoli": DRITTI}), 409)
    c.post(p + "/figura", content=immagine(200, 160))
    f = c.put(p + "/figura", json={"angoli": DRITTI, "dichiarati": 1000, "righe": 28, "colonne": 36, "file": "altro.jpg"}).json()["figura"]
    assert (f["angoli"], f["da"], f["dichiarati"], f["righe"], f["colonne"]) == (DRITTI, "mano", 1000, 28, 36)
    assert c.get(f["url"]).status_code == 200       # il resto non si cambia da fuori
    f = c.put(p + "/figura", json={"dichiarati": None, "righe": None, "colonne": None}).json()["figura"]
    assert (f["angoli"], f["dichiarati"], f["righe"]) == (DRITTI, None, None)


def test_misure_della_figura_impossibili(c):
    p = nuovo(c)
    prima = c.post(p + "/figura", content=immagine(200, 160)).json()["figura"]
    for corpo in (
            {"angoli": DRITTI[:3]}, {"angoli": DRITTI + [[0, 0]]}, {"angoli": None}, {"angoli": "quattro"}, {"angoli": [1, 2, 3, 4]},
            {"angoli": [DRITTI[0], DRITTI[2], DRITTI[1], DRITTI[3]]},       # incrociati
            {"angoli": DRITTI[::-1]},                                       # al contrario: la figura verrebbe allo specchio
            {"angoli": [[5, 5]] * 4}, {"angoli": [[10, 10], [190, 12], [40, 40], [8, 148]]},        # con una rientranza
            {"angoli": [[10, 10], [190, 12], [185, 1e9], [8, 148]]}, {"angoli": [[10, 10], ["a", 12], [185, 150], [8, 148]]},
            {"dichiarati": 3}, {"dichiarati": 100_000}, {"dichiarati": 1000.5}, {"dichiarati": True}, {"dichiarati": "1000"},
            {"righe": 28}, {"righe": 28, "colonne": None}, {"righe": 1, "colonne": 36}, {"righe": 28, "colonne": 201}):
        errore(c.put(p + "/figura", json=corpo), 400)
    # numeri che JSON non avrebbe, ma che Python legge
    for corpo in ('{"angoli": [[NaN, 10], [190, 12], [185, 150], [8, 148]]}', '{"dichiarati": NaN}', '{"dichiarati": 1e400}',
                  '{"angoli": [[1, 1], [190, 12], [185, Infinity], [8, 148]]}'):
        errore(c.put(p + "/figura", content=corpo), 400)
    assert c.get(p).json()["figura"] == prima


def test_l_anteprima_mostra_a_che_punto_si_e(c, risolto):
    def scheda():
        return c.get("/api/stato").json()["puzzle"][0]["figura"]

    def colori(indirizzo) -> np.ndarray:
        """Il centro di ogni casella nell'anteprima: colonne x righe caselle quadrate."""
        im = np.asarray(Image.open(io.BytesIO(c.get(indirizzo).content)).convert("RGB")).astype(int)
        q = im.shape[1] / COLONNE
        return np.array([im[int((r + .5) * q), int((k + .5) * q)] for r in range(4) for k in range(COLONNE)])

    vuoto = scheda()
    prima = colori(vuoto)
    c.post(risolto + "/montaggio", json={"azione": "messo", "casella": 7})
    assert scheda() != vuoto            # indirizzo nuovo, se no la pagina mostrerebbe quella che ha in memoria
    dopo = colori(scheda())
    veri = np.array([colore(k)[::-1] for k in range(20)])
    assert np.abs(dopo[7] - veri[7]).max() < 25
    altre = np.arange(20) != 7
    assert np.abs(dopo[altre] - prima[altre]).max() < 12
    assert np.abs(prima - veri).max(1).min() > 15       # finché non sono messi, nessuno è a colori pieni


# --- foto ------------------------------------------------------------------------------------------------

def test_foto_miniatura_e_contorni(c, s):
    p = nuovo(c)
    foto = c.post(p + "/foto", content=immagine(1600, 1200)).json()["foto"]
    assert foto["nome"] == "Foto"
    tranquillo(c, s, p)
    grande, mini = c.get(foto["url"]), c.get(foto["mini"])
    assert Image.open(io.BytesIO(grande.content)).size == (1600, 1200)
    assert Image.open(io.BytesIO(mini.content)).size == (640, 480)
    assert "immutable" in grande.headers["cache-control"]
    d = c.get(foto["url"].replace(".jpg", ".json")).json()
    assert (d["larghezza"], d["altezza"], len(d["pezzi"])) == (1600, 1200, A_FOTO)
    assert set(d["pezzi"][0]) == {"p", "tagliato", "attaccato"} and all(isinstance(x, int) for x in d["pezzi"][0]["p"])


def test_i_contorni_di_una_foto_non_ancora_guardata_sono_vuoti(c, passi):
    p = nuovo(c)
    via = passi.tieni("foto")
    foto = c.post(p + "/foto", content=immagine()).json()["foto"]
    assert c.get(foto["url"].replace(".jpg", ".json")).json()["pezzi"] == []
    via.set()


def test_tante_foto_insieme_ci_sono_tutte(c, s):
    p = nuovo(c)
    with ThreadPoolExecutor(6) as mani:
        nomi = list(mani.map(lambda k: c.post(p + "/foto", content=immagine(60 + k, 40), headers={"X-Nome": f"{k}.jpg"})
                             .json()["foto"]["nome"], range(9)))
    assert nomi == [f"{k}.jpg" for k in range(9)]
    d = tranquillo(c, s, p)
    assert len({f["id"] for f in d["foto"]}) == 9 and {f["nome"] for f in d["foto"]} == set(nomi)
    assert all(int(f["nome"][0]) == f["larghezza"] - 60 for f in d["foto"])
    assert d["raccolta"]["pezzi"] == 9 * A_FOTO


def test_togliere_una_foto(c, s, passi):
    p = nuovo(c)
    a = c.post(p + "/foto", content=immagine(), headers={"X-Nome": "a"}).json()["foto"]
    c.post(p + "/foto", content=immagine(), headers={"X-Nome": "b"})
    tranquillo(c, s, p)
    assert [f["nome"] for f in c.delete(f"{p}/foto/{a['id']}").json()["foto"]] == ["b"]
    assert errore(c.get(a["url"]), 404) == errore(c.delete(f"{p}/foto/{a['id']}"), 404) == "Questa foto non c'è più."
    d = aspetta(lambda: (x := tranquillo(c, s, p))["raccolta"]["pezzi"] == A_FOTO and x)
    assert d["raccolta"]["stato"] == "pronta" and passi.di("tavolo")[-1] == ["b"]


def test_non_si_aggiungono_foto_all_infinito(c, monkeypatch):
    monkeypatch.setattr(server, "FOTO_MASSIME", 2)
    p = nuovo(c)
    stati = [c.post(p + "/foto", content=immagine()).status_code for _ in range(3)]
    assert stati == [200, 200, 409] and len(c.get(p).json()["foto"]) == 2


def test_a_montaggio_iniziato_le_foto_si_cambiano_solo_se_lo_si_conferma(c, s, risolto):
    foto = c.get(risolto).json()["foto"][0]
    c.post(risolto + "/montaggio", json={"azione": "messo", "caselle": [0, 1, 2]})
    for prova in (lambda **k: c.post(risolto + "/foto", content=immagine(), **k), lambda **k: c.delete(f"{risolto}/foto/{foto['id']}", **k)):
        r = prova()
        assert "3 pezzi" in errore(r, 409) and r.json()["conferma"] is True
        assert errore(prova(params={"conferma": "si"}), 409)
    d = c.get(risolto).json()
    assert len(d["foto"]) == 2 and d["montaggio"]["messi"] == [0, 1, 2]
    assert c.delete(f"{risolto}/foto/{foto['id']}", params={"conferma": "1"}).status_code == 200
    d = aspetta(lambda: (x := tranquillo(c, s, risolto))["raccolta"]["pezzi"] == A_FOTO and x)
    assert d["montaggio"]["messi"] == [] and d["soluzione"] is None


# --- soluzione, tavolo, puzzle finito ----------------------------------------------------------------------

def test_per_risolvere_servono_figura_e_foto(c):
    p = nuovo(c)
    assert "Manca la figura" in errore(c.post(p + "/risolvi"), 409)
    c.post(p + "/figura", content=immagine(200, 160))
    assert "Mancano le foto" in errore(c.post(p + "/risolvi"), 409)


def test_prima_della_soluzione_si_dice_che_cosa_manca(c):
    p = nuovo(c)
    assert "servono le foto" in errore(c.get(p + "/tavolo.json"), 404)
    assert "servono le foto" in errore(c.get(p + "/tavolo.jpg"), 404)
    assert "servono le foto" in errore(c.get(p + "/pezzo/1.png"), 404)
    assert "non è ancora risolto" in errore(c.get(p + "/montato.json"), 404)
    assert "non è ancora risolto" in errore(c.post(p + "/montaggio", json={"azione": "messo", "casella": 0}), 409)
    assert "quando il puzzle è risolto" in errore(c.get(p + "/mappa.pdf"), 409)


def test_le_scene_e_le_loro_tessere(c, risolto):
    tavolo, montato = (c.get(f"{risolto}/{n}.json").json() for n in ("tavolo", "montato"))
    assert [p["n"] for p in tavolo["pezzi"]] == list(range(1, 21))
    assert [k["n"] for k in montato["caselle"]] == list(range(1, 21)) and montato["avanzati"] == []
    for strato, scena in (("tavolo", tavolo), ("montato", montato), ("figura", montato)):
        for livello in range(scena["livelli"]):
            r = c.get(f"{risolto}/{strato}/{livello}/0_0.jpg", params={"v": "1"})
            assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
            assert Image.open(io.BytesIO(r.content)).size[0] == min(scena["tessera"], -(-scena["larghezza"] // 2 ** livello))
    # la casella 7 (seconda riga, terza colonna) ha il colore del suo pezzo, il numero 8
    im = Image.open(io.BytesIO(c.get(f"{risolto}/montato/0/0_0.jpg").content)).convert("RGB")
    x, y = montato["caselle"][7]["c"]
    assert (x, y) == (ORLO + int(2.5 * CASELLA), ORLO + int(1.5 * CASELLA))
    assert np.abs(np.array(im.getpixel((x, y))) - colore(7)[::-1]).max() < 12


def test_ogni_azione_del_montaggio(c, risolto):
    def fai(azione, **altro):
        r = c.post(risolto + "/montaggio", json={"azione": azione} | altro)
        assert r.status_code == 200 and set(r.json()) == {"puzzle", "cambiate"}
        return r.json()["puzzle"]["montaggio"], r.json()["cambiate"]

    m, cambiate = fai("messo", casella=0)
    assert (m["messi"], m["fatti"], m["prossima"], cambiate) == ([0], 1, 1, [])
    m, _ = fai("messo", caselle=[1, 2])
    assert m["messi"] == [0, 1, 2] and m["prossima"] == 3
    m, _ = fai("tolto", casella=1)
    assert m["messi"] == [0, 2] and m["prossima"] == 1
    m, _ = fai("salta", casella=1)
    assert m["saltati"] == [1] and m["prossima"] == 3
    m, _ = fai("ordine", modo="righe")
    assert m["ordine"] == "righe" and m["seguenti"][0] == 4
    m, cambiate = fai("non_entra", casella=3)
    assert 3 in cambiate and m["messi"] == [0, 2]
    numeri = [k["n"] for k in c.get(risolto + "/montato.json").json()["caselle"]]
    assert numeri[3] != 4 and sorted(numeri) == list(range(1, 21))
    m, _ = fai("azzera")
    assert (m["messi"], m["saltati"], m["prossima"], m["ordine"]) == ([], [], 0, "righe")


def test_un_azione_sbagliata_non_cambia_niente(c, risolto):
    prima = c.get(risolto).json()["montaggio"]
    for corpo, stato in (
            ({"azione": "messo"}, 409), ({"azione": "ordine", "modo": "a caso"}, 409), ({"azione": "messo", "casella": 20}, 409),
            ({"azione": "messo", "casella": -1}, 409), ({"azione": "messo", "casella": 10 ** 30}, 409),
            ({"azione": "messo", "caselle": [0, 99]}, 409), ({"azione": "messo", "casella": "0"}, 400),
            ({"azione": "messo", "casella": True}, 400), ({"azione": "messo", "casella": 1.5}, 400),
            ({"azione": "messo", "caselle": 3}, 400), ({"azione": "messo", "caselle": [0, "1"]}, 400)):
        errore(c.post(risolto + "/montaggio", json=corpo), stato)
    assert "vola" in c.post(risolto + "/montaggio", json={"azione": "vola", "casella": 1}).json()["errore"]
    assert c.get(risolto).json()["montaggio"] == prima


def test_il_ritaglio_di_un_pezzo(c, risolto, monkeypatch):
    monkeypatch.setattr(disegni, "foto_pezzo", lambda r, n, px: json.dumps([len(r.pezzi), n, round(px)]).encode())
    r = c.get(risolto + "/pezzo/20.png")
    assert r.headers["content-type"] == "image/png" and r.json() == [20, 19, 180]
    misure = {"200": 120, "1": 24, "99999": 720, "nan": 24, "inf": 720, "-5": 24}
    assert {k: c.get(risolto + "/pezzo/1.png", params={"px": k}).json()[2] for k in misure} == misure
    assert "numero" in errore(c.get(risolto + "/pezzo/1.png", params={"px": "grande"}), 400)


def test_il_tavolo_intero_da_scaricare(c, risolto):
    c.patch(risolto, json={"nome": "Il \"cervo\": là/\\qui*?"})
    r = c.get(risolto + "/tavolo.jpg")
    scena = c.get(risolto + "/tavolo.json").json()
    assert Image.open(io.BytesIO(r.content)).size == (scena["larghezza"], scena["altezza"])
    come = r.headers["content-disposition"]
    assert come.startswith("attachment;") and 'filename="Il cervo la qui - tavolo.jpg"' in come
    assert "filename*=UTF-8''Il%20cervo%20l%C3%A0%20qui%20-%20tavolo.jpg" in come
    for nome in ("...", "\"\"", "CON.", "日本 🧩", "a" * 80):       # da ogni nome viene un file che si può salvare
        c.patch(risolto, json={"nome": nome})
        semplice = re.search(r'filename="([^"]*)"', c.get(risolto + "/tavolo.jpg").headers["content-disposition"])[1]
        assert semplice.endswith(" - tavolo.jpg") and not set(semplice) & set('\\/:*?"<>|'), nome


def test_se_il_tavolo_non_si_legge_si_dice(c, s, risolto, monkeypatch):
    vera = time.sleep
    monkeypatch.setattr(time, "sleep", lambda t: vera(min(t, 0.01)))
    butta(s.archivio.apri(risolto.rpartition("/")[2]).file("tavolo"))
    assert "riprova" in errore(c.get(risolto + "/tavolo.jpg"), 409)


def test_la_guida_da_stampare(c, s, risolto, monkeypatch):
    def scrivi(p, uscita):
        assert isinstance(p, Puzzle)
        uscita.write_bytes(b"%PDF-1.7 " + p.id.encode())
    monkeypatch.setattr(stampa, "guida", scrivi)
    r = c.get(risolto + "/mappa.pdf")
    assert r.headers["content-type"] == "application/pdf" and r.content == b"%PDF-1.7 " + risolto.rpartition("/")[2].encode()
    assert "Il cervo - guida.pdf" in r.headers["content-disposition"] and r.headers["cache-control"] == "no-store"
    assert not list(s.arrivi.iterdir())

    def male(p, uscita):
        uscita.write_bytes(b"mezza")
        raise NonPronto("Il puzzle non è ancora risolto.")
    monkeypatch.setattr(stampa, "guida", male)
    errore(c.get(risolto + "/mappa.pdf"), 409)
    assert not list(s.arrivi.iterdir())


def test_che_pezzo_e(c, s, risolto, monkeypatch):
    foto = immagine(80, 60)
    esito = {"larghezza": 80, "altezza": 60, "pezzi": [{"p": [0, 0, 1, 1], "c": [5, 5], "n": 3, "s": 3, "casella": 2, "g": 90.0}]}
    monkeypatch.setattr(riconosci, "in_foto", lambda p, motore, dati: esito if (motore, dati) == (s.motore, foto) else None)
    assert c.post(risolto + "/riconosci", content=foto).json() == esito
    assert not list(s.arrivi.iterdir())
    errore(c.post(risolto + "/riconosci", content=b""), 400)


# --- Claude --------------------------------------------------------------------------------------------------

def test_le_domande_a_claude(c, s):
    p = nuovo(c)
    ident = p.rpartition("/")[2]
    for corpo in ({"testo": "  dov'è il 12?\n"}, {"compito": "scatola"}, {"compito": "controllo", "testo": "in fretta"}):
        assert c.post(p + "/claude", json=corpo).json()["id"] == ident
    c.post(p + "/claude/ferma")
    assert s.aiutante.chiamate == [("chiedi", ident, "chat", "dov'è il 12?"), ("chiedi", ident, "scatola", ""),
                                   ("chiedi", ident, "controllo", "in fretta"), ("ferma", ident)]


def test_domande_che_a_claude_non_arrivano(c, s):
    p = nuovo(c)
    for corpo in ({}, {"testo": "  "}, {"testo": 7}, {"testo": ["a"]}, {"compito": "tutto"}, {"compito": 3, "testo": "a"},
                  {"testo": "a" * 8001}):
        errore(c.post(p + "/claude", json=corpo), 400)
    assert s.aiutante.chiamate == []


def test_se_claude_non_puo_si_dice_perche(c, s):
    s.aiutante.no = "Claude Code non è installato su questo computer."
    assert errore(c.post(nuovo(c) + "/claude", json={"testo": "ciao"}), 409) == s.aiutante.no


def test_i_lavori_finiti_si_dicono_all_aiutante(c, s, risolto):
    finiti = [x[2] for x in s.aiutante.chiamate if x[0] == "finito"]
    assert finiti[-1] == "soluzione" and {"foto", "raccolta"} <= set(finiti)


# --- quando qualcosa si rompe -----------------------------------------------------------------------------------

def test_un_baco_diventa_una_frase_e_non_mostra_i_suoi_dettagli(c, s, monkeypatch):
    for guaio, frase in ((RuntimeError(r"C:\Users\qualcuno\segreto"), "Qualcosa è andato storto"),
                         (MemoryError(), "finito la memoria"), (OSError(errno.ENOSPC, "No space left on device"), "disco è pieno")):
        def rotto(nome, guaio=guaio):
            raise guaio
        monkeypatch.setattr(s.archivio, "nuovo", rotto)
        r = c.post("/api/puzzle", json={})
        assert frase in errore(r, 500) and "segreto" not in r.text
        assert c.get("/api/stato").status_code == 200


def test_cancellato_mentre_si_lavorava_si_dice_quello(c, s, monkeypatch):
    p = nuovo(c)

    def via(puzzle, file, nome):
        s.archivio.elimina(puzzle.id)
        raise FileNotFoundError(puzzle.cartella)
    monkeypatch.setattr(Puzzle, "aggiungi_foto", via)
    assert errore(c.post(p + "/foto", content=immagine()), 404) == "Questo puzzle non c'è più."


def test_quello_che_resta_dalla_volta_prima_si_butta(tmp_path, app, s):
    (s.arrivi / "mezza foto").write_bytes(b"x" * 1000)
    with TestClient(app, base_url=f"http://{QUI}:8377", client=(QUI, 50000)):
        assert not list(s.arrivi.iterdir())
    assert s.aiutante.chiamate == [("chiudi",)]


# --- le pagine --------------------------------------------------------------------------------------------------

def test_ogni_file_delle_pagine_si_scarica_col_suo_tipo(c):
    file = [f for f in server.WEB.rglob("*") if f.is_file()]
    assert len(file) > 20
    for f in file:
        r = c.get("/web/" + f.relative_to(server.WEB).as_posix())
        assert r.status_code == 200 and r.content == f.read_bytes(), f
        assert r.headers["content-type"].partition(";")[0] == server.TIPI[f.suffix], f


def test_le_pagine_chiamano_solo_file_che_ci_sono(c):
    """Un nome sbagliato in un `import` lascia la schermata bianca, e una risorsa da internet non va senza rete."""
    file = [f for f in server.WEB.rglob("*") if f.suffix in (".html", ".js", ".css")]
    guardati = 0
    for f in file:
        testo = f.read_text(encoding="utf-8")
        testo = re.sub(r"/\*.*?\*/", "", testo, flags=re.DOTALL)
        chiamati = re.findall(r"""(?:\bfrom|\bimport|\bimport\()\s*['"]([^'"]+)['"]""", testo) if f.suffix == ".js" else (
            re.findall(r"""(?:src|href)="([^"#]+)\"""", testo) if f.suffix == ".html" else re.findall(r"""url\(['"]?([^'")]+)""", testo))
        for quale in chiamati:
            if quale.startswith(("data:", "#", "blob:")):
                continue
            assert not re.match(r"(?i)(https?:)?//", quale), f"{f.name} prende {quale} da internet"
            dove = httpx.URL(f"http://{QUI}/web/" + f.relative_to(server.WEB).as_posix()).join(quale).path
            assert c.get(dove).status_code == 200, f"{f.name} chiama {quale}, che non c'è"
            guardati += 1
    assert guardati > 30


def test_chi_ha_gia_il_file_non_lo_riscarica(c, risolto):
    for percorso in ("/web/nucleo.js", risolto + "/tavolo.json", risolto + "/tavolo/0/0_0.jpg"):
        r = c.get(percorso)
        assert r.headers["cache-control"] == "no-cache"
        ancora = c.get(percorso, headers={"If-None-Match": r.headers["etag"]})
        assert (ancora.status_code, ancora.content) == (304, b"")
        assert c.get(percorso, headers={"If-None-Match": 'W/"altro"'}).status_code == 200


def test_la_scena_nuova_ha_un_segno_nuovo(c, risolto):
    segno = c.get(risolto + "/montato.json").headers["etag"]
    c.post(risolto + "/montaggio", json={"azione": "non_entra", "casella": 3})
    assert c.get(risolto + "/montato.json", headers={"If-None-Match": segno}).status_code == 200


def test_il_testo_si_stringe_solo_se_conviene(c, risolto):
    def grezzo(percorso, accetta):
        with c.stream("GET", percorso, headers={"Accept-Encoding": accetta}) as r:
            return r.headers, b"".join(r.iter_raw())
    for percorso in ("/web/nucleo.js", risolto + "/tavolo.json", risolto):
        intero, stretto = grezzo(percorso, "identity"), grezzo(percorso, "gzip")
        assert "content-encoding" not in intero[0] and stretto[0]["content-encoding"] == "gzip"
        assert gzip.decompress(stretto[1]) == intero[1] and len(stretto[1]) < len(intero[1])
        assert intero[0]["vary"] == stretto[0]["vary"] == "Accept-Encoding"
    assert "content-encoding" not in grezzo(risolto + "/tavolo/0/0_0.jpg", "gzip")[0]       # una foto è già stretta


# --- in ascolto davvero: notizie in diretta, telefono, indirizzi scritti a mano ------------------------------------

@pytest.fixture
def acceso(app):
    with server.Server(app, porta=0) as a:
        yield a


class Diretta:
    """Una pagina che ascolta le notizie."""

    def __init__(self, indirizzo: str, chiave: str):
        self.cliente = httpx.Client(timeout=15, trust_env=False)
        self.r = self.cliente.send(self.cliente.build_request("GET", indirizzo + "/api/eventi", headers={"X-Chiave": chiave}), stream=True)
        assert self.r.status_code == 200, self.r.read()
        self.righe = self.r.iter_lines()
        assert next(self.righe) == "retry: 2000"

    def fino_a(self, basta) -> list[dict]:
        """Le notizie fino a quella che `basta`, compresa."""
        sentite = []
        for riga in self.righe:
            if riga.startswith("data: "):
                sentite.append(json.loads(riga[6:]))
                if basta(sentite[-1]):
                    return sentite
        raise AssertionError(f"la linea si è chiusa dopo {sentite}")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.r.close()
        self.cliente.close()


def test_le_notizie_in_diretta(acceso):
    s = acceso.servizio
    with Diretta(acceso.indirizzo, s.chiave) as d, httpx.Client(
            base_url=acceso.indirizzo, headers={"X-Chiave": s.chiave}, trust_env=False) as c:
        assert d.r.headers["content-type"].startswith("text/event-stream") and "frame-ancestors" in d.r.headers["content-security-policy"]
        p = nuovo(c)
        ident = p.rpartition("/")[2]
        assert d.fino_a(lambda x: x["tipo"] == "elenco")[-1] == {"tipo": "elenco"}
        c.patch(p, json={"nome": "Altro"})
        assert {"tipo": "puzzle", "puzzle": ident} in d.fino_a(lambda x: x["tipo"] == "elenco")
        c.post(p + "/foto", content=immagine())
        lavori = [x["lavoro"] for x in d.fino_a(lambda x: x["tipo"] == "lavoro" and x["lavoro"] is None) if x["tipo"] == "lavoro"]
        assert lavori[0]["tipo"] == "foto" or lavori == [None]
        c.post("/api/impostazioni", json={"claude_da_solo": False})
        d.fino_a(lambda x: x == {"tipo": "stato"})
        s.aiutante.evento("claude", {"puzzle": ident, "evento": "testo", "testo": "Guardo «il cielo»\ne poi vado a capo"})
        assert d.fino_a(lambda x: x["tipo"] == "claude")[-1]["testo"] == "Guardo «il cielo»\ne poi vado a capo"


def test_si_chiude_anche_con_le_pagine_aperte_e_i_conti_a_meta(app, passi):
    a = server.Server(app, porta=0).avvia()
    h = {"X-Chiave": a.servizio.chiave}
    with Diretta(a.indirizzo, a.servizio.chiave) as d, httpx.Client(base_url=a.indirizzo, headers=h, trust_env=False) as c:
        passi.tieni("tavolo")
        c.post(nuovo(c) + "/foto", content=immagine())
        passi.aspetta("tavolo")
        inizio = time.monotonic()
        assert a.ferma() is True and time.monotonic() - inizio < 8
        assert not [r for r in d.righe if "errore" in r]       # la linea finisce da sola
    assert a.servizio.aiutante.chiamate[-1] == ("chiudi",)
    with pytest.raises(httpx.ConnectError):
        httpx.get(a.indirizzo, trust_env=False)


def grezza(porta: int, percorso: str, indirizzo: str = QUI, metodo: str = "GET", **intestazioni) -> tuple[int, dict, str]:
    """Una richiesta scritta a mano: nessuno mette a posto l'indirizzo prima di mandarla."""
    h = http.client.HTTPConnection(indirizzo, porta, timeout=15)
    try:
        h.putrequest(metodo, percorso)
        for k, v in intestazioni.items():
            h.putheader(k.replace("_", "-"), v)
        h.endheaders()
        r = h.getresponse()
        return r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace")
    finally:
        h.close()


def test_gli_indirizzi_scritti_a_mano_non_escono_dalla_cartella(acceso):
    s = acceso.servizio
    p = httpx.post(acceso.indirizzo + "/api/puzzle", json={}, headers={"X-Chiave": s.chiave}, trust_env=False).json()["id"]
    for percorso in ("/web/../server.py", "/web/../../pyproject.toml", "/web/..\\server.py", "/web/fasi/../../server.py",
                     "/web/./nucleo.js", "/../server.py", "/web/%2e%2e/server.py", "/web/%252e%252e/server.py", "/web/C:/Windows/win.ini",
                     "//server/disco", f"/api/puzzle/../../casa/puzzle/{p}/puzzle.json", "/api/puzzle/../impostazioni.json",
                     f"/api/puzzle/{p}/../../../impostazioni.json", f"/api/puzzle/{p}/foto/..\\puzzle.json",
                     f"/api/puzzle/{p}/tavolo/0/..\\..\\puzzle.json"):
        stato, _, testo = grezza(acceso.porta, percorso, X_Chiave=s.chiave)
        assert stato == 404 and "errore" in testo and s.chiave not in testo, percorso


def test_la_chiave_non_porta_su_un_altro_sito(acceso):
    """`//example.com/?k=...` è un percorso di qui, ma scritto in un rimando sarebbe un altro sito."""
    for percorso in ("//example.com/", "/\\example.com/", "///example.com"):
        stato, h, _ = grezza(acceso.porta, f"{percorso}?k={acceso.servizio.chiave}")
        assert stato == 303 and re.match(r"/[^/\\]", h["location"]), h["location"]


def test_nessuno_dice_che_programma_c_e_dietro(acceso):
    _, h, _ = grezza(acceso.porta, "/api/stato")
    assert not {"server", "x-powered-by"} & {k.lower() for k in h}


@pytest.fixture
def col_telefono(acceso):
    """Il server con la porta per il telefono aperta (127.0.0.2: non esce da questo computer) e quello che ne sa la pagina."""
    with socket.socket() as prova:
        try:
            prova.bind((TELEFONO, 0))
        except OSError:
            pytest.skip("questo sistema non ha 127.0.0.2")
    r = httpx.post(acceso.indirizzo + "/api/telefono", json={"acceso": True, "puzzle": "abcd1234"},
                   headers={"X-Chiave": acceso.servizio.chiave}, trust_env=False)
    return acceso, r.json()


def test_il_telefono_entra_col_codice_e_non_vede_il_comando(col_telefono):
    acceso, rete = col_telefono
    s = acceso.servizio
    assert set(rete) == RETE and rete["acceso"] is True and rete["indirizzo"] == TELEFONO
    assert re.fullmatch(rf"http://{TELEFONO}:\d+/t\?k={s.chiave}#/p/abcd1234", rete["telefono"])
    assert rete["qr"].startswith("<svg") and "<script" not in rete["qr"]
    base = rete["telefono"].partition("/t?")[0]
    with httpx.Client(base_url=base, headers={"Accept": "text/html,*/*"}, trust_env=False) as t:
        r = t.get("/t")
        assert r.status_code == 401 and "inquadra il codice" in r.text
        assert t.get("/api/stato").status_code == 401
        r = t.get("/t", params={"k": s.chiave})
        assert r.status_code == 303
        assert t.get("/t").status_code == 200       # da qui in poi basta il biscotto
        stato = t.get("/api/stato").json()
        assert "comando" not in stato["claude"] and stato["rete"]["telefono"] is stato["rete"]["qr"] is None
        assert s.chiave not in t.get("/api/stato").text and s.chiave_mcp not in t.get("/api/stato").text
        assert t.post("/api/puzzle", json={"nome": "Dal telefono"}).json()["nome"] == "Dal telefono"
        assert "dal computer" in errore(t.post("/api/telefono", json={"acceso": False}), 403)
        assert "dal computer" in errore(t.post("/api/finestra"), 403)
        errore(t.post("/mcp", json={}, headers={"Authorization": f"Bearer {s.chiave_mcp}"}), 403)
        errore(t.get("/api/stato", headers={"Host": "127.0.0.1:8377"}), 403)
    # dal computer invece sì
    qui = httpx.get(acceso.indirizzo + "/api/stato", headers={"X-Chiave": s.chiave}, trust_env=False).json()
    assert s.chiave_mcp in qui["claude"]["comando"] and qui["rete"]["telefono"].endswith(f"/t?k={s.chiave}")


def test_i_telefoni_collegati_si_contano(col_telefono):
    acceso, rete = col_telefono
    s = acceso.servizio
    with Diretta(acceso.indirizzo, s.chiave) as qui:
        with Diretta(rete["telefono"].partition("/t?")[0], s.chiave) as telefono:
            assert qui.fino_a(lambda x: x["tipo"] == "telefoni")[-1]["collegati"] == 1 == s.eventi.telefoni
            r = httpx.post(acceso.indirizzo + "/api/telefono", json={"acceso": False}, headers={"X-Chiave": s.chiave}, trust_env=False)
            assert r.json() == {"acceso": False, "indirizzo": None, "telefono": None, "qr": None, "avviso": None}
            assert not [x for x in telefono.righe if "errore" in x]
        assert qui.fino_a(lambda x: x["tipo"] == "telefoni")[-1]["collegati"] == 0
    with pytest.raises(httpx.ConnectError):
        httpx.get(rete["telefono"], trust_env=False)


def test_se_la_porta_e_occupata_ne_prende_un_altra(app):
    with socket.socket() as occupa:
        occupa.bind((QUI, 0))
        occupa.listen()
        presa = occupa.getsockname()[1]
        with server.Server(app, porta=presa) as a:
            assert a.porta != presa
            assert httpx.get(a.apertura, trust_env=False).status_code == 303
            assert app.state.servizio.aiutante.indirizzo_mcp == f"http://{QUI}:{a.porta}/mcp"

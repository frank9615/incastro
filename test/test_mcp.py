"""Il filo con Claude Code: apertura, elenco degli strumenti, chiamate, errori che dicono che cosa correggere."""

from __future__ import annotations

import asyncio
import base64

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from incastro.mcp import ErroreStrumento, Immagine, ServerMCP

NUMERI = {"type": "array", "items": {"type": "integer", "minimum": 1}, "minItems": 1, "maxItems": 3, "examples": [[4, 7]]}


@pytest.fixture
def server() -> ServerMCP:
    s = ServerMCP("prova", "7", "Leggi qui.", apri=lambda ident: f"puzzle {ident}")
    s.partiti = []
    s.prima = lambda p, strumento, argomenti: s.partiti.append((p, strumento.nome, argomenti))

    @s.strumento("somma", "Somma due numeri.", {"a": {"type": "integer"}, "b": {"type": "number"}}, ["a"])
    def somma(p, a, b=10):
        return {"totale": a + b, "dove": p}

    @s.strumento("guarda", "Un'immagine e una frase.", {"pezzi": NUMERI}, solo_lettura=False)
    async def guarda(p, pezzi=None):
        await asyncio.sleep(0)
        return [f"pezzi {pezzi}", Immagine(b"\xff\xd8finta")]

    @s.strumento("mosse", "Una lista di oggetti.", {"mosse": {"type": "array", "items": {
        "type": "object", "required": ["pezzo"], "properties": {"pezzo": {"type": "integer"}, "verso": {"type": "string", "enum": ["su", "giù"]}}}}})
    def mosse(p, mosse=()):
        return {"mosse": mosse}

    @s.strumento("rompi", "Va sempre male.", {"come": {"type": "string"}})
    def rompi(p, come="baco"):
        if come == "spiega":
            raise ErroreStrumento("La casella r9 c9 non esiste.")
        raise ZeroDivisionError("ops")

    return s


@pytest.fixture
def pagina(server) -> TestClient:
    async def rotta(r):
        return await server.gestisci(r, r.path_params.get("id"))
    metodi = ["GET", "POST", "DELETE"]
    return TestClient(Starlette(routes=[Route("/mcp", rotta, methods=metodi), Route("/mcp/{id}", rotta, methods=metodi)]))


def manda(pagina, metodo, parametri=None, ident=1, dove="/mcp"):
    m = {"jsonrpc": "2.0", "method": metodo, "id": ident} | ({"params": parametri} if parametri is not None else {})
    r = pagina.post(dove, json=m)
    assert r.status_code == 200
    d = r.json()
    assert (d["jsonrpc"], d["id"]) == ("2.0", ident)
    return d


def chiama(pagina, nome, dove="/mcp", **argomenti):
    d = manda(pagina, "tools/call", {"name": nome, "arguments": argomenti}, dove=dove)["result"]
    return d["isError"], d["content"]


# --- l'apertura ---------------------------------------------------------------------------------

@pytest.mark.parametrize("chiesta, data", [("2025-06-18", "2025-06-18"), ("2024-11-05", "2024-11-05"), ("1999-01-01", "2025-11-25"),
                                           (None, "2025-11-25")])
def test_apertura(pagina, chiesta, data):
    d = manda(pagina, "initialize", {"protocolVersion": chiesta, "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}})
    r = d["result"]
    assert r["protocolVersion"] == data
    assert r["serverInfo"] == {"name": "prova", "version": "7"}
    assert r["instructions"] == "Leggi qui."
    assert "tools" in r["capabilities"]
    # subito dopo Claude Code manda questa: non vuole risposta
    r = pagina.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert (r.status_code, r.content) == (202, b"")
    assert manda(pagina, "ping")["result"] == {}


def test_elenco_degli_strumenti(pagina):
    strumenti = {s["name"]: s for s in manda(pagina, "tools/list")["result"]["tools"]}
    assert list(strumenti) == ["somma", "guarda", "mosse", "rompi"]
    s = strumenti["somma"]
    assert s["description"] == "Somma due numeri."
    assert s["inputSchema"] == {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "number"}},
                                "required": ["a"], "additionalProperties": False}
    assert s["annotations"]["readOnlyHint"] is True
    assert strumenti["guarda"]["annotations"]["readOnlyHint"] is False


# --- le chiamate --------------------------------------------------------------------------------

def test_chiamata(pagina, server):
    assert chiama(pagina, "somma", a=2, b=0.5) == (False, [{"type": "text", "text": '{"totale": 2.5, "dove": "puzzle None"}'}])
    assert chiama(pagina, "somma", dove="/mcp/abcd1234", a=2)[1][0]["text"] == '{"totale": 12, "dove": "puzzle abcd1234"}'
    assert server.partiti == [("puzzle None", "somma", {"a": 2, "b": 0.5}), ("puzzle abcd1234", "somma", {"a": 2})]


def test_testo_e_immagine(pagina):
    storto, contenuto = chiama(pagina, "guarda", pezzi=[3, 1])
    assert not storto
    assert contenuto[0] == {"type": "text", "text": "pezzi [3, 1]"}
    assert contenuto[1] == {"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(b"\xff\xd8finta").decode()}


def test_argomenti_raddrizzati(pagina):
    """Claude a volte manda un numero fra virgolette, o uno solo dove serve una lista: si capisce lo stesso."""
    assert chiama(pagina, "guarda", pezzi=5)[1][0]["text"] == "pezzi [5]"
    assert chiama(pagina, "guarda", pezzi=["12", 3.0])[1][0]["text"] == "pezzi [12, 3]"
    assert chiama(pagina, "guarda", pezzi=None)[1][0]["text"] == "pezzi None"
    assert "14.5" in chiama(pagina, "somma", a="4", b="10.5")[1][0]["text"]
    assert chiama(pagina, "mosse", mosse={"pezzo": "3"})[1][0]["text"] == '{"mosse": [{"pezzo": 3}]}'


@pytest.mark.parametrize("nome, argomenti, dice", [
    ("somma", {}, "manca a"),
    ("somma", {"a": 1, "c": 2}, "non conosco c"),
    ("somma", {"a": "tre"}, "un numero intero"),
    ("somma", {"a": 1.5}, "un numero intero"),
    ("somma", {"a": True}, "un numero intero"),
    ("somma", {"a": [1]}, "un numero intero"),
    ("guarda", {"pezzi": []}, "da 1 a 3"),
    ("guarda", {"pezzi": [1, 2, 3, 4]}, "qui sono 4"),
    ("guarda", {"pezzi": [0]}, "«pezzi[1]» deve stare fra 1"),
    ("guarda", {"pezzi": "molti"}, "un numero intero"),
    ("mosse", {"mosse": [{"verso": "su"}]}, "manca pezzo"),
    ("mosse", {"mosse": [{"pezzo": 1, "verso": "destra"}]}, "su, giù"),
    ("mosse", {"mosse": ["x"]}, "un oggetto"),
    ("vola", {}, "non esiste. Ci sono: somma, guarda"),
    ("rompi", {"come": "spiega"}, "La casella r9 c9 non esiste."),
    ("rompi", {}, "ZeroDivisionError"),
])
def test_errori_che_spiegano(pagina, server, nome, argomenti, dice):
    """Un errore di uno strumento è una risposta che Claude legge, non un guasto del collegamento."""
    storto, contenuto = chiama(pagina, nome, **argomenti)
    assert storto
    assert dice in contenuto[0]["text"]
    if nome in ("somma", "guarda", "mosse"):
        assert server.partiti == []         # l'app non dice «sta guardando» se la chiamata non è partita


def test_argomenti_che_non_sono_un_oggetto(pagina):
    d = manda(pagina, "tools/call", {"name": "somma", "arguments": [1, 2]})["result"]
    assert d["isError"]
    assert "un oggetto" in d["content"][0]["text"]


# --- il protocollo ------------------------------------------------------------------------------

def test_metodo_sconosciuto(pagina):
    assert manda(pagina, "resources/list")["error"]["code"] == -32601


def test_solo_post(pagina):
    for r in (pagina.get("/mcp"), pagina.delete("/mcp")):
        assert (r.status_code, r.headers["allow"]) == (405, "POST")


@pytest.mark.parametrize("corpo", [b"", b"{", b"\xff\xfe", b"ciao"])
def test_corpo_illeggibile(pagina, corpo):
    r = pagina.post("/mcp", content=corpo)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == -32700


@pytest.mark.parametrize("corpo", [{"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}},
                                   {"jsonrpc": "2.0", "id": 4, "result": {}}, [], [{"jsonrpc": "2.0", "method": "notifications/x"}]])
def test_quello_che_non_vuole_risposta(pagina, corpo):
    r = pagina.post("/mcp", json=corpo)
    assert (r.status_code, r.content) == (202, b"")


def test_tante_richieste_insieme(pagina):
    r = pagina.post("/mcp", json=[{"jsonrpc": "2.0", "id": "a", "method": "ping"}, {"jsonrpc": "2.0", "method": "notifications/x"},
                                  {"jsonrpc": "2.0", "id": "b", "method": "tools/call", "params": {"name": "somma", "arguments": {"a": 1}}}])
    assert [x["id"] for x in r.json()] == ["a", "b"]
    assert r.json()[1]["result"]["isError"] is False

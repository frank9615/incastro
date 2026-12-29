"""Claude Code lanciato dall'app: trovarlo, ascoltarlo, fermarlo, e dire in parole semplici che cosa non va.

Mai quello vero: `claude_finto.py` è un programma che parla come lui.
"""

from __future__ import annotations

import os
import socketserver
import threading
import time
from pathlib import Path

import psutil
import pytest

from incastro import claude

from .attrezzi import ClaudeFinto, aspetta


def lavoro(richiesta: str = "Ciao", **opzioni) -> claude.Lavoro:
    return claude.Lavoro(richiesta, sistema=opzioni.pop("sistema", "Sei un aiutante."), **opzioni)


# --- c'è? ----------------------------------------------------------------------------------------------

def test_non_installato():
    s = claude.stato()
    assert (s["trovato"], s["accesso"], s["versione"]) == (False, False, None)
    assert "non è installato" in s["errore"] and "claude.com/claude-code" in s["errore"]
    with pytest.raises(claude.ClaudeNonDisponibile):
        lavoro().esegui()


def test_installato(claude_finto):
    assert claude.stato() == {"trovato": True, "versione": "2.1.300", "accesso": True, "piano": "abbonamento Max", "errore": None}


@pytest.mark.parametrize("accesso, piano", [
    ({"authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "pro"}, "abbonamento Pro"),
    ({"authMethod": "claude.ai", "apiKeySource": "ANTHROPIC_API_KEY", "subscriptionType": "max"}, "chiave API, a consumo"),
    ({"authMethod": "third_party", "apiProvider": "bedrock"}, "tramite Amazon Bedrock"),
    ({"authMethod": "oauth_token", "apiProvider": "firstParty"}, None),
])
def test_con_che_si_paga(claude_finto, accesso, piano):
    """Una chiave API si paga a ogni domanda, e vince sull'abbonamento: chi usa l'app deve vederlo."""
    claude_finto.accesso({"loggedIn": True} | accesso)
    s = claude.stato()
    assert (s["accesso"], s["piano"], s["errore"]) == (True, piano, None)


def test_senza_accesso(claude_finto):
    claude_finto.accesso({"loggedIn": False})
    s = claude.stato()
    assert s["trovato"] and not s["accesso"] and s["errore"] == claude.SENZA_ACCESSO


def test_risposta_strana(claude_finto):
    """Una versione che non sa dire se c'è l'accesso: si consiglia di aggiornarla."""
    claude_finto.accesso("Usage: claude [options]")
    s = claude.stato()
    assert s["trovato"] and not s["accesso"] and "claude update" in s["errore"]


def test_fra_tanti_il_piu_recente(tmp_path, monkeypatch):
    """Il terminale e le estensioni degli editor hanno ognuno il suo: 2.1.99 viene prima di 2.1.300."""
    tutti = [ClaudeFinto(tmp_path / f"claude {v}", v).programma for v in ("2.1.99", "2.1.300", "2.1.8")]
    manca, rotto = tmp_path / "non c'è" / "claude.exe", tmp_path / "rotto.exe"
    rotto.write_bytes(b"non sono un programma")
    monkeypatch.setattr(claude, "_posti", lambda: iter([manca, rotto, *tutti]))
    assert claude.trova() == (str(tutti[1]), (2, 1, 300))


def test_ambiente(monkeypatch):
    """Le scelte di chi usa l'app restano. I resti della sessione di Claude da cui è partita l'app no."""
    scelte = {"ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_USE_BEDROCK"}
    for k in (*scelte, "CLAUDE_CODE_ENTRYPOINT", "AI_AGENT"):
        monkeypatch.setenv(k, "x")
    assert claude.ambiente() == dict(os.environ)
    monkeypatch.setenv("CLAUDECODE", "1")
    a = claude.ambiente()
    assert {k for k in a if k.startswith(("ANTHROPIC", "CLAUDE")) or k == "AI_AGENT"} == scelte
    assert "PATH" in {k.upper() for k in a}


# --- una sessione --------------------------------------------------------------------------------------

def test_una_sessione(claude_finto):
    claude_finto.recita([{"pensa": "Vediamo."}, {"dice": "Guardo la scatola."}, {"finisce": "È un cervo: 1000 pezzi."}])
    sentiti = []
    richiesta = "Perché «questo» pezzo?\nE quest'altro: 猫 🧩"
    l = lavoro(richiesta, sistema="Parla italiano.\nÈ importante.", modello="claude-prova", impegno="low", max_turni=7,
               su_evento=lambda tipo, dati: sentiti.append((tipo, dati.get("testo"))))
    e = l.esegui()
    assert (e.testo, e.errore, e.turni, e.modello) == ("È un cervo: 1000 pezzi.", None, 3, "claude-prova")
    assert e.token == {"ingresso": 12, "cache_letti": 3400, "cache_scritti": 560, "uscita": 78}
    assert sentiti == [("avvio", None), ("pensiero", "Vediamo."), ("testo", "Guardo la scatola.")]
    d = claude_finto.diari[0]
    assert d["richiesta"] == richiesta and d["istruzioni"] == "Parla italiano.\nÈ importante."
    assert d["ambiente"] == []
    a = d["argomenti"]
    assert a[a.index("--model") + 1] == "claude-prova" and a[a.index("--max-turns") + 1] == "7" and a[a.index("--effort") + 1] == "low"
    # niente impostazioni personali, niente strumenti che toccano il computer, niente conversazioni salvate
    assert a[a.index("--setting-sources") + 1] == a[a.index("--tools") + 1] == ""
    assert {"--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"} <= set(a)
    assert "--dangerously-skip-permissions" not in a
    assert not Path(d["cartella"]).exists()     # la cartella di lavoro se n'è andata, con dentro la chiave


def test_senza_strumenti_si_ferma(claude_finto):
    """Se dall'altra parte l'app non risponde Claude non va avanti: inventerebbe le risposte."""
    claude_finto.recita([{"aspetta": "mai"}])
    with socketserver.TCPServer(("127.0.0.1", 0), socketserver.BaseRequestHandler) as muto:     # riattacca e basta
        threading.Thread(target=muto.serve_forever, args=(0.01,)).start()
        e = lavoro(mcp_url=f"http://127.0.0.1:{muto.server_address[1]}/mcp/abcd", chiave="chiave-segreta").esegui()
        muto.shutdown()
    assert e.errore == claude.SCOLLEGATO
    assert "chiave-segreta" not in " ".join(claude_finto.diari[0]["argomenti"])     # li vede chiunque, fra i processi


def test_righe_che_non_si_capiscono(claude_finto):
    claude_finto.recita([{"scrive": "npm warn deprecated"}, {"scrive": '{"type": "assistant"'}, {"scrive": "[1, 2]"},
                         {"scrive": '{"type": "sconosciuto"}'}, {"scrive": '{"type": "assistant", "message": {}}'},
                         {"finisce": "Fatto"}])
    e = lavoro().esegui()
    assert (e.testo, e.errore) == ("Fatto", None)


@pytest.mark.parametrize("passi, errore, frase", [
    ([{"esce": 1, "errore": "Error: Invalid API key · Please run /login"}], "Please run /login", "non è collegato al tuo account"),
    ([{"esce": 3}], "codice 3", "si è fermato per un errore"),
    ([{"sbaglia": "Claude AI usage limit reached"}], "limit reached", "limite del tuo account"),
    ([{"sbaglia": "API Error: 529 overloaded_error"}], "529", "troppo occupati"),
    ([{"sbaglia": "API Error: Unable to connect to API (ENOTFOUND)"}], "ENOTFOUND", "internet"),
    ([{"sbaglia": "", "come": "error_max_turns"}], "error_max_turns", "Chiedigli di continuare"),
    ([{"esce": 1, "errore": "error: unknown option '--effort'"}], "unknown option", "claude update"),
])
def test_quando_va_male(claude_finto, passi, errore, frase):
    claude_finto.recita([{"dice": "Comincio"}, *passi])
    e = lavoro().esegui()
    assert errore in e.errore
    assert frase in claude.spiega(e.errore)


def test_limite_raggiunto(claude_finto):
    riapre = time.time() + 3600
    claude_finto.recita([{"limite": riapre}, {"sbaglia": "You've hit your limit"}])
    e = lavoro().esegui()
    assert e.riapre == riapre
    assert time.strftime("%H:%M", time.localtime(riapre)) in claude.spiega(e.errore, e.riapre)
    assert "si riapre" not in claude.spiega(e.errore, time.time() - 60)     # un'ora già passata non aiuta nessuno


# --- fermarlo ---------------------------------------------------------------------------------------------

def test_fermare(claude_finto):
    """Si ferma subito, anche se chi lavora è il figlio di uno script."""
    claude_finto.recita([{"dice": "Comincio"}, {"aspetta": "mai"}])
    l, esito = lavoro(), []
    t = threading.Thread(target=lambda: esito.append(l.esegui()))
    t.start()
    pid = aspetta(lambda: claude_finto.diari and claude_finto.diari[0]["pid"], 20)
    assert psutil.pid_exists(pid)
    inizio = time.monotonic()
    l.ferma()
    t.join(10)
    assert not t.is_alive() and time.monotonic() - inizio < 5
    assert esito[0].errore == claude.FERMATO
    aspetta(lambda: not psutil.pid_exists(pid), 5)
    l.ferma()       # due volte non fa danni


def test_fermato_prima_di_partire(claude_finto):
    l = lavoro()
    l.ferma()
    assert l.esegui().errore == claude.FERMATO and claude_finto.diari == []


def test_tempo_scaduto(claude_finto):
    claude_finto.recita([{"aspetta": "mai"}])
    inizio = time.monotonic()
    e = lavoro(tempo=0.6).esegui()
    assert e.errore == claude.SCADUTO and time.monotonic() - inizio < 10
    assert "troppo" in claude.spiega(e.errore)


def test_frasi_senza_gergo():
    for errore in ("", "boh", "HTTP 500", claude.FERMATO, claude.SCADUTO, claude.SCOLLEGATO, "ECONNRESET", "model not found"):
        frase = claude.spiega(errore)
        assert frase.endswith(".") and "{" not in frase and "Error" not in frase and "MCP" not in frase

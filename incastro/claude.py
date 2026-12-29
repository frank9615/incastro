"""Lancia Claude Code e ne segue il lavoro riga per riga.

Usa il programma `claude` che chi usa l'app si è installato, con l'accesso che gli ha dato: l'app non
chiede e non vede né password né chiavi. Le impostazioni personali non vengono caricate, così gli hook
(voce, notifiche, diari) non scattano per il lavoro dell'app.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import psutil

MODELLO = "claude-opus-5-6"
_SENZA_FINESTRA = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
FERMATO, SCADUTO, SCOLLEGATO = "fermato", "tempo scaduto", "server mcp non collegato"


class ClaudeNonDisponibile(RuntimeError):
    pass


def _versione(testo: str) -> tuple[int, ...]:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", testo)
    return tuple(map(int, m.groups())) if m else (0,)


def ambiente() -> dict[str, str]:
    """L'ambiente per Claude Code: quello di chi usa l'app, com'è. Abbonamento o chiave API lo decide lui.

    Solo se l'app è partita da dentro una sessione di Claude Code si tolgono le variabili di quella
    sessione, che confonderebbero la nuova.
    """
    if "CLAUDECODE" not in os.environ:
        return dict(os.environ)
    tieni = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CODE_USE_")
    return {k: v for k, v in os.environ.items()
            if k.startswith(tieni) or not (k.startswith("CLAUDE") or k == "AI_AGENT")}


def _posti() -> Iterable[Path]:
    """Dove può stare Claude Code: l'app parte da un'icona, e spesso non conosce i percorsi del terminale."""
    casa, windows = Path.home(), sys.platform == "win32"
    eseguibile = "claude.exe" if windows else "claude"
    trovato = shutil.which("claude")
    if trovato:
        yield Path(trovato)
    yield casa / ".local/bin" / eseguibile
    if windows:
        roaming, locale = (Path(os.environ.get(k, casa / v)) for k, v in
                           (("APPDATA", "AppData/Roaming"), ("LOCALAPPDATA", "AppData/Local")))
        yield locale / "Microsoft/WinGet/Links/claude.exe"
        yield roaming / "npm/claude.cmd"
        yield from roaming.glob("Claude/claude-code/*/claude.exe")
    else:
        yield from (Path(p) for p in ("/opt/homebrew/bin/claude", "/usr/local/bin/claude"))
        yield casa / ".claude/local/claude"
        app = casa / "Library/Application Support/Claude/claude-code"
        yield from (*app.glob("*/claude"), *app.glob("*/*/claude.app/Contents/MacOS/claude"))
    for editor in (".vscode", ".vscode-insiders", ".cursor", ".windsurf"):
        yield from (casa / editor / "extensions").glob(
            f"anthropic.claude-code-*/resources/native-binary/{eseguibile}")


def _chiedi(eseguibile: str, *argomenti: str) -> str:
    return subprocess.run([eseguibile, *argomenti], check=False, capture_output=True, timeout=30, encoding="utf-8",
                          errors="replace", creationflags=_SENZA_FINESTRA, env=ambiente()).stdout


_note: dict[tuple[str, int], tuple[int, ...]] = {}      # le versioni già chieste: lanciarli tutti ogni volta è lento


def trova() -> tuple[str, tuple[int, ...]]:
    """Il Claude Code più recente fra quelli installati (terminale, estensioni degli editor)."""
    migliore: tuple[str, tuple[int, ...]] | None = None
    visti = set()
    for c in _posti():
        try:
            vero = c.resolve()
            chiave = (str(vero), vero.stat().st_mtime_ns)
        except OSError:
            continue
        if chiave in visti:
            continue
        visti.add(chiave)
        if chiave not in _note:
            try:
                _note[chiave] = _versione(_chiedi(str(c), "--version"))
            except (OSError, subprocess.TimeoutExpired):
                continue
        if migliore is None or _note[chiave] > migliore[1]:
            migliore = (str(c), _note[chiave])
    if migliore is None:
        raise ClaudeNonDisponibile("Claude Code non è installato su questo computer. Scaricalo da "
                                   "claude.com/claude-code, poi torna qui.")
    return migliore


_ALTROVE = {"bedrock": "Amazon Bedrock", "vertex": "Google Vertex AI", "foundry": "Microsoft Foundry"}


def _piano(accesso: dict) -> str | None:
    """Con che cosa si paga Claude: l'app lo dice soltanto, perché una chiave API costa a ogni domanda."""
    if accesso.get("apiProvider") in _ALTROVE:
        return f"tramite {_ALTROVE[accesso['apiProvider']]}"
    if accesso.get("apiKeySource"):
        return "chiave API, a consumo"
    tipo = accesso.get("subscriptionType")
    return f"abbonamento {str(tipo).capitalize()}" if tipo else None


def stato() -> dict:
    """Che cosa mostrare nell'app: trovato, versione, accesso fatto, con che piano, che cosa non va."""
    esito = {"trovato": False, "versione": None, "accesso": False, "piano": None, "errore": None}
    try:
        eseguibile, versione = trova()
    except ClaudeNonDisponibile as e:
        return esito | {"errore": str(e)}
    esito |= {"trovato": True, "versione": ".".join(map(str, versione))}
    try:
        dati = json.loads(_chiedi(eseguibile, "auth", "status"))
        esito |= {"accesso": bool(dati.get("loggedIn")), "piano": _piano(dati)}
        if not esito["accesso"]:
            esito["errore"] = SENZA_ACCESSO
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        esito["errore"] = "Non riesco a leggere lo stato dell'accesso a Claude Code. Aggiornalo scrivendo " \
                          "«claude update» in un terminale."
    return esito


# --- errori, detti a chi usa l'app -----------------------------------------------------------------

SENZA_ACCESSO = "Claude Code c'è, ma non è collegato al tuo account. Apri un terminale, scrivi «claude», " \
                "fai l'accesso e poi riprova."

_SENZA = "Intanto Incastro funziona lo stesso, senza Claude."
_GUASTI = {
    r"not logged in|/login|invalid api key|oauth|authenticat|unauthorized|\b401\b": SENZA_ACCESSO,
    r"spend limit|credit balance|billing":
        f"Il tuo account Claude ha finito il credito: guarda su claude.ai o, se usi una chiave API, nella Console. {_SENZA}",
    r"hit your|usage limit|limit reached|rate.?limit|\b429\b":
        f"Hai raggiunto il limite del tuo account Claude{{quando}}. {_SENZA}",
    r"overloaded|\b5(00|02|03|29)\b|internal server error":
        "I server di Claude adesso sono troppo occupati. Riprova fra qualche minuto.",
    r"unable to connect|connection error|econn|enotfound|eai_again|fetch failed|getaddrinfo|network|timed? ?out|socket":
        "Claude non risponde: controlla che internet funzioni e riprova.",
    r"unknown option|model.{0,60}(not found|not exist|not available|invalid|issue)|invalid model|\b404\b":
        "Questo Claude Code è troppo vecchio per Opus 5.6. Apri un terminale, scrivi «claude update» e riprova.",
    r"max.?turns": "Claude ha guardato tanto ma non ha finito. Chiedigli di continuare.",
    SCADUTO: "Claude ci stava mettendo troppo e l'ho fermato. Riprova.",
    SCOLLEGATO: "Claude non riesce a collegarsi all'app. Chiudi e riapri Incastro, poi riprova.",
    r"non è installato": "Claude Code non è installato su questo computer. Scaricalo da claude.com/claude-code.",
}


def spiega(errore: str, riapre: float | None = None) -> str:
    """Che cosa è successo e che cosa fare, senza gergo. `riapre`: quando si potrà di nuovo."""
    quando = ""
    if riapre and riapre > time.time():
        t = time.localtime(riapre)
        oggi = t.tm_yday == time.localtime().tm_yday
        quando = f": si riapre {'alle' if oggi else time.strftime('il %d/%m alle', t)} {time.strftime('%H:%M', t)}"
    for forma, frase in _GUASTI.items():
        if re.search(forma, errore.lower()):
            return frase.replace("{quando}", quando)
    return "Claude si è fermato per un errore. Riprova fra poco."


# --- una sessione ----------------------------------------------------------------------------------

@dataclass
class Esito:
    testo: str = ""
    errore: str | None = None
    modello: str | None = None
    turni: int = 0
    secondi: float = 0.0
    token: dict = field(default_factory=dict)
    riapre: float | None = None         # se il limite dell'account è raggiunto, quando si riapre


class Lavoro:
    """Una sessione di Claude Code al lavoro sul puzzle."""

    def __init__(self, richiesta: str, *, sistema: str, mcp_url: str | None = None, chiave: str = "",
                 modello: str = MODELLO, impegno: str = "medium", max_turni: int = 60, tempo: float = 900,
                 su_evento: Callable[[str, dict], None] | None = None):
        self.richiesta, self.sistema = richiesta, sistema
        self.mcp_url, self.chiave = mcp_url, chiave
        self.modello, self.impegno, self.max_turni, self.tempo = modello, impegno, max_turni, tempo
        self.su_evento = su_evento or (lambda tipo, dati: None)
        self._processo: subprocess.Popen | None = None
        self._perche: str | None = None         # se l'abbiamo chiuso noi, il motivo
        self._blocco = threading.Lock()

    def comando(self, eseguibile: str, cartella: Path) -> list[str]:
        c = [eseguibile, "-p", "--output-format", "stream-json", "--verbose",
             "--model", self.modello, "--effort", self.impegno, "--max-turns", str(self.max_turni),
             "--setting-sources", "", "--strict-mcp-config", "--tools", "",
             "--disable-slash-commands", "--no-session-persistence",
             "--system-prompt-file", str(cartella / "istruzioni.md")]
        if self.mcp_url:
            c += ["--mcp-config", str(cartella / "mcp.json"), "--allowedTools", "mcp__incastro"]
        return c

    def esegui(self) -> Esito:
        eseguibile, _ = trova()
        esito = Esito()
        with tempfile.TemporaryDirectory(prefix="incastro-claude-", ignore_cleanup_errors=True) as cartella, \
                tempfile.TemporaryFile() as errori:
            # in due file e non sulla riga di comando: la chiave non si vede nell'elenco dei processi
            Path(cartella, "istruzioni.md").write_text(self.sistema, encoding="utf-8")
            Path(cartella, "mcp.json").write_text(json.dumps({"mcpServers": {"incastro": {
                "type": "http", "url": self.mcp_url, "headers": {"Authorization": f"Bearer {self.chiave}"}}}}))
            env = ambiente() | {"MAX_MCP_OUTPUT_TOKENS": "60000", "MCP_TIMEOUT": "60000", "MCP_TOOL_TIMEOUT": "300000",
                                "DISABLE_AUTOUPDATER": "1"}
            with self._blocco:
                if self._perche:
                    return Esito(errore=self._perche)
                self._processo = subprocess.Popen(
                    self.comando(eseguibile, Path(cartella)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=errori, cwd=cartella, env=env, creationflags=_SENZA_FINESTRA, encoding="utf-8",
                    errors="replace")
            sveglia = threading.Timer(self.tempo, self._chiudi, (SCADUTO,))
            sveglia.daemon = True
            sveglia.start()
            try:
                self._processo.stdin.write(self.richiesta)
                self._processo.stdin.close()
            except OSError:
                pass  # è già uscito: il motivo si legge sotto
            try:
                for riga in self._processo.stdout:
                    try:
                        evento = json.loads(riga)
                    except ValueError:
                        continue
                    if isinstance(evento, dict):
                        self._leggi(evento, esito)
                codice = self._processo.wait()
            finally:
                sveglia.cancel()
                self._chiudi(None)
            if self._perche:
                esito.errore = self._perche
            elif codice != 0 and not esito.errore:
                errori.seek(0)
                dettaglio = errori.read().decode("utf-8", "replace").strip()[-600:]
                esito.errore = dettaglio or f"Claude Code è uscito con codice {codice}"
        return esito

    def ferma(self) -> None:
        self._chiudi(FERMATO)

    def _chiudi(self, perche: str | None) -> None:
        """Chiude Claude Code e tutto quello che ha lanciato: se è partito da uno script, chi lavora è un
        figlio."""
        with self._blocco:
            if self._processo is None:
                self._perche = self._perche or perche
                return
            if self._processo.poll() is not None:
                return
            self._perche = self._perche or perche
            try:
                p = psutil.Process(self._processo.pid)
                tutti = [*p.children(recursive=True), p]
            except psutil.Error:
                tutti = []
            for q in tutti:
                try:
                    q.kill()
                except psutil.Error:
                    pass
            psutil.wait_procs(tutti, timeout=5)

    def _leggi(self, evento: dict, esito: Esito) -> None:
        tipo = evento.get("type")
        if tipo == "system" and evento.get("subtype") == "init":
            esito.modello = evento.get("model")
            server = {s.get("name"): s.get("status") for s in evento.get("mcp_servers", [])}
            self.su_evento("avvio", {"modello": esito.modello, "server": server,
                                     "strumenti": evento.get("tools", [])})
            if self.mcp_url and server.get("incastro") in (None, "failed", "needs-auth"):
                self._chiudi(SCOLLEGATO)        # senza strumenti inventerebbe le risposte
        elif tipo == "assistant":
            for blocco in evento.get("message", {}).get("content", []):
                if blocco.get("type") == "text" and blocco.get("text", "").strip():
                    self.su_evento("testo", {"testo": blocco["text"].strip()})
                elif blocco.get("type") == "thinking" and blocco.get("thinking", "").strip():
                    self.su_evento("pensiero", {"testo": blocco["thinking"].strip()})
                elif blocco.get("type") == "tool_use":
                    self.su_evento("strumento", {"nome": blocco.get("name", "").replace("mcp__incastro__", ""),
                                                 "argomenti": blocco.get("input", {})})
        elif tipo == "rate_limit_event":
            info = evento.get("rate_limit_info") or {}
            if info.get("status") == "rejected" and isinstance(info.get("resetsAt"), (int, float)):
                esito.riapre = float(info["resetsAt"])
        elif tipo == "result":
            esito.testo = evento.get("result") or ""
            esito.turni = evento.get("num_turns", 0)
            esito.secondi = evento.get("duration_ms", 0) / 1000
            uso = evento.get("usage", {})
            esito.token = {"ingresso": uso.get("input_tokens", 0), "cache_letti": uso.get("cache_read_input_tokens", 0),
                           "cache_scritti": uso.get("cache_creation_input_tokens", 0),
                           "uscita": uso.get("output_tokens", 0)}
            if evento.get("is_error"):
                esito.errore = esito.testo or evento.get("subtype") or "errore"

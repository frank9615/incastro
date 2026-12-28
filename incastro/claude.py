"""Lancia Claude Code e ne segue il lavoro riga per riga.

Usa il programma `claude` già installato e il suo accesso (l'abbonamento dell'utente): nessuna
chiave API. Le impostazioni personali non vengono caricate, così gli hook dell'utente (voce,
notifiche, diari) non scattano per il lavoro dell'app.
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
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

MODELLO = "claude-opus-5-6"
_SENZA_FINESTRA = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class ClaudeNonDisponibile(RuntimeError):
    pass


def _versione(testo: str) -> tuple[int, ...]:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", testo)
    return tuple(map(int, m.groups())) if m else (0,)


def ambiente() -> dict[str, str]:
    """L'ambiente per Claude Code, ripulito.

    Via le variabili di un'eventuale sessione di Claude da cui è partita l'app, e via le chiavi
    API: farebbero pagare a consumo invece di usare l'abbonamento.
    """
    tieni = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH"}
    via = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL"}
    return {k: v for k, v in os.environ.items()
            if k in tieni or not (k.startswith("CLAUDE") or k in via or k == "AI_AGENT")}


def trova() -> tuple[str, tuple[int, ...]]:
    """Il Claude Code più recente fra quelli installati (terminale, estensioni degli editor)."""
    casa = Path.home()
    eseguibile = "claude.exe" if sys.platform == "win32" else "claude"
    candidati = [shutil.which("claude"), casa / ".local/bin" / eseguibile]
    for editor in (".vscode", ".vscode-insiders", ".cursor", ".windsurf"):
        candidati += (casa / editor / "extensions").glob(
            f"anthropic.claude-code-*/resources/native-binary/{eseguibile}")
    migliore: tuple[str, tuple[int, ...]] | None = None
    visti = set()
    for c in candidati:
        if not c or not Path(c).exists() or str(Path(c).resolve()) in visti:
            continue
        visti.add(str(Path(c).resolve()))
        try:
            uscita = subprocess.run([str(c), "--version"], capture_output=True, text=True, timeout=20,
                                    encoding="utf-8", errors="replace", creationflags=_SENZA_FINESTRA,
                                    env=ambiente()).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        v = _versione(uscita)
        if migliore is None or v > migliore[1]:
            migliore = (str(c), v)
    if migliore is None:
        raise ClaudeNonDisponibile("Claude Code non è installato su questo computer.")
    return migliore


def stato() -> dict:
    """Che cosa mostrare nell'app: trovato, versione, accesso fatto, tipo di abbonamento."""
    try:
        eseguibile, versione = trova()
    except ClaudeNonDisponibile as e:
        return {"trovato": False, "accesso": False, "errore": str(e)}
    esito = {"trovato": True, "versione": ".".join(map(str, versione)), "accesso": False}
    try:
        uscita = subprocess.run([eseguibile, "auth", "status"], capture_output=True, text=True, timeout=30,
                                encoding="utf-8", errors="replace", creationflags=_SENZA_FINESTRA,
                                env=ambiente()).stdout
        dati = json.loads(uscita)
        esito.update(accesso=bool(dati.get("loggedIn")), abbonamento=dati.get("subscriptionType"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        esito["errore"] = "Non riesco a leggere lo stato dell'accesso a Claude Code."
    return esito


@dataclass
class Esito:
    testo: str = ""
    errore: str | None = None
    struttura: dict | None = None
    modello: str | None = None
    turni: int = 0
    secondi: float = 0.0
    token: dict = field(default_factory=dict)


class Lavoro:
    """Una sessione di Claude Code al lavoro sul puzzle."""

    def __init__(self, richiesta: str, *, sistema: str, mcp_url: str | None = None, chiave: str = "",
                 modello: str = MODELLO, impegno: str = "medium", max_turni: int = 60,
                 schema: dict | None = None,
                 su_evento: Callable[[str, dict], None] | None = None):
        self.richiesta, self.sistema = richiesta, sistema
        self.mcp_url, self.chiave = mcp_url, chiave
        self.modello, self.impegno, self.max_turni, self.schema = modello, impegno, max_turni, schema
        self.su_evento = su_evento or (lambda tipo, dati: None)
        self._processo: subprocess.Popen | None = None
        self._fermato = threading.Event()

    def comando(self, eseguibile: str) -> list[str]:
        c = [eseguibile, "-p", "--output-format", "stream-json", "--verbose",
             "--model", self.modello, "--effort", self.impegno, "--max-turns", str(self.max_turni),
             "--setting-sources", "", "--strict-mcp-config", "--tools", "",
             "--disable-slash-commands", "--no-session-persistence",
             "--system-prompt", self.sistema]
        if self.mcp_url:
            configurazione = {"mcpServers": {"incastro": {
                "type": "http", "url": self.mcp_url, "headers": {"Authorization": f"Bearer {self.chiave}"}}}}
            c += ["--mcp-config", json.dumps(configurazione), "--allowedTools", "mcp__incastro"]
        if self.schema:
            c += ["--json-schema", json.dumps(self.schema)]
        return c

    def esegui(self) -> Esito:
        eseguibile, _ = trova()
        esito = Esito()
        with tempfile.TemporaryDirectory(prefix="incastro-claude-", ignore_cleanup_errors=True) as cartella, \
                tempfile.TemporaryFile() as errori:
            env = ambiente() | {"MAX_MCP_OUTPUT_TOKENS": "60000", "MCP_TIMEOUT": "120000"}
            self._processo = subprocess.Popen(
                self.comando(eseguibile), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errori,
                cwd=cartella, env=env, creationflags=_SENZA_FINESTRA, encoding="utf-8", errors="replace")
            try:
                self._processo.stdin.write(self.richiesta)
                self._processo.stdin.close()
            except OSError:
                pass  # è già uscito: il motivo si legge sotto
            for riga in self._processo.stdout:
                try:
                    evento = json.loads(riga)
                except ValueError:
                    continue
                self._leggi(evento, esito)
            codice = self._processo.wait()
            if self._fermato.is_set():
                esito.errore = "fermato"
            elif codice != 0 and not esito.errore:
                errori.seek(0)
                dettaglio = errori.read().decode("utf-8", "replace").strip()[-600:]
                esito.errore = dettaglio or f"Claude Code è uscito con codice {codice}"
        return esito

    def ferma(self):
        self._fermato.set()
        if self._processo and self._processo.poll() is None:
            self._processo.terminate()

    def _leggi(self, evento: dict, esito: Esito):
        tipo = evento.get("type")
        if tipo == "system" and evento.get("subtype") == "init":
            esito.modello = evento.get("model")
            server = {s.get("name"): s.get("status") for s in evento.get("mcp_servers", [])}
            self.su_evento("avvio", {"modello": esito.modello, "server": server,
                                     "strumenti": evento.get("tools", [])})
        elif tipo == "assistant":
            for blocco in evento.get("message", {}).get("content", []):
                if blocco.get("type") == "text" and blocco.get("text", "").strip():
                    self.su_evento("testo", {"testo": blocco["text"].strip()})
                elif blocco.get("type") == "thinking" and blocco.get("thinking", "").strip():
                    self.su_evento("pensiero", {"testo": blocco["thinking"].strip()})
                elif blocco.get("type") == "tool_use":
                    self.su_evento("strumento", {"nome": blocco.get("name", "").replace("mcp__incastro__", ""),
                                                 "argomenti": blocco.get("input", {})})
        elif tipo == "result":
            esito.testo = evento.get("result") or ""
            esito.struttura = evento.get("structured_output")
            esito.turni = evento.get("num_turns", 0)
            esito.secondi = evento.get("duration_ms", 0) / 1000
            uso = evento.get("usage", {})
            esito.token = {"ingresso": uso.get("input_tokens", 0), "cache_letti": uso.get("cache_read_input_tokens", 0),
                           "cache_scritti": uso.get("cache_creation_input_tokens", 0),
                           "uscita": uso.get("output_tokens", 0)}
            if evento.get("is_error"):
                esito.errore = esito.testo or evento.get("subtype") or "errore"

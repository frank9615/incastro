"""Incastro sul computer: accende il server e gli apre una finestra. `python -m incastro`.

Qui in cima si importa solo roba leggera: le librerie dei conti ci mettono qualche secondo, e intanto la finestra
è già lì.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import html
import http.client
import json
import logging
import logging.handlers
import multiprocessing
import os
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from . import casa

if TYPE_CHECKING:
    import webview

    from .server import Server

log = logging.getLogger("incastro")

WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
COPIA = "in-corso.json"         # nella cartella dei dati: chi la sta usando, e su che porta risponde
ATTESA = 20.0                   # secondi per farsi rispondere dalla copia già aperta, che magari si sta chiudendo
SOLO = 60.0                     # senza finestra: dopo tanti secondi senza una pagina aperta si è finito
SFONDO = "#dde3e4"
PAROLE = {
    "global.quitConfirmation": "Vuoi chiudere Incastro?", "global.ok": "OK", "global.quit": "Esci",
    "global.cancel": "Annulla", "global.saveFile": "Salva", "windows.fileFilter.allFiles": "Tutti i file",
    "windows.fileFilter.otherFiles": "Altri file", "cocoa.menu.about": "Informazioni su", "cocoa.menu.services": "Servizi",
    "cocoa.menu.view": "Vista", "cocoa.menu.edit": "Modifica", "cocoa.menu.hide": "Nascondi",
    "cocoa.menu.hideOthers": "Nascondi altre", "cocoa.menu.showAll": "Mostra tutte", "cocoa.menu.quit": "Esci da",
    "cocoa.menu.fullscreen": "A tutto schermo", "cocoa.menu.cut": "Taglia", "cocoa.menu.copy": "Copia",
    "cocoa.menu.paste": "Incolla", "cocoa.menu.selectAll": "Seleziona tutto",
}
_FOGLIO = """<!doctype html><html lang="it"><meta charset="utf-8"><title>Incastro</title><style>
html, body { height: 100%%; margin: 0; background: %s; color: #18242b; font: 17px/1.5 "Segoe UI", system-ui, sans-serif }
body { display: grid; place-content: center; justify-items: center; gap: 12px; text-align: center; padding: 0 5%% }
svg { width: 84px; animation: su 1.4s ease-in-out infinite alternate }
@keyframes su { from { opacity: .35 } } @media (prefers-reduced-motion: reduce) { svg { animation: none } }
h1 { font-size: 26px; margin: 0 } p { max-width: 34em; margin: 0 } code { user-select: all }
</style><body>%s"""
_GUASTO = """<h1>Incastro non riesce a partire</h1>
<p>Chiudi questa finestra e riprova. Se succede ancora, riavvia il computer. I tuoi puzzle sono al loro posto.</p>
<p>Il motivo è scritto in <code>%s</code></p>"""


class Incastro:
    """Una copia dell'app: il server, e la finestra in cui si vede (o il browser, se la finestra non si può aprire)."""

    def __init__(self, cartella: Path, porta: int | None, blocco: int):
        self.cartella, self.porta, self._blocco = cartella, porta, blocco
        self.server: Server | None = None
        self._finestra: webview.Window | None = None
        self._maniglia = 0          # la finestra come la chiama Windows

    def accendi(self) -> Server:
        from . import rete
        from .server import Server, crea
        self.server = Server(crea(self.cartella), rete.PORTA if self.porta is None else self.porta).avvia()
        os.lseek(self._blocco, 0, os.SEEK_SET)
        os.write(self._blocco, json.dumps({"pid": os.getpid(), "porta": self.server.porta}).encode())
        log.info("acceso sulla porta %d", self.server.porta)
        return self.server

    def nella_finestra(self) -> bool:
        """Apre la finestra e torna quando la si chiude. Falso se non si può aprire."""
        try:
            import webview
            webview.settings["ALLOW_DOWNLOADS"] = True
            schermo_w, schermo_h = _schermo()
            w, h = int(min(1440, 0.92 * schermo_w)), int(min(940, 0.86 * schermo_h))
            f = self._finestra = webview.create_window(
                "Incastro", html=_FOGLIO % (SFONDO, _disegno()), width=w, height=h, x=int(schermo_w - w) // 2,
                y=int(schermo_h - h) // 3, min_size=(min(w, 960), min(h, 640)), background_color=SFONDO, text_select=True)
            aperta, chiusa = threading.Event(), threading.Event()
            f.events.initialized += lambda renderer: renderer != "mshtml"       # il vecchio Explorer non sa leggere la pagina
            f.events.shown += aperta.set
            f.events.closed += chiusa.set
            riempi = threading.Thread(target=self._riempi, args=(f, aperta, chiusa), name="avvio", daemon=True)
            riempi.start()
            if MAC:
                _sul_mac(self.spegni)
            icona = Path(__file__).parents[1] / "impacchetta/icona/incastro.ico"    # il programma impacchettato ha la sua
            webview.start(private_mode=False, storage_path=str(self.cartella / "finestra"), localization=PAROLE,
                          icon=str(icona) if icona.exists() else None)
        except Exception:
            log.exception("la finestra non si apre")
            return False
        si_vedeva = aperta.is_set() and self._finestra is not None
        chiusa.set()
        aperta.set()
        riempi.join()
        return si_vedeva

    def _riempi(self, f: webview.Window, aperta: threading.Event, chiusa: threading.Event) -> None:
        """Appena la finestra si vede accende il server, poi ci mette la pagina."""
        aperta.wait()
        if WINDOWS and not chiusa.is_set():
            self._maniglia = f.native.Handle.ToInt64()
            _barra_chiara(self._maniglia)
        try:
            server = self.accendi()
        except Exception:
            log.exception("il server non parte")
            if not chiusa.is_set():
                f.load_html(_FOGLIO % (SFONDO, _GUASTO % html.escape(str(self.cartella / "incastro.log"))))
            return
        server.servizio.finestra = self.davanti
        if chiusa.is_set():
            return
        if f.events.loaded.wait(30):
            f.load_url(server.apertura)
        else:
            log.error("la finestra resta vuota: si passa al browser")
            self._finestra = None
            f.destroy()

    def davanti(self) -> bool:
        """Porta la finestra davanti alle altre, com'era. Falso se non c'è più."""
        if not WINDOWS:
            self._finestra.restore()
            self._finestra.show()
            return True
        u, finestra = ctypes.windll.user32, ctypes.c_void_p(self._maniglia)
        if not u.IsWindow(finestra):
            return False
        if u.IsIconic(finestra):
            u.ShowWindow(finestra, 9)       # SW_RESTORE: se era a tutto schermo ci torna
        u.SetForegroundWindow(finestra)
        return True

    def nel_browser(self) -> None:
        """Il ripiego: la pagina si apre nel browser, e quando non la guarda più nessuno il programma finisce."""
        s = (self.server or self.accendi()).servizio
        s.finestra = None
        webbrowser.open(self.server.apertura)
        ultima = time.monotonic() + SOLO        # la prima volta il browser può metterci di più
        while time.monotonic() - ultima < SOLO:
            time.sleep(1)
            if s.eventi.pagine or s.motore.lavori:
                ultima = max(ultima, time.monotonic())

    def senza_finestra(self) -> None:
        print(f"Incastro è acceso: {self.accendi().apertura}\nPer spegnerlo premi Ctrl+C.", flush=True)
        while True:
            time.sleep(1)

    def spegni(self) -> None:
        """Ferma tutto quello che è partito da qui: non deve restare acceso niente."""
        if self.server and not self.server.ferma():
            log.error("il server non si è fermato in tempo")
        import psutil
        figli = []
        for p in psutil.Process().children(recursive=True):
            with contextlib.suppress(psutil.Error):
                # solo quelli dei conti: un browser aperto da un link resta, WebView2 se ne va da sé quando finiamo
                if p.name().lower() == Path(sys.executable).name.lower():
                    figli.append(p)
        for p in psutil.wait_procs(figli, timeout=1.5)[1]:
            with contextlib.suppress(psutil.Error):
                p.kill()


# --- una copia alla volta ------------------------------------------------------------------------------------

def _una_sola(cartella: Path, finestra: bool) -> int | None:
    """Il blocco sulla cartella dei dati: due copie insieme si pesterebbero i piedi. Se c'è già una copia aperta le si
    chiede di farsi avanti e si torna None."""
    file = os.open(cartella / COPIA, os.O_RDWR | os.O_CREAT, 0o600)
    fine = time.monotonic() + ATTESA
    while not _blocca(file):
        if _bussa(cartella, finestra):
            os.close(file)
            return None
        if time.monotonic() > fine:
            raise TimeoutError
        time.sleep(0.3)         # sta ancora partendo, oppure si sta chiudendo
    os.ftruncate(file, 0)
    return file


def _blocca(file: int) -> bool:
    """Vero se nessun altro lo tiene. Il sistema lo libera da solo, anche se il programma sparisce di colpo."""
    try:
        if WINDOWS:
            import msvcrt
            os.lseek(file, 1 << 30, os.SEEK_SET)        # lontano da quello che c'è scritto, che gli altri devono leggere
            msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _bussa(cartella: Path, finestra: bool) -> bool:
    """Chiede alla copia già aperta di mostrarsi. Falso se non risponde ancora, o non più."""
    try:
        altra = json.loads((cartella / COPIA).read_text(encoding="utf-8"))
        chiave = json.loads((cartella / "impostazioni.json").read_text(encoding="utf-8"))["chiave"]
        apertura = f"http://127.0.0.1:{altra['porta']}/?k={chiave}"
        if not finestra:
            print(f"Incastro è già acceso: {apertura}", flush=True)
            return True
        if WINDOWS:     # solo chi è stato appena aperto può portare avanti una finestra: il permesso passa a lei
            ctypes.windll.user32.AllowSetForegroundWindow(altra["pid"])
        c = http.client.HTTPConnection("127.0.0.1", altra["porta"], timeout=5)
        with contextlib.closing(c):
            c.request("POST", "/api/finestra", b"{}", {"X-Chiave": chiave, "Content-Type": "application/json"})
            r = c.getresponse()
            if r.status != 200:
                return False
            ce_l_ha = json.loads(r.read())["finestra"]
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return False
    if not ce_l_ha:
        webbrowser.open(apertura)
    return True


# --- pezzi piccoli ---------------------------------------------------------------------------------------------

def _schermo() -> tuple[float, float]:
    """Quanto è grande lo schermo principale, nei punti con cui si misurano le finestre."""
    if WINDOWS:
        u = ctypes.windll.user32
        return tuple(u.GetSystemMetrics(k) * 96 / u.GetDpiForSystem() for k in (0, 1))
    import webview
    s = webview.screens[0]
    return s.width, s.height


def _barra_chiara(finestra: int) -> None:
    """La barra del titolo dello stesso colore della testata: l'app è chiara anche quando Windows è scuro."""
    for cosa, valore in ((20, 0), (35, 0xF6F7F5), (36, 0x2B2418)):      # scura?, sfondo, testo (blu, verde, rosso)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(finestra), cosa, ctypes.byref(ctypes.c_int(valore)), 4)


def _sul_mac(spegni: Callable[[], None]) -> None:
    """Quello che sul Mac la finestra non fa da sola."""
    import AppKit
    from webview.platforms import cocoa

    class ScaricaIncastro(AppKit.NSObject):
        """Chiede dove salvare un file. Su uno che c'è già il Mac non scrive, nemmeno dopo «Sostituisci», e non lo dice:
        resterebbe la guida vecchia."""

        def download_decideDestinationUsingResponse_suggestedFilename_completionHandler_(self, scarico, risposta, nome, vai):
            p = AppKit.NSSavePanel.savePanel()
            p.setDirectoryURL_(AppKit.NSURL.fileURLWithPath_(str(Path.home() / "Downloads")))
            p.setNameFieldStringValue_(nome)
            dove = p.URL() if p.runModal() == AppKit.NSModalResponseOK else None
            if dove is not None:
                Path(dove.path()).unlink(missing_ok=True)
            vai(dove)

    cocoa.BrowserView.DownloadDelegate = ScaricaIncastro
    # l'app è chiara anche quando il Mac è scuro: allora anche la barra del titolo
    cocoa.BrowserView.app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameAqua))
    # con «Esci» il programma finisce lì, senza tornare in `nella_finestra`
    AppKit.NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
        AppKit.NSApplicationWillTerminateNotification, None, None, lambda _: spegni())


def _disegno() -> str:
    try:
        return (Path(__file__).parent / "web/icona.svg").read_text(encoding="utf-8")
    except OSError:
        return ""


def _avvisa(frase: str) -> None:
    """Un messaggio quando non c'è una finestra in cui scriverlo."""
    if WINDOWS:
        ctypes.windll.user32.MessageBoxW(None, frase, "Incastro", 0x10030)      # segno di attenzione, davanti a tutto
    elif MAC:
        subprocess.run(["osascript", "-e", f'display alert "Incastro" message {json.dumps(frase, ensure_ascii=False)}'],
                       check=False)
    else:
        print(frase, file=sys.stderr)


def _diario(cartella: Path, anche_qui: bool) -> None:
    """Quello che va storto resta scritto: serve quando chi usa l'app sa dire solo che non va."""
    file = logging.handlers.RotatingFileHandler(cartella / "incastro.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    terminale = logging.StreamHandler()
    terminale.setLevel(logging.WARNING)
    logging.basicConfig(level=logging.WARNING, handlers=[file, *[terminale] * anche_qui])
    log.setLevel(logging.INFO)
    logging.captureWarnings(True)
    threading.excepthook = lambda a: log.error("errore nel thread %s", a.thread and a.thread.name,
                                               exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def _avvia(argomenti: list[str] | None) -> int:
    p = argparse.ArgumentParser(prog="incastro", description="Risolve i puzzle dalle foto dei pezzi e guida a montarli.")
    p.add_argument("--senza-finestra", action="store_true", help="accende solo il server e scrive l'indirizzo da aprire")
    p.add_argument("--porta", type=int, help="la porta su cui rispondere (di solito 8377; 0: una libera)")
    p.add_argument("--cartella", type=Path, help="dove tenere i puzzle, al posto della cartella dei dati")
    o = p.parse_args(argomenti)
    di = (lambda frase: print(frase, file=sys.stderr)) if o.senza_finestra else _avvisa
    cartella = (o.cartella or casa()).absolute()
    os.environ["INCASTRO_CASA"] = str(cartella)
    try:
        cartella.mkdir(parents=True, exist_ok=True)
        _diario(cartella, anche_qui=o.senza_finestra)
        blocco = _una_sola(cartella, not o.senza_finestra)
    except TimeoutError:
        di("Incastro è già aperto, ma non risponde. Aspetta un momento e riprova; se non basta, riavvia il computer.")
        return 1
    except OSError as e:
        di(f"Non riesco a scrivere nella cartella dei puzzle:\n{cartella}\n\nControlla che sul disco ci sia spazio, poi riprova.\n({e})")
        return 1
    if blocco is None:
        return 0
    if WINDOWS:     # lo cerca l'installatore, che con l'app aperta non può aggiornarla né toglierla
        ctypes.windll.kernel32.CreateMutexW(None, False, "it.diluxon.incastro")
    app = Incastro(cartella, o.porta, blocco)
    try:
        if o.senza_finestra:
            for s in (signal.SIGTERM, getattr(signal, "SIGBREAK", signal.SIGTERM)):
                signal.signal(s, signal.default_int_handler)
            app.senza_finestra()
        elif not app.nella_finestra():
            app.nel_browser()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        log.exception("Incastro si ferma")
        di(f"Incastro si è fermato per un errore. Riaprilo: i tuoi puzzle sono al loro posto.\n({e})")
        return 1
    finally:
        app.spegni()
    return 0


def main(argomenti: list[str] | None = None) -> None:
    multiprocessing.freeze_support()
    if WINDOWS and not getattr(sys, "frozen", False):       # se no nella barra si confonde con gli altri programmi in Python
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("it.diluxon.incastro")
    codice = _avvia(argomenti)
    logging.shutdown()
    for f in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            f.flush()
    os._exit(codice)        # le librerie della finestra lasciano dei thread che non finiscono mai


if __name__ == "__main__":
    main()

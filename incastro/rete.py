"""La strada per le pagine: le porte su cui si ascolta, l'indirizzo sulla rete di casa, il codice QR.

Un computer ha spesso più indirizzi: VPN, macchine virtuali, contenitori. Il telefono arriva solo su
quello della scheda di rete vera, e se si mostra il codice sbagliato non si collega niente.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import ipaddress
import logging
import os
import re
import socket
import sys
from collections.abc import Callable
from functools import lru_cache

import psutil
import segno
import uvicorn
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp

log = logging.getLogger("incastro.rete")

QUI = "127.0.0.1"
PORTA = 8377
CONTROLLO = 20.0        # secondi fra un'occhiata e l'altra alla rete, mentre si usa il telefono
CONGEDO = 1.0           # secondi che una pagina ha per prendersi l'ultima risposta quando si chiude
_FINTE = re.compile(r"vethernet|wsl|hyper-?v|docker|podman|virtualbox|vbox|vmware|vmnet|virbr|loopback|bluetooth"
                    r"|^(lo|br-|bridge|veth|awdl|llw|anpi|p2p|cni|flannel)", re.IGNORECASE)
_VPN = re.compile(r"vpn|nordlynx|wireguard|proton|mullvad|surfshark|cyberghost|windscribe|anyconnect|cisco|forti"
                  r"|globalprotect|zscaler|warp|softether|^(tun|tap|utun|wg|ppp|ipsec)\d*", re.IGNORECASE)
# queste uniscono computer lontani e di solito lasciano stare la rete di casa
_LONTANE = re.compile(r"tailscale|zerotier|hamachi|radmin|netbird", re.IGNORECASE)
_VERE = re.compile(r"ethernet|wi-?fi|wireless|senza fili|^(en|eth|wl)", re.IGNORECASE)


def _schede() -> list[tuple[str, str]]:
    """(nome, indirizzo) delle schede di rete accese."""
    stato, fuori = psutil.net_if_stats(), []
    for nome, indirizzi in psutil.net_if_addrs().items():
        if nome in stato and stato[nome].isup:
            fuori += [(nome, a.address) for a in indirizzi if a.family == socket.AF_INET]
    return [(n, a) for n, a in fuori if not (ipaddress.ip_address(a).is_loopback or ipaddress.ip_address(a).is_link_local)]


def _uscita() -> str | None:
    """L'indirizzo con cui questo computer va su internet (non parte nessun pacchetto)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("1.1.1.1", 53))
            return s.getsockname()[0]
        except OSError:
            return None


def guarda() -> tuple[str | None, str | None]:
    """(indirizzo sulla rete di casa, nome della VPN accesa): None quello che non c'è.

    La variabile INCASTRO_RETE lo decide a mano: 127.0.0.2 nelle prove, così Windows non chiede permessi."""
    if os.environ.get("INCASTRO_RETE"):
        return os.environ["INCASTRO_RETE"], None
    schede, uscita = _schede(), _uscita()
    migliore, voto = None, -1
    for nome, a in schede:
        if _FINTE.search(nome) or _VPN.search(nome) or _LONTANE.search(nome):
            continue
        v = 4 * (a == uscita) + 2 * bool(_VERE.search(nome)) + a.startswith("192.168.") + ipaddress.ip_address(a).is_private
        if v > voto:
            migliore, voto = a, v
    vpn = next((n for n, _ in schede if _VPN.search(n)), None)
    if vpn is None and uscita != migliore:      # tutto il traffico passa da una scheda che non è quella di casa
        vpn = next((n for n, a in schede if a == uscita and not _FINTE.search(n)), None)
    return migliore, vpn


def _reti_in_uso() -> int:
    """Che tipo di reti sta usando Windows: 1 dominio, 2 privata, 4 pubblica, anche sommate."""
    import ctypes
    import uuid

    def nome(testo: str) -> ctypes.Array:
        return ctypes.create_string_buffer(uuid.UUID(testo).bytes_le, 16)
    ole, muro, quali = ctypes.windll.ole32, ctypes.c_void_p(), ctypes.c_long()
    inizio = ole.CoInitializeEx(None, 0)
    try:        # INetFwPolicy2.CurrentProfileTypes: è l'ottava voce della sua tabella
        if ole.CoCreateInstance(nome("E2B3C97F-6AE1-41AC-817A-F6F92166D7DD"), None, 1,
                                nome("98325047-C671-4174-8D81-DEFCD3F03186"), ctypes.byref(muro)):
            return 7
        voci = ctypes.cast(ctypes.cast(muro, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        male = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(voci[7])(muro, ctypes.addressof(quali))
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(voci[2])(muro)      # Release
        return 7 if male else quali.value
    finally:
        if inizio >= 0:
            ole.CoUninitialize()


def bloccato_da_windows() -> bool:
    """Vero se Windows ha una regola che chiude la porta a questo programma, per una delle reti di adesso. La crea chi,
    alla domanda sul permesso, risponde Annulla: dopo non chiede più, e il telefono non si collega senza un perché."""
    if sys.platform != "win32":
        return False
    import winreg
    io_sono, tipi = os.path.normcase(psutil.Process().exe()), {"Domain": 1, "Private": 2, "Public": 4}
    dove = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, dove) as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                regola = str(winreg.EnumValue(k, i)[1])
                if "|Action=Block|" not in regola or "|Active=TRUE|" not in regola or "|Dir=In|" not in regola:
                    continue
                programma = re.search(r"\|App=([^|]+)", regola)
                if programma and os.path.normcase(os.path.expandvars(programma[1])) == io_sono:
                    per = sum(tipi.get(t, 0) for t in set(re.findall(r"\|Profile=(\w+)", regola))) or 7
                    if per & _reti_in_uso():
                        return True
    except OSError:
        return False    # senza poter leggere le regole non si accusa nessuno
    return False


def avviso(indirizzo: str | None, vpn: str | None) -> str | None:
    """Una frase se qualcosa può impedire al telefono di collegarsi."""
    if indirizzo is None:
        return ("Questo computer non è collegato a una rete. Accendi il Wi-Fi o attacca il cavo: il codice compare "
                "da solo.")
    if vpn:
        return f"È accesa una VPN ({vpn}) che può bloccare il telefono. Se non si collega, spegnila mentre usi Incastro."
    if bloccato_da_windows():
        return ("Se il telefono non si collega è Windows che non lo lascia entrare. Cerca «Consenti app tramite Windows "
                "Firewall» nel menu Start, trova Incastro nell'elenco e spunta le caselle Privata e Pubblica.")
    return None


def ascolta(indirizzo: str, preferita: int = PORTA, tentativi: int = 12) -> socket.socket:
    """Prende la porta preferita, o la prima libera dopo. Le connessioni arrivano solo quando qualcuno la usa."""
    ultimo = None
    for porta in [*range(preferita, preferita + tentativi), 0]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if os.name != "nt":     # su Windows vorrebbe dire rubare la porta a un altro programma
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((indirizzo, porta))
            return s
        except OSError as e:
            s.close()
            ultimo = e
    raise OSError(f"nessuna porta libera su {indirizzo}") from ultimo


@lru_cache(maxsize=8)
def qr(testo: str) -> str:
    """Il codice da inquadrare, come SVG: scuro su chiaro e col suo margine, se no i telefoni non lo leggono."""
    f = io.BytesIO()
    segno.make(testo, error="m", micro=False).save(f, kind="svg", border=4, dark="#18242b", light="#ffffff",
                                                   xmldecl=False, svgns=True, omitsize=True, nl=False)
    return f.getvalue().decode()


class Ascolto(uvicorn.Server):
    """Risponde alle pagine su una porta già presa. Gira in un thread qualsiasi e non tocca segnali né console."""

    def __init__(self, app: ASGIApp, presa: socket.socket, congeda: Callable[[], None], principale: bool):
        super().__init__(uvicorn.Config(
            app, http="h11", ws="none", lifespan="on" if principale else "off", log_config=None, access_log=False,
            server_header=False, proxy_headers=False, timeout_keep_alive=30, timeout_graceful_shutdown=4))
        self.presa, self._congeda = presa, congeda

    def capture_signals(self) -> contextlib.AbstractContextManager:
        return contextlib.nullcontext()

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        self._congeda()     # i flussi degli eventi non finiscono da soli, e finché ce n'è uno aperto non ci si ferma
        taglio = asyncio.get_running_loop().call_later(CONGEDO, self._taglia)
        try:
            await super().shutdown(sockets)
        finally:
            taglio.cancel()

    def _taglia(self) -> None:
        """Un telefono uscito dalla stanza non legge più: senza questo lo si aspetterebbe fino in fondo."""
        for c in list(self.server_state.connections):
            c.transport.abort()

    async def gira(self) -> None:
        await self.serve(sockets=[self.presa])


class Telefono:
    """La porta sulla rete di casa: c'è solo da quando qualcuno vuole usare il telefono (è lì che Windows chiede
    il permesso). Se il computer cambia rete, la porta si sposta da sola sull'indirizzo nuovo."""

    def __init__(self, app: ASGIApp, congeda: Callable[[], None], cambiato: Callable[[], None], fisso: str | None = None):
        self._app, self._congeda, self._cambiato, self._fisso = app, congeda, cambiato, fisso
        self.preferita = PORTA
        self.acceso = False
        self.indirizzo: str | None = None       # dove si ascolta adesso
        self.porta: int | None = None
        self.avviso: str | None = None
        self._ascolto: Ascolto | None = None
        self._compito: asyncio.Task | None = None
        self._guardia: asyncio.Task | None = None
        self._blocco = asyncio.Lock()

    async def accendi(self) -> None:
        async with self._blocco:
            await self._apri()
            self.acceso = True
            if self._guardia is None:
                self._guardia = asyncio.create_task(self._sorveglia())

    async def spegni(self) -> None:
        async with self._blocco:
            self.acceso, self.avviso = False, None
            if self._guardia is not None:
                self._guardia.cancel()
                self._guardia = None
            await self._chiudi()

    async def _apri(self) -> None:
        """Ascolta sull'indirizzo di adesso; se la porta è già lì non la tocca."""
        indirizzo, vpn = (self._fisso, None) if self._fisso else await run_in_threadpool(guarda)
        self.avviso = await run_in_threadpool(avviso, indirizzo, vpn)
        viva = self._ascolto is not None and not self._compito.done() and self._ascolto.presa.fileno() != -1
        if viva and indirizzo == self.indirizzo:
            return
        await self._chiudi()
        if indirizzo is None:
            return
        presa = ascolta(indirizzo, self.preferita)
        ascolto = Ascolto(self._app, presa, self._congeda, principale=False)
        compito = asyncio.create_task(ascolto.gira())
        while not ascolto.started and not compito.done():
            await asyncio.sleep(0.01)
        if compito.done():
            raise OSError("la porta per il telefono non si apre") from compito.exception()
        self._ascolto, self._compito = ascolto, compito
        self.indirizzo, self.porta = presa.getsockname()

    async def _chiudi(self) -> None:
        if self._ascolto is not None:
            self._ascolto.should_exit = True
            await asyncio.wait({self._compito}, timeout=8)
        self._ascolto = self._compito = self.indirizzo = self.porta = None

    async def _sorveglia(self) -> None:
        while True:
            await asyncio.sleep(CONTROLLO)
            prima = self.indirizzo, self.avviso
            async with self._blocco:
                try:
                    await self._apri()
                except OSError:
                    log.exception("porta per il telefono")
            if (self.indirizzo, self.avviso) != prima:
                self._cambiato()

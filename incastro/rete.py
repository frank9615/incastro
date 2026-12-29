"""La strada per il telefono: l'indirizzo di questo computer sulla rete di casa, la porta, il codice QR.

Un computer ha spesso più indirizzi: VPN, macchine virtuali, contenitori. Il telefono arriva solo su
quello della scheda di rete vera, e se si mostra il codice sbagliato non si collega niente.
"""

from __future__ import annotations

import io
import ipaddress
import os
import re
import socket
import sys

import psutil
import segno

QUI = "127.0.0.1"
PORTA = 8377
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
    """(indirizzo sulla rete di casa, nome della VPN accesa): None quello che non c'è."""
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


def bloccato_da_windows() -> bool:
    """Vero se Windows ha una regola che chiude la porta a questo programma: la crea chi, alla domanda sul
    permesso, risponde Annulla. Dopo non chiede più, e il telefono non si collega senza un perché."""
    if sys.platform != "win32":
        return False
    import winreg
    io_sono = os.path.normcase(psutil.Process().exe())
    dove = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, dove) as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                regola = str(winreg.EnumValue(k, i)[1])
                if "|Action=Block|" not in regola or "|Active=TRUE|" not in regola or "|Dir=In|" not in regola:
                    continue
                programma = re.search(r"\|App=([^|]+)", regola)
                if programma and os.path.normcase(os.path.expandvars(programma[1])) == io_sono:
                    return True
    except OSError:
        return False    # senza poter leggere le regole non si accusa nessuno
    return False


def avviso(indirizzo: str | None, vpn: str | None) -> str | None:
    """Una frase se qualcosa può impedire al telefono di collegarsi."""
    if indirizzo is None:
        return "Questo computer non è collegato a una rete: accendi il Wi-Fi o attacca il cavo, poi riprova."
    if vpn:
        return f"È accesa una VPN ({vpn}) che può bloccare il telefono. Se non si collega, spegnila mentre usi Incastro."
    if bloccato_da_windows():
        return ("Windows non lascia entrare il telefono. Apri «Consenti app tramite Windows Firewall», cerca "
                "Incastro e spunta le caselle Privata e Pubblica.")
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


def qr(testo: str) -> str:
    """Il codice da inquadrare, come SVG: scuro su chiaro e col suo margine, se no i telefoni non lo leggono."""
    f = io.BytesIO()
    segno.make(testo, error="m", micro=False).save(f, kind="svg", border=4, dark="#18242b", light="#ffffff",
                                                   xmldecl=False, svgns=True, omitsize=True, nl=False)
    return f.getvalue().decode()

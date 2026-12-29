"""Il progetto su disco: non si perde niente, nemmeno se il computer si spegne o due cose succedono insieme."""

from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import sys
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from incastro import progetto
from incastro.progetto import Archivio, FotoIllegibile, scrivi_dati, scrivi_json

from .attrezzi import BLU, GIALLO, ROSSO, VERDE, immagine, quadri, quarti, simili

DATI = Path(__file__).parent / "dati"


@pytest.fixture
def archivio(tmp_path) -> Archivio:
    return Archivio(tmp_path)


def su_disco(p) -> dict:
    return json.loads(p.file("puzzle.json").read_text(encoding="utf-8"))


# --- scritture ----------------------------------------------------------------------------------

def test_disco_pieno_a_meta_scrittura(archivio, monkeypatch):
    p = archivio.nuovo("Il cervo")
    vera = Path.write_text

    def meta(self, testo, **k):
        vera(self, testo[:len(testo) // 2], **k)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", meta)
    with pytest.raises(OSError, match="No space"), p as d:
        d["nome"] = "Un altro"
    monkeypatch.undo()
    assert su_disco(p)["nome"] == "Il cervo"
    # al riavvio il puzzle c'è, e il mezzo file sparisce
    di_nuovo = Archivio(archivio.cartella.parent)
    di_nuovo.pulisci()
    assert [q.dati["nome"] for q in di_nuovo.elenco()] == ["Il cervo"]
    assert [f.name for f in p.cartella.iterdir()] == ["puzzle.json"]


def test_dati_che_non_si_possono_scrivere(tmp_path):
    f = tmp_path / "x.json"
    scrivi_json(f, {"a": np.arange(3), "b": np.float32(0.5), "c": "però"})
    assert json.loads(f.read_text(encoding="utf-8")) == {"a": [0, 1, 2], "b": 0.5, "c": "però"}
    with pytest.raises(TypeError):
        scrivi_json(f, {"a": object()})
    with pytest.raises(Exception, match="pickle|local"):
        scrivi_dati(tmp_path / "x.pkl", lambda: 0)
    assert json.loads(f.read_text(encoding="utf-8"))["b"] == 0.5
    assert not (tmp_path / "x.pkl").exists()


def test_un_altro_programma_tiene_il_file(tmp_path, monkeypatch):
    """Windows rifiuta di sostituire un file che qualcuno sta leggendo: si riprova, e se non va si dice."""
    f = tmp_path / "x.json"
    scrivi_json(f, 1)
    vera, no = Path.replace, [3]

    def replace(self, dove):
        if no[0]:
            no[0] -= 1
            raise PermissionError(13, "Access is denied")
        return vera(self, dove)

    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(progetto.time, "sleep", lambda s: None)
    scrivi_json(f, 2)
    assert f.read_text() == "2"
    no[0] = 10 ** 6
    with pytest.raises(PermissionError):
        scrivi_json(f, 3)
    assert f.read_text() == "2"
    assert [x.name for x in tmp_path.iterdir()] == ["x.json"]


def test_scrivono_e_leggono_in_tanti(archivio):
    """Quattro mani che aggiungono e due occhi che leggono dal disco: nessuna aggiunta si perde, e sul disco c'è
    sempre un file intero."""
    p = archivio.nuovo("Insieme")
    fine = threading.Event()

    def scrive(chi):
        for k in range(25):
            with p as d:
                d["claude"]["messaggi"].append(f"{chi}-{k}")

    def legge():
        while not fine.is_set():
            with contextlib.suppress(PermissionError):      # Windows, nell'istante dello scambio: chi legge riprova
                su_disco(p)
            p.copia()

    with ThreadPoolExecutor(6) as ex:
        occhi = [ex.submit(legge) for _ in range(2)]
        mani = [ex.submit(scrive, c) for c in "abcd"]
        try:
            for m in mani:
                m.result()
        finally:
            fine.set()
        for o in occhi:
            o.result()
    attesi = {f"{c}-{k}" for c in "abcd" for k in range(25)}
    assert set(p.dati["claude"]["messaggi"]) == set(su_disco(p)["claude"]["messaggi"]) == attesi
    assert len(su_disco(p)["claude"]["messaggi"]) == 100


def test_uno_dentro_l_altro_si_scrive_una_volta(archivio, monkeypatch):
    p, volte = archivio.nuovo("x"), []
    monkeypatch.setattr(progetto, "scrivi_json", lambda f, d: volte.append(json.dumps(d)))
    with p as d:
        d["nome"] = "fuori"
        with p as e:
            e["nome"] = "dentro"
        assert volte == []
    assert len(volte) == 1
    assert '"dentro"' in volte[0]


def test_la_copia_e_una_copia(archivio):
    p = archivio.nuovo("x")
    p.copia()["montaggio"]["messi"].append(3)
    assert p.dati["montaggio"]["messi"] == []
    # e i valori di partenza non passano da un puzzle all'altro
    with p as d:
        d["montaggio"]["messi"].append(5)
    assert archivio.nuovo("y").dati["montaggio"]["messi"] == []


# --- nomi e indirizzi ---------------------------------------------------------------------------

STRANI = ["Il cervo magico", "../../fuori", "C:\\Windows\\x", "CON", "nul.jpg", "a/b\\c:d*e?f\"g<h>i|j", "🧩 però  «sì»", "riga\nsotto",
          "x" * 300, "", "   ", ".", "日本語"]


@pytest.mark.parametrize("nome", STRANI)
def test_nomi_strani(archivio, tmp_path, nome):
    p = archivio.nuovo(nome)
    voce = p.aggiungi_foto(immagine(), nome)
    assert su_disco(p)["nome"] == nome.strip()[:80]
    assert voce["nome"] == nome[:120]
    # il nome sta solo dentro il file: sul disco ci sono cartelle e file col loro codice
    assert [f.name for f in tmp_path.iterdir()] == ["puzzle"]
    assert [f.name for f in archivio.cartella.iterdir()] == [p.id]
    assert sorted(f.name for f in p.cartella.glob("foto/*")) == [f"{voce['id']}.jpg", f"{voce['id']}.mini.jpg"]
    assert Archivio(tmp_path).apri(p.id).dati["foto"][0]["nome"] == nome[:120]


@pytest.mark.parametrize("ident", ["", ".", "..", "../puzzle", "a/b", "a\\b", "ABCD1234", "abc", "a" * 21, "abcd1234", "abcd 123",
                                   "abcd1234\n", "%2e%2e", "abcd\x00123"])
def test_puzzle_che_non_ci_sono(archivio, ident):
    (archivio.cartella / "puzzle.json").write_text("{}")        # anche se lì fuori ci fosse un file da aprire
    with pytest.raises(KeyError):
        archivio.apri(ident)


def test_una_cartella_rovinata_non_nasconde_le_altre(archivio, tmp_path):
    buoni = [archivio.nuovo(n) for n in ("uno", "due")]
    for ident, testo in (("rotto111", '{"nome": "tron'), ("rotto222", ""), ("rotto333", "[]")):
        (archivio.cartella / ident).mkdir()
        (archivio.cartella / ident / "puzzle.json").write_text(testo)
    (archivio.cartella / "vuota111").mkdir()
    di_nuovo = Archivio(tmp_path)
    assert {p.id for p in di_nuovo.elenco()} == {p.id for p in buoni}


def test_i_file_di_una_versione_vecchia_si_aprono(archivio):
    c = archivio.cartella / "vecchio1"
    c.mkdir()
    (c / "puzzle.json").write_text('{"id": "vecchio1", "nome": "Di una volta", "creato": 1, "aggiornato": 1}')
    p = archivio.apri("vecchio1")
    assert p.dati["foto"] == []
    assert p.dati["montaggio"]["ordine"] == "bordo"


def test_i_piu_recenti_per_primi(archivio):
    a, b, c = (archivio.nuovo(n) for n in "abc")
    for quando, p in enumerate((b, a, c)):
        p.dati["aggiornato"] = quando
    assert [p.dati["nome"] for p in archivio.elenco()] == ["c", "a", "b"]


# --- immagini -----------------------------------------------------------------------------------

# come arriva la foto con ognuna delle otto orientazioni EXIF, perché vista dritta sia `quadri(60, 40)`
_GIRA = {1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
         5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_90, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}


@pytest.mark.parametrize("verso", range(1, 9))
def test_foto_girate(archivio, verso):
    """Il telefono scrive la foto com'è sul sensore e a parte dice come va girata: qui arriva dritta."""
    im = quadri(60, 40)
    im = im if _GIRA[verso] is None else im.transpose(_GIRA[verso])
    exif = Image.Exif()
    exif[0x0112] = verso
    scatto = exif.get_ifd(0x8769)
    scatto[0xA405], scatto[0x9003] = 26, "2026:12:28 18:01:02"
    f = io.BytesIO()
    im.save(f, "JPEG", quality=95, exif=exif)
    p = archivio.nuovo("girata")
    voce = p.aggiungi_foto(f.getvalue(), "IMG_1.jpg")
    assert (voce["larghezza"], voce["altezza"]) == (60, 40)
    assert (voce["focale35"], voce["presa"]) == (26.0, "2026:12:28 18:01:02")
    for file in (p.foto_file(voce["id"]), p.cartella / "foto" / f"{voce['id']}.mini.jpg"):
        with Image.open(file) as salvata:
            assert salvata.size == (60, 40)
            assert salvata.getexif().get(0x0112, 1) == 1        # se restasse il segno, qualcuno la girerebbe di nuovo
            assert simili(quarti(salvata), [ROSSO, VERDE, BLU, GIALLO])


@pytest.mark.parametrize("nome", ["iphone.heic", "iphone-girata.heic"])
def test_foto_dell_iphone(archivio, nome):
    """Le apre il sistema. Quella girata è come le fa il telefono: sdraiata, col verso scritto a parte."""
    voce = archivio.nuovo("heic").aggiungi_foto(DATI / nome, "IMG_0001.HEIC")
    assert (voce["larghezza"], voce["altezza"]) == (320, 240)
    assert (voce["focale35"], voce["presa"]) == (24.0, "2026:12:28 18:01:02")
    with Image.open(archivio.elenco()[0].foto_file(voce["id"])) as im:
        assert im.format == "JPEG"
        assert simili(quarti(im), [(220, 30, 30), (30, 200, 40), (30, 60, 220), (240, 220, 30)])


def test_heic_rovinata(archivio):
    """La frase dice come fare, anche a chi ha un computer che le HEIC non le sa aprire."""
    with pytest.raises(FotoIllegibile, match="Mandale dal telefono"):
        archivio.nuovo("x").aggiungi_foto((DATI / "iphone.heic").read_bytes()[:400], "IMG_0002.HEIC")


def _converti(modo: str, formato: str) -> bytes:
    f = io.BytesIO()
    im = quadri(60, 40)
    if modo == "I;16":
        im = Image.fromarray(np.asarray(im.convert("L")).astype(np.uint16) * 257)
    elif modo == "RGBA":
        im.putalpha(Image.fromarray(np.where(np.arange(60) < 30, 255, 0).astype(np.uint8)[None].repeat(40, 0)))
    else:
        im = im.convert(modo)
    im.save(f, formato)
    return f.getvalue()


@pytest.mark.parametrize("modo, formato", [("P", "PNG"), ("P", "GIF"), ("CMYK", "JPEG"), ("RGB", "WEBP"), ("RGB", "BMP"), ("RGB", "TIFF")])
def test_altri_formati(archivio, modo, formato):
    p = archivio.nuovo("x")
    voce = p.aggiungi_foto(_converti(modo, formato), "x")
    with Image.open(p.foto_file(voce["id"])) as im:
        assert simili(quarti(im), [ROSSO, VERDE, BLU, GIALLO], 45)


def test_trasparente_diventa_bianco(archivio):
    p = archivio.nuovo("x")
    voce = p.aggiungi_foto(_converti("RGBA", "PNG"), "x")
    with Image.open(p.foto_file(voce["id"])) as im:
        assert simili(quarti(im), [ROSSO, (255, 255, 255), (255, 255, 255), GIALLO])


def test_foto_in_grigio_a_16_bit(archivio):
    """Un PNG a 16 bit non deve diventare tutto bianco."""
    p = archivio.nuovo("x")
    voce = p.aggiungi_foto(_converti("I;16", "PNG"), "x")
    grigi = [quadri(4, 4).convert("L").getpixel(q) for q in ((0, 0), (3, 0), (3, 3), (0, 3))]
    with Image.open(p.foto_file(voce["id"])) as im:
        assert simili(quarti(im), [(g, g, g) for g in grigi])


def _png_dichiarato(w: int, h: int) -> bytes:
    """Un PNG di pochi byte che dice di essere enorme."""
    def blocco(tipo, dati):
        return struct.pack(">I", len(dati)) + tipo + dati + struct.pack(">I", zlib.crc32(tipo + dati))
    return (b"\x89PNG\r\n\x1a\n" + blocco(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + blocco(b"IDAT", zlib.compress(b"\0" * 64))
            + blocco(b"IEND", b""))


@pytest.mark.parametrize("dati", [b"", b"ciao", b"%PDF-1.4 ...", b"<svg xmlns='http://www.w3.org/2000/svg'/>", immagine(400, 300)[:700],
                                  immagine(400, 300, "PNG")[:200], _png_dichiarato(60000, 60000), _png_dichiarato(0, 10)],
                         ids=["vuoto", "testo", "pdf", "svg", "jpeg tronco", "png tronco", "bomba", "largo zero"])
def test_file_che_non_sono_foto(archivio, dati):
    p = archivio.nuovo("x")
    with pytest.raises(FotoIllegibile, match="JPEG"):
        p.aggiungi_foto(dati, "x.jpg")
    with pytest.raises(FotoIllegibile):
        p.metti_figura(dati)
    # niente tracce: la foto non c'è, i dati di prima sì
    assert su_disco(p)["foto"] == []
    assert not list(p.cartella.glob("foto/*"))
    assert su_disco(p)["figura"] is None


def test_foto_enormi_si_riducono(archivio, monkeypatch):
    monkeypatch.setattr(progetto, "FOTO_MASSIMA", 1.0e6)
    p = archivio.nuovo("x")
    for w, h in ((1300, 1000), (4000, 3000), (3000, 4000)):     # appena sopra, e molto sopra (si apre già a metà)
        voce = p.aggiungi_foto(immagine(w, h), "grande")
        assert voce["larghezza"] * voce["altezza"] <= 1.002e6
        assert voce["larghezza"] / voce["altezza"] == pytest.approx(w / h, rel=0.004)
        with Image.open(p.foto_file(voce["id"])) as im:
            assert im.size == (voce["larghezza"], voce["altezza"])
            assert simili(quarti(im), [ROSSO, VERDE, BLU, GIALLO])


def test_figura_nuova(archivio):
    p = archivio.nuovo("x")
    p.metti_figura(immagine(5000, 3000))
    f = p.dati["figura"]
    assert max(f["larghezza"], f["altezza"]) == 4000
    assert p.leggi_figura().shape[:2] == (f["altezza"], f["larghezza"])
    assert (np.array(f["angoli"]) > 0).all()
    assert (np.array(f["angoli"]) < (f["larghezza"], f["altezza"])).all()
    prima = p.file(f["file"])
    with p as d:
        d["soluzione"] = {"stato": "pronta"}
        d["figura"]["da"] = "mano"
    p.metti_figura(immagine(300, 200))
    assert not prima.exists()
    assert p.dati["figura"]["da"] == "prova"
    assert p.dati["soluzione"] is None          # era la soluzione di un'altra figura
    p.file(p.dati["figura"]["file"]).write_bytes(b"rovinata")
    with pytest.raises(FotoIllegibile, match="ricaricala"):
        p.leggi_figura()


# --- eliminare ----------------------------------------------------------------------------------

def test_togliere_una_foto(archivio):
    p = archivio.nuovo("x")
    a, b = (p.aggiungi_foto(immagine(), n) for n in "ab")
    scrivi_dati(p.cartella / "foto" / f"{a['id']}.pkl", 1)
    p.togli_foto(a["id"])
    assert [f["id"] for f in su_disco(p)["foto"]] == [b["id"]]
    assert {f.name.split(".")[0] for f in p.cartella.glob("foto/*")} == {b["id"]}
    p.togli_foto("nonesiste")
    assert len(p.dati["foto"]) == 1


def test_eliminare(archivio, tmp_path):
    p, q = archivio.nuovo("via"), archivio.nuovo("resta")
    p.aggiungi_foto(immagine(), "a")
    archivio.elimina(p.id)
    assert not p.cartella.exists()
    assert [x.id for x in Archivio(tmp_path).elenco()] == [q.id]
    with pytest.raises(KeyError):
        archivio.apri(p.id)
    with pytest.raises(KeyError):
        archivio.elimina(p.id)
    # chi lo stava ancora usando non lo fa rinascere
    with p as d:
        d["nome"] = "fantasma"
    assert not p.cartella.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="solo Windows tiene fermi i file aperti")
def test_eliminare_mentre_qualcuno_guarda(archivio, tmp_path, monkeypatch):
    monkeypatch.setattr(progetto.time, "sleep", lambda s: None)
    p = archivio.nuovo("x")
    voce = p.aggiungi_foto(immagine(), "a")
    with open(p.foto_file(voce["id"]), "rb"):
        archivio.elimina(p.id)
        assert archivio.elenco() == []
        assert Archivio(tmp_path).elenco() == []
        assert p.cartella.exists()
    # al prossimo avvio finisce di sparire
    Archivio(tmp_path).pulisci()
    assert not p.cartella.exists()


def test_la_pulizia_lascia_quello_che_serve(archivio):
    p = archivio.nuovo("x")
    p.metti_figura(immagine())
    voce = p.aggiungi_foto(immagine(), "a")
    buoni = {f.relative_to(p.cartella) for f in p.cartella.rglob("*") if f.is_file()}
    (p.cartella / "foto" / "12345678.jpg").write_bytes(b"di una foto tolta")
    (p.cartella / "indizi.parte").write_bytes(b"a meta'")
    (p.cartella / "puzzle.abc123.tmp").write_bytes(b"a meta'")
    (p.cartella / "tavolo.nuovo" / "0").mkdir(parents=True)
    (p.cartella / "montato.vecchio-a1b2c3").mkdir()
    archivio.pulisci()
    assert {f.relative_to(p.cartella) for f in p.cartella.rglob("*") if f.is_file()} == buoni
    assert sorted(f.name for f in p.cartella.iterdir() if f.is_dir()) == ["foto"]
    assert p.foto_file(voce["id"]).exists()


def test_la_casa_dei_dati(monkeypatch, tmp_path):
    monkeypatch.setenv("INCASTRO_CASA", str(tmp_path / "altrove"))
    assert progetto.casa() == tmp_path / "altrove"
    assert Archivio().cartella == tmp_path / "altrove" / "puzzle"
    monkeypatch.delenv("INCASTRO_CASA")
    assert progetto.casa().name.lower() == "incastro"
    assert os.fspath(tmp_path) not in os.fspath(progetto.casa())

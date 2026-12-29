"""Divide i conti pesanti fra più processi, a bassa priorità: il computer resta usabile."""

from __future__ import annotations

import multiprocessing
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import CancelledError, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager

from . import FILI

_piscina: ProcessPoolExecutor | None = None
_blocco = threading.Lock()
_usi, _ultimo = 0, 0.0          # chi la sta usando adesso, e quando ha finito l'ultimo
_UN_FILO = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def quanti() -> int:
    """Processi da usare: pochi, perché intanto il computer serve ad altro, e lasciando sempre 4 GB liberi. Sul Mac 2,5:
    non conta come libera quella che sa di poter riprendere, e quando manca la comprime."""
    n = min(4, (os.cpu_count() or 4) // 2 - 1)
    liberi, ognuno = (2.5e9, 1e9) if sys.platform == "darwin" else (4e9, 1.5e9)
    try:
        import psutil
        n = min(n, int((psutil.virtual_memory().available - liberi) / ognuno))
    except ImportError:
        pass
    return max(1, n)


def _urgente(si: bool) -> None:
    """Sul Mac l'urgenza è di ogni filo, e di quelli che fa partire. Senza urgenza i conti vanno alla stessa velocità, ma
    solo sui processori che non servono ad altri: OpenCV li prende tutti, qualunque numero gli si chieda."""
    import ctypes
    ctypes.CDLL(None).pthread_set_qos_class_self_np(0x15 if si else 0x11, 0)        # QOS_CLASS_DEFAULT, _UTILITY


def rilassa() -> None:
    """Priorità sotto il normale: gli altri programmi vengono prima."""
    if sys.platform == "darwin":
        _urgente(False)
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)
    except (ImportError, OSError):
        return      # si lavora lo stesso, solo senza riguardi


@contextmanager
def con_calma() -> Iterator[None]:
    """Il processo dell'app su pochi processori, e a bassa priorità solo mentre fa conti: la finestra poi torna
    pronta come prima. Su Linux la priorità non si può rialzare, e allora resta com'è."""
    import cv2
    cv2.setNumThreads(FILI)
    if sys.platform == "darwin":
        _urgente(False)
        try:
            yield
        finally:
            _urgente(True)
        return
    if os.name != "nt":
        yield
        return
    import psutil
    p = psutil.Process()
    prima = p.nice()
    rilassa()
    try:
        yield
    finally:
        p.nice(prima)


_caffe: subprocess.Popen | None = None


def tieni_sveglio(si: bool) -> None:
    """Il computer non si addormenta da solo a metà di un conto, né mentre si monta guardando il telefono.
    Da chiamare sempre dallo stesso thread: è a lui che Windows lega la richiesta."""
    global _caffe
    if os.name == "nt":
        import ctypes
        continua, sistema = 0x80000000, 0x00000001      # lo schermo invece può spegnersi
        ctypes.windll.kernel32.SetThreadExecutionState(continua | (sistema if si else 0))
    elif sys.platform == "darwin" and si != (_caffe is not None):
        if si:
            _caffe = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
        else:
            _caffe.terminate()
            _caffe.wait()
            _caffe = None


class Chiuso(RuntimeError):
    """I processi sono stati fermati apposta: chi aspettava un conto deve smettere anche lui."""


def _segui_il_padre() -> None:
    """Se l'app sparisce di colpo questo processo se ne accorge e finisce, invece di restare acceso da solo."""
    padre = multiprocessing.parent_process()
    if padre is not None:
        padre.join()
        os._exit(1)


def _inizio() -> None:
    import cv2
    cv2.setNumThreads(1)
    rilassa()
    threading.Thread(target=_segui_il_padre, daemon=True).start()


def _apri() -> ProcessPoolExecutor:
    global _piscina
    with _blocco:
        if _piscina is None:
            prima = {k: os.environ.get(k) for k in _UN_FILO}
            os.environ.update(dict.fromkeys(_UN_FILO, "1"))  # ogni processo usa un solo filo
            try:
                n = quanti()
                nuova = ProcessPoolExecutor(n, initializer=_inizio)
                nuova.submit(int).result()  # fa partire i processi mentre l'ambiente è quello giusto
                for _ in range(n):
                    nuova.submit(int)
                _piscina = nuova
            finally:
                for k, v in prima.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
        return _piscina


def chiudi() -> None:
    """Ferma i processi subito, anche a metà di un conto."""
    global _piscina
    with _blocco:
        p, _piscina = _piscina, None
        if p is not None:
            p.chiusa = True
            processi = list((p._processes or {}).values())
            p.shutdown(wait=False, cancel_futures=True)
            for q in processi:
                q.terminate()


def riposa(dopo: float = 60.0) -> None:
    """Chiude i processi se nessuno li usa da un po': fermi tengono occupata la memoria delle ultime foto."""
    if _piscina is not None and _usi == 0 and time.monotonic() - _ultimo > dopo:
        chiudi()


def mappa(f: Callable, argomenti: Iterable, avanza: Callable[[float], None] | None = None,
          insieme: int = 1) -> list:
    """Come map(), ma su più processi. Con pochi elementi lavora qui, senza spese."""
    argomenti = list(argomenti)
    if len(argomenti) <= max(1, insieme):
        fatti = []
        for k, a in enumerate(argomenti):
            fatti.append(f(a))
            if avanza:
                avanza((k + 1) / len(argomenti))
        return fatti
    global _piscina, _usi, _ultimo
    with _blocco:
        _usi += 1
    piscina, attese = None, []
    try:
        piscina = _apri()
        attese = [piscina.submit(_gruppo, f, argomenti[i:i + insieme]) for i in range(0, len(argomenti), insieme)]
        fatti = []
        for k, a in enumerate(attese):
            fatti += a.result()
            if avanza:
                avanza((k + 1) / len(attese))
        return fatti
    except (BrokenProcessPool, CancelledError, RuntimeError) as e:
        if getattr(piscina, "chiusa", False):
            raise Chiuso("conti fermati") from e
        if not isinstance(e, BrokenProcessPool):
            raise
        with _blocco:
            if _piscina is piscina:
                _piscina = None  # un processo è morto (memoria finita?): si finisce qui, più piano
        return [f(a) for a in argomenti]
    finally:
        for a in attese:    # se si esce prima della fine (fermato, errore) il resto non serve più a nessuno
            a.cancel()
        with _blocco:
            _usi -= 1
            _ultimo = time.monotonic()


def _gruppo(f: Callable, argomenti: list) -> list:
    return [f(a) for a in argomenti]

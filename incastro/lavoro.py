"""Divide i conti pesanti fra più processi, a bassa priorità: il computer resta usabile."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor

_piscina: ProcessPoolExecutor | None = None
_blocco = threading.Lock()
_UN_FILO = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def quanti() -> int:
    """Processi da usare: metà dei processori, e non più di quanti ne regge la memoria libera adesso."""
    n = min(6, (os.cpu_count() or 4) // 2 - 1)
    try:
        import psutil
        n = min(n, int(psutil.virtual_memory().available / 1.5e9))
    except ImportError:
        pass
    return max(1, n)


def rilassa() -> None:
    """Priorità sotto il normale: gli altri programmi vengono prima."""
    try:
        import psutil
        p = psutil.Process()
        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)
    except (ImportError, OSError):
        return      # si lavora lo stesso, solo senza riguardi


def _inizio() -> None:
    import cv2
    cv2.setNumThreads(1)
    rilassa()


def _apri() -> ProcessPoolExecutor:
    global _piscina
    with _blocco:
        if _piscina is None:
            prima = {k: os.environ.get(k) for k in _UN_FILO}
            os.environ.update(dict.fromkeys(_UN_FILO, "1"))  # ogni processo usa un solo filo
            try:
                n = quanti()
                _piscina = ProcessPoolExecutor(n, initializer=_inizio)
                _piscina.submit(int).result()  # fa partire i processi mentre l'ambiente è quello giusto
                for _ in range(n):
                    _piscina.submit(int)
            finally:
                for k, v in prima.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
        return _piscina


def chiudi() -> None:
    global _piscina
    with _blocco:
        if _piscina is not None:
            _piscina.shutdown(wait=False, cancel_futures=True)
            _piscina = None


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
    global _piscina
    try:
        attese = [_apri().submit(_gruppo, f, argomenti[i:i + insieme]) for i in range(0, len(argomenti), insieme)]
        fatti = []
        for k, a in enumerate(attese):
            fatti += a.result()
            if avanza:
                avanza((k + 1) / len(attese))
        return fatti
    except Exception as e:
        if type(e).__name__ != "BrokenProcessPool":
            raise
        with _blocco:
            _piscina = None  # un processo è morto (memoria finita?): si finisce qui, più piano
        return [f(a) for a in argomenti]


def _gruppo(f: Callable, argomenti: list) -> list:
    return [f(a) for a in argomenti]

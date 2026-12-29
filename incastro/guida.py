"""Il montaggio passo passo: che pezzo prendere adesso, dove va, e che cosa fare quando non entra."""

from __future__ import annotations

from .motore import Motore, NonPronto
from .progetto import Puzzle
from .soluzione import ordine

AZIONI = ("messo", "tolto", "non_entra", "salta", "ordine", "azzera")


def passi(d: dict) -> list[int]:
    """Le caselle nell'ordine in cui si montano (0 = in alto a sinistra)."""
    s = d["soluzione"] or {}
    if s.get("stato") != "pronta":
        return []
    return ordine(s["righe"], s["colonne"], d["montaggio"].get("ordine", "bordo"))


def da_fare(d: dict, caselle: list[dict]) -> list[int]:
    """Le caselle ancora da riempire, in ordine: quelle saltate tornano alla fine, le vuote non contano."""
    m = d["montaggio"]
    messi, saltati = set(m["messi"]), m.get("saltati", [])
    resto = [c for c in passi(d) if c not in messi and caselle[c].get("n")]
    # l'ultima saltata è l'ultima a tornare
    return [c for c in resto if c not in saltati] + [c for c in saltati if c in resto]


def prossima(d: dict, caselle: list[dict]) -> int | None:
    """La casella da fare adesso; None se non ce ne sono più."""
    return next(iter(da_fare(d, caselle)), None)


def azione(puzzle: Puzzle, motore: Motore, cosa: str, casella: int | None = None, caselle: list[int] | None = None,
           modo: str | None = None) -> list[int]:
    """Applica quello che è successo sul tavolo. Restituisce le caselle in cui il pezzo è cambiato."""
    if cosa not in AZIONI:
        raise NonPronto(f"Azione sconosciuta: {cosa}")
    if cosa == "ordine" and modo not in ("bordo", "righe"):
        raise NonPronto("Ordine sconosciuto: si può scegliere «bordo» o «righe».")
    quali = list(dict.fromkeys(caselle or ([] if casella is None else [casella])))
    if cosa in ("messo", "tolto", "non_entra", "salta") and not quali:
        raise NonPronto("Manca la casella.")
    with puzzle as d:
        montato = motore.leggi(puzzle, "montato")
        if montato is None or (d["soluzione"] or {}).get("stato") != "pronta":
            raise NonPronto("Il puzzle non è ancora risolto.")
        if any(not 0 <= k < len(montato.pezzo) for k in quali):
            raise NonPronto("Questa casella non esiste.")
        m = d["montaggio"]
        saltati = [k for k in m.get("saltati", []) if k not in quali]
        if cosa == "messo":
            # provato con le mani: da qui in poi è certo e aiuta a decidere i vicini
            quali = [k for k in quali if montato.pezzo[k] >= 0]
            m["messi"] += [k for k in quali if k not in m["messi"]]
            m["fissi"] |= {str(k): [int(montato.pezzo[k]), int(montato.giro[k])] for k in quali}
        elif cosa in ("tolto", "non_entra"):
            m["messi"] = [k for k in m["messi"] if k not in quali]
            m["fissi"] = {k: v for k, v in m["fissi"].items() if int(k) not in quali}
            if cosa == "non_entra":
                m["vietati"] += [[k, int(montato.pezzo[k])] for k in quali if montato.pezzo[k] >= 0]
        elif cosa == "salta":
            saltati += quali
        elif cosa == "ordine":
            m["ordine"] = modo
        elif cosa == "azzera":
            m |= {"messi": [], "fissi": {}, "vietati": []}
            saltati = []
        m["saltati"] = saltati
    return motore.ricalcola(puzzle) if cosa == "non_entra" else []

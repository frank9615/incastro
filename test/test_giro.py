"""Il percorso vero, dalle foto al puzzle finito: niente è recitato."""

from __future__ import annotations

import numpy as np
import pytest

from incastro import soluzione

from . import finto as fi
from .attrezzi import indizi_veri

pytestmark = pytest.mark.lento


# --- quante colonne e quante righe -----------------------------------------------------------------

def _senza(ind: soluzione.Indizi, quanti: int, di_bordo: int) -> soluzione.Indizi:
    """Gli indizi se dalle foto mancassero dei pezzi: al bordo la loro parte."""
    rng = np.random.default_rng(1)
    bordo = np.array([f.n_dritti > 0 for f in ind.forme])
    via = [*rng.permutation(np.flatnonzero(bordo))[:di_bordo], *rng.permutation(np.flatnonzero(~bordo))[:quanti - di_bordo]]
    resta = np.setdiff1d(np.arange(len(ind.forme)), via)
    return soluzione.Indizi([ind.forme[k] for k in resta], ind.misura, ind.T[resta], ind.M[resta], None, None)


def test_la_griglia_resta_quella_vera_anche_se_mancano_dei_pezzi():
    immagine = fi.disegno(1900, 1344, 3)
    figura, angoli = fi.scatola(immagine, 3)
    ind = _senza(indizi_veri(immagine, 14, 19), 13, 3)
    a = soluzione.trova_griglia(ind, figura, angoli)
    assert (a.colonne, a.righe) == (19, 14)

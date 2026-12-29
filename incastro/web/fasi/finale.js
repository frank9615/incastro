// L'ultimo pezzo: il puzzle resta da solo sulla scena, intero, con quanto ci è voluto. E l'orologio che lo sa.

import { bottone, conta, h, plurale } from '../nucleo.js';
import { senzaMoto } from './volo.js';

const PAUSA = 5 * 60e3;         // ms: oltre, chi monta si era alzato
const GIORNO = 86400e3;

/** Il tempo passato davvero a montare, contato da un pezzo al successivo e tenuto su questo computer. */
export class Orologio {
  constructor(id) {
    this.chiave = `tempo/${id}`;
  }

  leggi() {
    try {
      return JSON.parse(localStorage.getItem(this.chiave)) || {};
    } catch {
      return {};
    }
  }

  segna(pezzi) {
    const { ms = 0, inizio = Date.now(), ultimo = 0, visti = 0 } = this.leggi(), ora = Date.now(), passato = ora - ultimo;
    localStorage.setItem(this.chiave, JSON.stringify({ ms: ms + (passato < PAUSA ? passato : 0), inizio, ultimo: ora, visti: visti + pezzi }));
  }
}

/** 23400000 -> "6 ore e mezza". A occhio: qui i minuti precisi non servono a nessuno. */
export function durata(ms) {
  const minuti = Math.round(ms / 60e3);
  if (minuti < 2) return 'pochi secondi';
  if (minuti < 55) return `${minuti} minuti`;
  const ore = Math.floor((minuti + 7) / 60), resto = Math.round((minuti - ore * 60) / 15);
  const intere = ore === 1 ? 'un’ora' : `${ore} ore`;
  return resto <= 0 ? intere : resto === 1 ? `${intere} e un quarto` : resto === 2 ? `${intere} e mezza` : `${intere} e tre quarti`;
}

export class Finale {
  constructor({ radice, mappa, puzzle, montato, orologio, vuote, annulla }) {
    Object.assign(this, { radice, mappa });
    const { ms = 0, inizio, visti = 0 } = orologio.leggi(), totale = puzzle.montaggio.totale;
    const mezzanotte = (t) => new Date(t).setHours(0, 0, 0, 0);
    const giorni = Math.round((mezzanotte(Date.now()) - mezzanotte(inizio || Date.now())) / GIORNO) + 1;
    const righe = [['', plurale(totale, 'pezzo', 'pezzi')]];
    // il tempo si dice solo se qui se n'è visto passare quasi tutto il puzzle
    if (visti > totale * 0.8 && ms > 60e3) righe.push(['', durata(ms)]);
    if (giorni > 1) righe.push(['in ', `${conta(giorni)} giorni`]);
    this.e = h('div', { class: 'finale', role: 'status' },
      h('h1', {}, vuote ? 'Ci siamo.' : 'Finito.'),
      h('ul', {}, righe.map(([prima, t]) => {
        const [, cifra, resto] = t.match(/^([\d.]+)\s(.*)$/) || [null, '', t];
        return h('li', {}, prima, cifra && h('strong', { class: 'cifre' }, cifra), cifra ? ` ${resto}` : resto);
      })),
      vuote ? h('p', {}, vuote === 1 ? 'Resta un posto vuoto: il suo pezzo non era nelle foto.' : `Restano ${vuote} posti vuoti: i loro pezzi non erano nelle foto.`) : null,
      h('div', { class: 'fila' }, h('a', { class: 'bottone', href: '#/' }, 'Tutti i puzzle'), bottone('Annulla l’ultimo', { icona: 'torna', su: annulla })));
    this.lama = h('i', { class: 'lama', 'aria-hidden': 'true' });
    radice.classList.add('finito');
    radice.append(this.e);
    this._scena(montato);
  }

  /** La vista si allarga fino al puzzle intero, poi una luce lo attraversa una volta sola. */
  _scena({ larghezza, altezza }) {
    const { mappa } = this, quadro = mappa.contenitore;
    this._occhio = new ResizeObserver(() => {
      const l = quadro.clientWidth, sinistra = Math.min(420, Math.round(l * 0.38));
      mappa.bordi({ sinistra, destra: 24, sopra: 24, sotto: 24 });
      mappa.inquadra({ tutto: true, anima: !this._mosso });
      this._mosso = true;
    });
    this._occhio.observe(quadro);
    mappa.opacita('figura', 0);
    if (senzaMoto()) return;
    this._luce = setTimeout(() => {
      const [x0, y0] = mappa.schermo(0, 0), [x1, y1] = mappa.schermo(larghezza, altezza);
      this.lama.style.cssText = `left:${x0}px;top:${y0}px;width:${x1 - x0}px;height:${y1 - y0}px`;
      quadro.append(this.lama);
    }, 1500);
  }

  togli() {
    clearTimeout(this._luce);
    this._occhio.disconnect();
    this.lama.remove();
    this.e.remove();
    this.radice.classList.remove('finito');
    this.mappa.bordi({});
  }
}

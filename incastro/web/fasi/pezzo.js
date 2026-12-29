// Quello che si dice e si mostra di un pezzo: dove sta sul tavolo, di quanto va girato, il suo ritratto. Lo
// usano la soluzione e il montaggio; il CSS è in soluzione.css.

import { h } from '../nucleo.js';
import { livello, senzaMoto } from './volo.js';

/** «in alto a destra», «al centro»: in quale parte dell'immagine cade un punto. */
export function zona([x, y], { larghezza, altezza }) {
  const o = x / larghezza, v = y / altezza;
  const lato = o < 0.36 ? 'a sinistra' : o > 0.64 ? 'a destra' : '';
  const alto = v < 0.34 ? 'in alto' : v > 0.66 ? 'in basso' : '';
  if (!lato && !alto) return 'al centro';
  if (!alto) return `${lato}, a metà`;
  return `${alto} ${lato || 'al centro'}`;
}

/** Di quanto girarlo, come lo si direbbe a voce. `g` in gradi, positivi in senso orario. */
export function comeGira(g) {
  const a = Math.abs(g ?? 0), verso = g > 0 ? 'a destra' : 'a sinistra';
  if (a < 12) return 'È già dritto';
  if (a < 30) return `Giralo appena ${verso}`;
  if (a < 65) return `Giralo un po’ ${verso}`;
  if (a < 115) return `Giralo di un quarto ${verso}`;
  if (a < 155) return `Giralo quasi di mezzo giro ${verso}`;
  return 'Giralo di mezzo giro';
}

/** Le due parti di «riga 3, colonna 12», per scriverle una sotto l'altra. */
export const riga = (casella, colonne) => Math.floor(casella / colonne) + 1;
export const colonna = (casella, colonne) => (casella % colonne) + 1;

// --- ritratto ------------------------------------------------------------------------------------

const NS = 'http://www.w3.org/2000/svg';
const lette = new Map();        // indirizzo -> promessa di { im, x, y, lato, w, h }
const LETTE = 60;

/** L'immagine di un pezzo e le sue misure vere: il baricentro e il lato, letti dalla trasparenza. Così il
 *  pezzo gira attorno al suo centro e i pezzi si vedono tutti della stessa grandezza. */
export function leggiPezzo(url) {
  let p = lette.get(url);
  if (p) {
    lette.delete(url);
    lette.set(url, p);
    return p;
  }
  p = (async () => {
    const im = new Image();
    im.src = url;
    await im.decode();
    const w = im.naturalWidth, hh = im.naturalHeight, k = Math.min(1, 72 / Math.max(w, hh));
    const t = Object.assign(document.createElement('canvas'), { width: Math.ceil(w * k), height: Math.ceil(hh * k) });
    const c = t.getContext('2d', { willReadFrequently: true });
    c.drawImage(im, 0, 0, t.width, t.height);
    const d = c.getImageData(0, 0, t.width, t.height).data;
    let area = 0, x = 0, y = 0;
    for (let i = 0; i < t.width * t.height; i++) {
      const a = d[4 * i + 3] / 255;
      area += a;
      x += a * ((i % t.width) + 0.5);
      y += a * (Math.floor(i / t.width) + 0.5);
    }
    if (area < 1) return { im, x: w / 2, y: hh / 2, lato: Math.min(w, hh) / 1.6, w, h: hh };
    return { im, x: ((x / area) * w) / t.width, y: ((y / area) * hh) / t.height, lato: Math.sqrt((area * w * hh) / (t.width * t.height)), w, h: hh };
  })();
  p.catch(() => lette.delete(url));
  lette.set(url, p);
  if (lette.size > LETTE) lette.delete(lette.keys().next().value);
  return p;
}

/** Una sagoma ritagliata dalle tessere di uno strato, come indirizzo di un'immagine. Serve quando il pezzo non
 *  c'è: per far vedere, dalla figura, com'è fatto quello da cercare. */
export async function ritagliaStrato(scena, url, p) {
  const T = scena.tessera, x = p.filter((_, i) => i % 2 === 0), y = p.filter((_, i) => i % 2);
  const x0 = Math.max(0, Math.floor(Math.min(...x)) - 2), y0 = Math.max(0, Math.floor(Math.min(...y)) - 2);
  const w = Math.min(scena.larghezza, Math.ceil(Math.max(...x)) + 2) - x0, hh = Math.min(scena.altezza, Math.ceil(Math.max(...y)) + 2) - y0;
  const t = Object.assign(document.createElement('canvas'), { width: w, height: hh }), c = t.getContext('2d');
  c.translate(-x0, -y0);
  c.beginPath();
  for (let i = 0; i < p.length; i += 2) c.lineTo(p[i], p[i + 1]);
  c.clip();
  const attese = [];
  for (let b = Math.floor(y0 / T); b * T < y0 + hh; b++) {
    for (let a = Math.floor(x0 / T); a * T < x0 + w; a++) {
      const im = new Image();
      im.src = url(0, a, b);
      attese.push(im.decode().then(() => c.drawImage(im, a * T, b * T), () => null));
    }
  }
  await Promise.all(attese);
  return t.toDataURL('image/png');
}

const polare = (r, gradi) => [r * Math.sin((gradi * Math.PI) / 180), -r * Math.cos((gradi * Math.PI) / 180)].map((v) => v.toFixed(2)).join(' ');

/** Il pezzo fotografato: compare com'è sul tavolo e si gira da solo come va messo, con la freccia che dice il
 *  verso. `lato`: quanto del riquadro prende il lato di un pezzo, linguette escluse. */
export class Ritratto {
  constructor({ lato = 0.5, freccia = true, titolo = 'Rivedi come si gira', muto = false } = {}) {
    this.lato = lato;
    this.posto = h('span', { class: 'posto' });
    this.arco = document.createElementNS(NS, 'svg');
    this.arco.setAttribute('viewBox', '-50 -50 100 100');
    this.arco.setAttribute('aria-hidden', 'true');
    this.tratto = document.createElementNS(NS, 'path');
    this.punta = document.createElementNS(NS, 'path');
    this.punta.setAttribute('class', 'punta');
    this.arco.append(this.tratto, this.punta);
    this.arco.style.display = freccia ? '' : 'none';
    this.e = muto ? h('span', { class: 'ritratto' }, this.arco, this.posto)
      : h('button', { type: 'button', class: 'ritratto', title: titolo, 'aria-label': titolo, onclick: () => this.gira() }, this.arco, this.posto);
    this.g = 0;
  }

  /** `sorgente`: indirizzo del ritaglio; `g`: di quanto va girato. Restituisce quando si vede. */
  async mostra(sorgente, g, { fermo = false } = {}) {
    const turno = this.turno = (this.turno || 0) + 1;
    this.g = g || 0;
    this._freccia(0);
    let q;
    try {
      q = await leggiPezzo(sorgente);
    } catch {
      if (turno === this.turno) this.posto.replaceChildren();
      return;
    }
    if (turno !== this.turno) return;
    const im = q.im.cloneNode();
    im.alt = '';
    im.draggable = false;
    // tutto in parti del riquadro: resta giusto anche se cambia misura
    const k = (this.lato * 100) / q.lato;
    im.style.cssText = `width:${q.w * k}%;left:${50 - q.x * k}%;top:${50 - q.y * k}%;transform-origin:${(q.x / q.w) * 100}% ${(q.y / q.h) * 100}%`;
    this.im = im;
    this.posto.replaceChildren(im);
    this.moto?.cancel();
    if (fermo || senzaMoto()) this._fermo();
    else this.gira(320);
  }

  _fermo() {
    if (this.im) this.im.style.transform = `rotate(${this.g}deg)`;
    this._freccia(1);
  }

  /** Lo rimette com'è sul tavolo e lo gira. */
  gira(attesa = 160) {
    if (!this.im) return;
    if (Math.abs(this.g) < 4 || senzaMoto()) {
      this._fermo();
      return;
    }
    this.moto?.cancel();
    const dura = 420 + Math.abs(this.g) * 2.2, turno = this.turno, curva = 'cubic-bezier(0.45, 0.05, 0.2, 1)';
    this.im.style.transform = `rotate(${this.g}deg)`;
    this._freccia(0);
    this.moto = this.im.animate([{ transform: 'rotate(0deg)' }, { transform: `rotate(${this.g}deg)` }],
      { duration: dura, delay: attesa, easing: curva, fill: 'backwards' });
    const segui = () => {
      if (turno !== this.turno || !this.moto) return;
      const t = this.moto.effect?.getComputedTiming().progress;
      this._freccia(this.moto.playState === 'finished' ? 1 : t ?? 0);
      if (this.moto.playState === 'running') requestAnimationFrame(segui);
    };
    requestAnimationFrame(segui);
  }

  /** L'arco parte da quello che sul tavolo è in alto e arriva dove finisce. */
  _freccia(quota) {
    const g = this.g * quota, a = Math.abs(g), s = Math.sign(g), R = 46;
    if (a < 12) {
      this.tratto.setAttribute('d', '');
      this.punta.setAttribute('d', '');
      return;
    }
    const fine = s * (a - 5);
    this.tratto.setAttribute('d', `M${polare(R, 0)}A${R} ${R} 0 ${a - 5 > 180 ? 1 : 0} ${s > 0 ? 1 : 0} ${polare(R, fine)}`);
    this.punta.setAttribute('d', `M${polare(R + 4.4, fine - s * 1.5)}L${polare(R, g + s * 2.5)}L${polare(R - 4.4, fine - s * 1.5)}Z`);
  }
}

// --- il tavolo in piccolo ------------------------------------------------------------------------

/** L'immagine intera in piccolo, con un segno giallo dove guardare. */
export class Tavoletta {
  constructor(scena, url, { larga = 304, etichetta = 'Il tavolo intero' } = {}) {
    Object.assign(this, { scena });
    this.segno = h('i', { class: 'mira', hidden: true });
    this.e = h('div', { class: 'tavoletta', role: 'img', 'aria-label': etichetta, style: { 'aspect-ratio': `${scena.larghezza} / ${scena.altezza}`, '--forma': scena.larghezza / scena.altezza } }, this.segno);
    const serve = larga * Math.min(devicePixelRatio || 1, 2);
    let liv = scena.livelli - 1;
    while (liv > 0 && scena.larghezza / 2 ** liv < serve * 0.9) liv--;
    this.liv = liv;
    livello(scena, liv, url).then((t) => this.e.prepend(t));
  }

  /** Porta il segno su un punto dell'immagine (null lo toglie). */
  segna(punto) {
    this.segno.hidden = !punto;
    if (!punto) return;
    this.segno.style.left = `${(punto[0] / this.scena.larghezza) * 100}%`;
    this.segno.style.top = `${(punto[1] / this.scena.altezza) * 100}%`;
  }
}

/** Il puzzle intero in piccolo: la figura spenta e, a colori, i pezzi già messi. */
export class Insieme extends Tavoletta {
  constructor(scena, figura, montato, { larga = 160, etichetta = 'Il puzzle intero' } = {}) {
    super(scena, figura, { larga, etichetta });
    this.messi = new Set();
    this.sopra = h('canvas');
    this.pronto = livello(scena, this.liv, montato).then((t) => {
      this.colori = t;
      this._riempi();
    });
  }

  riempi(messi) {
    this.messi = messi;
    if (!this._atteso) this._atteso = requestAnimationFrame(() => this._riempi());
  }

  _riempi() {
    this._atteso = 0;
    if (!this.colori) return;
    const q = 2 ** this.liv, { width: w, height: hh } = this.colori, c = this.sopra.getContext('2d');
    this.sopra.width = w;
    this.sopra.height = hh;
    c.beginPath();
    for (const k of this.messi) {
      const p = this.scena.caselle[k].p;
      c.moveTo(p[0] / q, p[1] / q);
      for (let i = 2; i < p.length; i += 2) c.lineTo(p[i] / q, p[i + 1] / q);
      c.closePath();
    }
    c.clip();
    c.drawImage(this.colori, 0, 0);
    if (!this.sopra.isConnected) this.segno.before(this.sopra);
  }
}

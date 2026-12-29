// «Che pezzo è?»: si fotografa quello che si ha in mano, o un mucchietto, e ogni pezzo riprende il suo numero.
// Sta al posto del tavolo, nella metà sinistra del montaggio; il CSS è in montaggio.css.

import { Errore, bottone, cambia, h, icona, numeroPezzo, scrivi } from '../nucleo.js';
import { scegli } from '../file.js';
import { Mappa } from '../mappa.js';

const LATO_MASSIMO = 3000;      // punti: di più rallenta soltanto

/** La foto già dritta e non più grande del necessario. Null se il browser non la sa aprire (le HEIC): in quel
 *  caso la legge il server, e qui si vedono solo le sagome. */
async function riduci(file) {
  let im;
  try {
    im = await createImageBitmap(file);
  } catch {
    return null;
  }
  const k = Math.min(1, LATO_MASSIMO / Math.max(im.width, im.height));
  const t = Object.assign(document.createElement('canvas'), { width: Math.round(im.width * k), height: Math.round(im.height * k) });
  const c = t.getContext('2d');
  c.imageSmoothingQuality = 'high';
  c.drawImage(im, 0, 0, t.width, t.height);
  im.close();
  const blob = await new Promise((bene) => t.toBlob(bene, 'image/jpeg', 0.92));
  return { blob, tela: t, larghezza: t.width, altezza: t.height };
}

export class Mano {
  /** `cambiata()`: è successo qualcosa da ridisegnare; `scelto(i)`: ha toccato il pezzo i della foto; `chiusa()`. */
  constructor(ctx, { cambiata, scelto, chiusa }) {
    Object.assign(this, { ctx, cambiata, scelto, stato: 'invito', pezzi: [], i: null, messi: new Set() });
    this.quadro = h('div', { class: 'quadro' });
    this.cartellini = h('div', { class: 'cartellini' });
    this.velo = h('div', { class: 'al-centro' });
    this.e = h('div', { class: 'mano' }, this.quadro, this.cartellini, this.velo);
    this.torna = () => {
      this.distruggi();
      chiusa();
    };
    this._invito();
  }

  distruggi() {
    this.finita = true;
    this._butta();
    this.e.remove();
  }

  _butta() {
    this.mappa?.distruggi();
    this.mappa = null;
    if (this.url) URL.revokeObjectURL(this.url);
    this.url = this.tela = null;
    this.pezzi = [];
    this.i = null;
    this.cartellini.replaceChildren();
    this.quadro.replaceChildren();
  }

  /** Che cosa dire sopra la foto: [verbo, parole]. */
  get titolo() {
    if (this.stato === 'guardo') return ['Un momento', 'guardo che pezzi sono'];
    if (this.stato !== 'pronto') return ['Che pezzo è?', 'dimmelo con una foto'];
    const si = this.pezzi.filter((q) => q.n).length, no = this.pezzi.length - si;
    if (!si) return ['Nella tua foto', no === 1 ? 'non lo riconosco' : 'non ne riconosco nessuno'];
    if (this.pezzi.length === 1) return ['Nella tua foto', `è il ${this.pezzi[0].n}`];
    return ['Nella tua foto', `${si} ${si === 1 ? 'riconosciuto' : 'riconosciuti'}${no ? `, ${no} no` : ''}`];
  }

  _invito(errore) {
    this.stato = 'invito';
    this.velo.hidden = false;
    cambia(this.velo, errore ? h('p', { class: 'nota male' }, icona('errore'), h('span', {}, errore)) : icona('fotocamera'),
      h('p', {}, 'Appoggialo col disegno in su su un fondo di un colore solo e fotografalo dall’alto. Vanno bene anche tanti pezzi insieme, staccati fra loro.'),
      h('div', { class: 'fila' }, bottone('Scegli la foto', { icona: 'immagine', forte: true, su: () => this.scegli() }),
        bottone('Usa il telefono', { icona: 'telefono', title: 'Sul telefono c’è lo stesso comando: «Che pezzo è?»', su: () => this.ctx.telefono() })),
      h('p', { class: 'minuto' }, 'Oppure trascina la foto qui sopra.'));
  }

  scegli() {
    scegli().then(([file]) => file && this.guarda(file));
  }

  /** Manda la foto e mostra che pezzi ci sono. */
  async guarda(file) {
    this._butta();
    const turno = this.turno = (this.turno || 0) + 1, vale = () => turno === this.turno && !this.finita;
    this.stato = 'guardo';
    this.velo.hidden = false;
    cambia(this.velo, h('span', { class: 'attesa', 'aria-hidden': 'true' }, icona('pezzo')), h('p', { role: 'status' }, 'Guardo che pezzi sono…'));
    this.cambiata();
    try {
      const pronta = await riduci(file);
      if (!vale()) return;
      if (pronta) {
        this.tela = pronta.tela;
        this.url = URL.createObjectURL(pronta.blob);
        this._apriMappa(pronta.larghezza, pronta.altezza);
      }
      const r = await this.ctx.carica('riconosci', pronta?.blob || file, { nome: file.name || 'che-pezzo.jpg' });
      if (!vale()) return;
      if (!r.pezzi.length) throw new Errore('Qui non vedo pezzi. Mettili su un fondo di un colore solo, staccati fra loro, e riprova.');
      if (!pronta) this._apriMappa(r.larghezza, r.altezza);
      const k = this.mappa.larghezza / r.larghezza;
      this.pezzi = r.pezzi.map((q) => ({ ...q, p: q.p.map((v) => v * k), c: q.c.map((v) => v * k) }));
      this.stato = 'pronto';
      this.velo.hidden = true;
      this._segna();
      this.tutta();
      this.cambiata();
    } catch (e) {
      if (!vale()) return;
      this._butta();
      if (!(e instanceof Errore)) console.error(e);
      this._invito(e instanceof Errore ? e.message : 'Questa foto non si apre. Provane un’altra.');
      this.cambiata();
    }
  }

  _apriMappa(larghezza, altezza) {
    const url = this.url || 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
    this.mappa = new Mappa(this.quadro, { larghezza, altezza, strati: [{ id: 'foto', url: () => url, livelli: 1, tessera: Math.max(larghezza, altezza) }],
      etichetta: 'La foto dei pezzi che hai in mano. Tocca un pezzo per sapere dove va.' });
    this.mappa.su('tocca', ({ id }) => id != null && this.scelto(id));
    this.mappa.su('vista', () => this._posa());
    this.mappa.aspetto((f) => {
      const q = this.pezzi[f.id], fatto = q.casella != null && this.messi.has(q.casella);
      if (f.id === this.i) return { bordo: '#ffcf1a', spessore: 5, sopra: true };
      if (fatto) return { bordo: 'transparent', spessore: 0, riempi: 'rgb(16 21 24 / 0.72)' };
      if (!q.n) return { bordo: 'rgb(255 255 255 / 0.45)', spessore: 1.5, riempi: this.url ? null : 'rgb(255 255 255 / 0.08)' };
      return { bordo: '#fff', spessore: 2.5, riempi: this.url ? null : 'rgb(221 227 228 / 0.75)' };
    });
  }

  _segna() {
    this.tag = this.pezzi.map((q, i) => {
      const e = q.n ? numeroPezzo(q.n, () => this.scelto(i)) : h('button', { type: 'button', class: 'numero ignoto', title: 'Questo non lo riconosco', onclick: () => this.scelto(i) }, '?');
      return h('div', {}, e, h('small', {}));
    });
    cambia(this.cartellini, this.tag);
    this.mappa.forme(this.pezzi.map((q, i) => ({ id: i, p: q.p, c: q.c, testo: '' })));
    let somma = 0;
    for (const q of this.pezzi) {
      const x = q.p.filter((_, j) => j % 2 === 0), y = q.p.filter((_, j) => j % 2);
      somma += (Math.max(...x) - Math.min(...x)) * (Math.max(...y) - Math.min(...y));
      q.piede = [q.c[0], Math.max(...y)];
    }
    this.lato = Math.sqrt(somma / this.pezzi.length);
    this._posa();
  }

  /** I numeri stanno al piede dei pezzi, che si devono riconoscere; il posto si legge quando c'è spazio. */
  _posa() {
    if (!this.tag) return;
    const { scala } = this.mappa.vista;
    this.cartellini.classList.toggle('larghi', this.lato * scala > 104);
    this.pezzi.forEach((q, i) => {
      const [x, y] = this.mappa.schermo(...q.piede);
      this.tag[i].style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -50%)`;
    });
  }

  tutta() {
    // un pezzo solo in mezzo a una foto grande: si guarda lui, non il fondo
    this.mappa?.inquadra(this.pezzi.length ? { ids: this.pezzi.map((_, i) => i), margine: 0.35 } : { tutto: true });
  }

  /** Quale pezzo è scelto, quali sono già nel puzzle e che posto dire per ognuno. */
  dipingi({ i, messi, posto }) {
    if (this.stato !== 'pronto') return;
    this.i = i;
    this.messi = messi;
    this.mappa.ridisegna();
    this.pezzi.forEach((q, j) => {
      const e = this.tag[j], fatto = q.casella != null && messi.has(q.casella);
      e.className = [j === i && 'scelto', fatto && 'fatto', q.n && q.s < 3 && 'incerto'].filter(Boolean).join(' ');
      scrivi(e.lastChild, !q.n ? '' : fatto ? 'già messo' : q.casella == null ? 'senza posto' : posto(q.casella));
    });
  }

  /** Il prossimo da mettere, partendo da uno: null se sono finiti. */
  dopo(messi, da = -1) {
    const n = this.pezzi.length, va = (q) => q.n && q.casella != null && !messi.has(q.casella);
    for (let k = 1; k <= n; k++) if (va(this.pezzi[(da + k + n) % n])) return (da + k + n) % n;
    return null;
  }

  /** Il pezzo ritagliato da questa foto. */
  ritaglio(i) {
    const { p, n } = this.pezzi[i];
    if (!this.tela) return n ? this.ctx.pezzo(n) : null;
    const x = p.filter((_, j) => j % 2 === 0), y = p.filter((_, j) => j % 2);
    const x0 = Math.floor(Math.min(...x)) - 1, y0 = Math.floor(Math.min(...y)) - 1;
    const w = Math.ceil(Math.max(...x)) + 1 - x0, hh = Math.ceil(Math.max(...y)) + 1 - y0, k = Math.min(1, 480 / Math.max(w, hh));
    const t = Object.assign(document.createElement('canvas'), { width: Math.ceil(w * k), height: Math.ceil(hh * k) }), c = t.getContext('2d');
    c.scale(k, k);
    c.translate(-x0, -y0);
    c.beginPath();
    for (let j = 0; j < p.length; j += 2) c.lineTo(p[j], p[j + 1]);
    c.clip();
    c.drawImage(this.tela, 0, 0);
    return t.toDataURL('image/png');
  }

  /** «Non è lui»: per questa foto quel pezzo torna sconosciuto. */
  scarta(i) {
    Object.assign(this.pezzi[i], { n: null, casella: null, s: 0 });
    this._segna();
  }
}

// Più pezzi in una volta: chi ha già montato un angolo lo circonda sul puzzle e lo segna tutto insieme.

import { bottone, cambia, conta, h, plurale } from '../nucleo.js';

export class Gruppo {
  /** `messi()` dà le caselle già messe; `fatto(azione, caselle)`, `chiuso()` e `cambiato()` avvisano chi lo apre. */
  constructor({ mappa, quadro, montato, messi, fatto, chiuso, cambiato }) {
    Object.assign(this, { mappa, montato, messi, fatto, chiuso, cambiato });
    this.scelte = new Set();
    this.bozza = null;          // mentre si trascina: { dentro: Set, togli }
    this.telaio = h('i', { class: 'telaio', hidden: true });
    this.lazo = h('div', { class: 'lazo' }, this.telaio);
    quadro.append(this.lazo);
    this.quanti = h('strong', { class: 'cifra' }, '0');
    this.testo = h('p', {});
    this.segna = bottone('Segna come messi', { icona: 'fatto', forte: true, grande: true, su: () => this.conferma() });
    this.togli = bottone('Toglili dal puzzle', { icona: 'torna', grande: true, su: () => this._manda('tolto') });
    this.e = h('section', { class: 'adesso scelti', 'aria-label': 'Più pezzi insieme' }, this.quanti,
      h('div', { class: 'chi', 'aria-live': 'polite' }, h('h2', {}, 'Trascina sui pezzi che hai già montato'), this.testo),
      h('div', { class: 'risposte' }, this.segna, this.togli, bottone('Lascia stare', { quieto: true, su: () => this.chiudi() })));
    this._ascolta();
    this._scrivi();
  }

  /** Le caselle scelte in questo momento, bozza compresa. */
  get dentro() {
    if (!this.bozza) return this.scelte;
    const tutte = new Set(this.scelte);
    for (const k of this.bozza.dentro) this.bozza.togli ? tutte.delete(k) : tutte.add(k);
    return tutte;
  }

  aspetto(k, q) {
    if (this.dentro.has(k)) return { bordo: 'rgb(255 255 255 / 0.8)', spessore: 1, testo: '', sopra: true };
    if (this.messi().has(k)) return { bordo: 'rgb(16 22 25 / 0.3)', spessore: 1, testo: '' };
    return { bordo: q.n ? 'rgb(255 255 255 / 0.2)' : 'rgb(255 255 255 / 0.5)', spessore: 1, testo: '' };
  }

  _ascolta() {
    const { lazo, mappa, montato } = this;
    let da = null;
    const punto = (e) => {
      const r = lazo.getBoundingClientRect();
      return [e.clientX - r.left, e.clientY - r.top];
    };
    lazo.addEventListener('pointerdown', (e) => {
      if (e.button) return;
      lazo.setPointerCapture(e.pointerId);
      da = punto(e);
      const k = this._sotto(...da);
      this.bozza = { dentro: new Set(k == null ? [] : [k]), togli: k != null && this.scelte.has(k) };
      this._mostra();
    });
    lazo.addEventListener('pointermove', (e) => {
      if (!da) return;
      const [x, y] = punto(e), [a, b] = [Math.min(x, da[0]), Math.min(y, da[1])], [w, hh] = [Math.abs(x - da[0]), Math.abs(y - da[1])];
      this.telaio.hidden = w + hh < 6;
      if (this.telaio.hidden) return;
      this.telaio.style.cssText = `left:${a}px;top:${b}px;width:${w}px;height:${hh}px`;
      const [x0, y0] = mappa.punto(a, b), [x1, y1] = mappa.punto(a + w, b + hh);
      this.bozza.dentro = new Set(montato.caselle.flatMap((q, k) => (q.n && q.c[0] > x0 && q.c[0] < x1 && q.c[1] > y0 && q.c[1] < y1 ? [k] : [])));
      this._mostra();
    });
    const via = (tieni) => () => {
      if (!da) return;
      if (tieni) this.scelte = new Set(this.dentro);
      da = this.bozza = null;
      this.telaio.hidden = true;
      this._mostra();
    };
    lazo.addEventListener('pointerup', via(true));
    lazo.addEventListener('pointercancel', via(false));
    // la rotella ingrandisce lo stesso: il lazo sta sopra la mappa
    lazo.addEventListener('wheel', (e) => {
      e.preventDefault();
      mappa.tela.dispatchEvent(new WheelEvent('wheel', e));
    }, { passive: false });
  }

  /** La casella sotto un punto della tela. */
  _sotto(sx, sy) {
    const [x, y] = this.mappa.punto(sx, sy), { caselle, casella } = this.montato;
    let vicina = null, meglio = casella * casella * 0.6;
    caselle.forEach((q, k) => {
      const d = (q.c[0] - x) ** 2 + (q.c[1] - y) ** 2;
      if (q.n && d < meglio) [vicina, meglio] = [k, d];
    });
    return vicina;
  }

  _mostra() {
    this._scrivi();
    this.mappa.maschera('montato', new Set([...this.messi(), ...this.dentro]));
    this.cambiato();
  }

  _scrivi() {
    const messi = this.messi(), tutte = [...this.dentro], gia = tutte.filter((k) => messi.has(k)).length, nuovi = tutte.length - gia;
    this.quanti.textContent = conta(tutte.length);
    cambia(this.testo, !tutte.length ? 'Un clic ne aggiunge o ne toglie uno. Con la rotella ingrandisci.'
      : gia && nuovi ? `${plurale(nuovi, 'pezzo', 'pezzi')} da segnare, ${gia} già ${gia === 1 ? 'messo' : 'messi'}.`
        : gia ? (gia === 1 ? 'È già messo.' : 'Sono già messi.') : nuovi === 1 ? 'Un pezzo da segnare.' : `${conta(nuovi)} pezzi da segnare.`);
    this.segna.disabled = !nuovi;
    this.togli.hidden = !gia || !!nuovi;
    this.segna.hidden = !this.togli.hidden;
  }

  _manda(azione) {
    const messi = this.messi(), caselle = [...this.scelte].filter((k) => messi.has(k) === (azione === 'tolto'));
    if (!caselle.length) return;
    this.chiudi();
    this.fatto(azione, caselle);
  }

  conferma() {
    this._manda('messo');
  }

  distruggi() {
    this.lazo.remove();
  }

  chiudi() {
    this.distruggi();
    this.chiuso();
  }
}

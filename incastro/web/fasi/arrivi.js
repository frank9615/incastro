// Le foto in partenza dal computer: tre alla volta, e quelle che si perdono per strada si riprovano. La coda sta
// fuori dalla schermata: si può andare avanti e indietro nell'app mentre le foto salgono.

import { api, ascolta } from '../nucleo.js';

const INSIEME = 3;
const PROVE = 3;            // quante volte da sola, poi lo chiede
const code = new Map();

/** La coda di un puzzle: è sempre la stessa, anche tornando nella schermata più tardi. */
export function coda(puzzle) {
  if (!code.has(puzzle)) code.set(puzzle, new Coda(puzzle));
  return code.get(puzzle);
}

class Coda {
  constructor(puzzle) {
    this.base = `/api/puzzle/${puzzle}`;
    this.voci = [];             // { file, nome, stato: 'attesa' | 'invio' | 'ferma', quota, errore }
    this.totale = this.fatte = 0;       // di quelle messe in coda da quando era vuota
    this.conferma = false;      // l'utente sa che i numeri cambiano: si può andare avanti
    this.chiedi = null;         // (testo) => Promise<bool>: la schermata lo collega per chiedere conferma
    this.novita = null;         // (foto | null) => {}: è cambiato qualcosa; con la foto appena arrivata
    this._mandate = new Map();  // file già mandati -> id della foto
    ascolta('riaperto', () => this.riprova(this.voci.filter((v) => v.stato === 'ferma' && !v.codice)));
  }

  get attive() {
    return this.voci.filter((v) => v.stato !== 'ferma');
  }

  get ferme() {
    return this.voci.filter((v) => v.stato === 'ferma');
  }

  /** Quanto manca al lotto in corso, da 0 a 1. */
  get quota() {
    return this.totale ? (this.fatte + this.attive.reduce((t, v) => t + v.quota * 0.9, 0)) / this.totale : 0;
  }

  /** Mette in coda i file e dice quanti ne ha saltati perché c'erano già. `note`: gli id delle foto già nel puzzle. */
  aggiungi(file, note) {
    const chiave = (f) => `${f.name}/${f.size}/${f.lastModified}`;
    const gia = new Set(this.voci.map((v) => chiave(v.file)));
    const nuovi = file.filter((f) => !gia.has(chiave(f)) && !note.has(this._mandate.get(chiave(f))));
    if (!this.attive.length) this.totale = this.fatte = 0;
    this.totale += nuovi.length;
    for (const f of nuovi) {
      this.voci.push({ file: f, nome: f.name, chiave: chiave(f), stato: 'attesa', quota: 0, errore: null, codice: 0, prove: 0, note });
    }
    this._muovi();
    return file.length - nuovi.length;
  }

  riprova(voci = this.ferme) {
    if (!voci.length) return;
    if (!this.attive.length) this.totale = this.fatte = 0;
    this.totale += voci.length;
    for (const v of voci) Object.assign(v, { stato: 'attesa', quota: 0, errore: null, codice: 0, prove: 1 });
    this._muovi();
  }

  togli(voci) {
    for (const v of voci) {
      v.freno?.abort();
      if (v.stato !== 'ferma') this.totale--;
      v.stato = 'ferma';
    }
    this.voci = this.voci.filter((v) => !voci.includes(v));
    this._muovi();
  }

  _muovi() {
    let liberi = INSIEME - this.voci.filter((v) => v.stato === 'invio').length;
    for (const v of this.voci) {
      if (liberi > 0 && v.stato === 'attesa' && !v.pausa) {
        liberi--;
        this._manda(v);
      }
    }
    if (!this.attive.length) this.conferma = false;
    this.novita?.(null);
  }

  async _manda(v) {
    Object.assign(v, { stato: 'invio', quota: 0, freno: new AbortController() });
    try {
      const foto = (v.prove && await this._arrivata(v)) || (await api.carica(
        `${this.base}/foto${this.conferma ? '?conferma=1' : ''}`, v.file, { nome: v.nome, segnale: v.freno.signal,
          avanza: (q) => {
            v.quota = q;
            this.novita?.(null);
          } })).foto;
      this._mandate.set(v.chiave, foto.id);
      this.fatte++;
      this.voci = this.voci.filter((x) => x !== v);
      this.novita?.(foto);
    } catch (e) {
      if (v.freno.signal.aborted) return;
      if (e.conferma) await this._chiedi(e.message);
      else this._ferma(v, e);
      if (e.conferma && this.voci.includes(v)) v.stato = 'attesa';
    }
    this._muovi();
  }

  /** La risposta può essersi persa dopo che la foto era arrivata: allora è già nel puzzle, col suo nome. */
  async _arrivata(v) {
    const presi = new Set(this._mandate.values());
    const { foto } = await api.get(this.base);
    return foto.find((f) => f.nome === v.nome && !v.note.has(f.id) && !presi.has(f.id));
  }

  /** Non è andata. Se il server ha risposto che la foto non va, riprovare non serve; se non ha risposto si riprova. */
  _ferma(v, e) {
    v.prove++;
    Object.assign(v, { quota: 0, errore: e.message, codice: e.stato || 0 });
    if ((e.stato && e.stato < 500) || v.prove >= PROVE) {
      v.stato = 'ferma';
      this.totale--;
      return;
    }
    Object.assign(v, { stato: 'attesa', pausa: true });
    setTimeout(() => {
      v.pausa = false;
      this._muovi();
    }, 700 * 2 ** v.prove);
  }

  /** Il montaggio è iniziato: si chiede una volta sola per tutto il lotto. */
  async _chiedi(testo) {
    this._domanda ??= Promise.resolve(this.chiedi?.(testo) ?? false).finally(() => { this._domanda = null; });
    if (await this._domanda) this.conferma = true;
    else this.togli(this.attive);
  }
}

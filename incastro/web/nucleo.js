// I pezzi comuni della pagina: elementi, chiamate al server, eventi, avvisi, dialoghi.

import { CLAUDE, ICONE } from './icone.js';

// --- elementi ------------------------------------------------------------------------------------

/** h('button', { class: 'bottone', onclick: f, 'aria-label': '...' }, icona('foto'), 'Testo')
 *  Gli attributi null o false non si scrivono; i figli null si saltano; le liste si aprono. */
export function h(tag, attributi, ...figli) {
  const e = document.createElement(tag);
  for (const [nome, valore] of Object.entries(attributi || {})) {
    if (valore == null || valore === false) continue;
    if (nome.startsWith('on')) e.addEventListener(nome.slice(2), valore);
    else if (nome === 'style' && typeof valore === 'object') {
      for (const [k, v] of Object.entries(valore)) e.style.setProperty(k, v);
    } else if (nome in e && typeof valore !== 'string' && nome !== 'list') e[nome] = valore;
    else e.setAttribute(nome, valore === true ? '' : valore);
  }
  metti(e, ...figli);
  return e;
}

/** Aggiunge figli (testi, elementi, liste); quelli null o false si saltano. */
export function metti(e, ...figli) {
  for (const f of figli.flat(Infinity)) if (f != null && f !== false) e.append(f);
  return e;
}

/** Svuota e riempie di nuovo. */
export function cambia(e, ...figli) {
  e.replaceChildren();
  return metti(e, ...figli);
}

/** Cambia il testo solo se è diverso: non disturba chi sta selezionando o ascoltando la pagina. */
export function scrivi(e, testo) {
  if (e.textContent !== String(testo)) e.textContent = testo;
}

/** Icona del set (i nomi sono in icone.js); 'claude' è il simbolo ufficiale. */
export function icona(nome) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const d = nome === 'claude' ? CLAUDE : ICONE[nome];
  if (!d) throw new Error(`Icona sconosciuta: ${nome}`);
  svg.setAttribute('viewBox', nome === 'claude' ? '0 0 24 24' : '0 0 256 256');
  svg.setAttribute('class', nome === 'claude' ? 'icona claude' : 'icona');
  svg.setAttribute('aria-hidden', 'true');
  const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  p.setAttribute('d', d);
  svg.append(p);
  return svg;
}

/** Un bottone: bottone('Risolvi', { icona: 'pezzo', forte: true, su: fn }). Se `su` restituisce una
 *  promessa il bottone resta spento finché non finisce; gli errori diventano un avviso. */
export function bottone(testo, { icona: i, su, forte, quieto, pericolo, grande, solo, ...altri } = {}) {
  const classi = ['bottone', forte && 'forte', quieto && 'quieto', pericolo && 'pericolo', grande && 'grande',
    solo && 'tondo'].filter(Boolean).join(' ');
  const b = h('button', { type: 'button', class: classi, ...(solo ? { 'aria-label': testo, title: testo } : {}), ...altri },
    i && icona(i), !solo && testo);
  if (su) {
    b.addEventListener('click', async (e) => {
      if (b.getAttribute('aria-busy')) return;
      try {
        const r = su(e);
        if (r?.then) {
          b.setAttribute('aria-busy', 'true');
          b.disabled = true;
          await r;
        }
      } catch (err) {
        guaio(err);
      } finally {
        if (b.getAttribute('aria-busy')) {
          b.removeAttribute('aria-busy');
          b.disabled = false;
        }
      }
    });
  }
  return b;
}

/** Il numero di un pezzo; con `su` è un bottone che porta al pezzo. */
export function numeroPezzo(n, su) {
  return su ? h('button', { type: 'button', class: 'numero', title: `Mostra il pezzo ${n}`, onclick: () => su(n) }, String(n))
    : h('span', { class: 'numero' }, String(n));
}

/** La barra di avanzamento; si aggiorna con barra.quota(0.4). */
export function avanzamento(quota = 0) {
  const b = h('div', { class: 'avanzamento', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100' }, h('i'));
  b.quota = (q) => {
    b.style.setProperty('--quota', Math.max(0, Math.min(1, q || 0)));
    b.setAttribute('aria-valuenow', Math.round((q || 0) * 100));
  };
  b.quota(quota);
  return b;
}

// --- parole --------------------------------------------------------------------------------------

const _numeri = new Intl.NumberFormat('it-IT', { useGrouping: 'always' });
/** 1008 -> "1.008". I numeri dei pezzi invece si scrivono senza punto. */
export const conta = (n) => _numeri.format(n ?? 0);
/** plurale(1, 'pezzo', 'pezzi') -> "1 pezzo" */
export const plurale = (n, uno, molti) => `${conta(n)} ${n === 1 ? uno : molti}`;
/** "riga 3, colonna 12" */
export const posto = (casella, colonne) => `riga ${Math.floor(casella / colonne) + 1}, colonna ${(casella % colonne) + 1}`;

/** Quanto tempo fa, per le schede e i messaggi (secondi dal 1970). */
export function quando(t) {
  const s = Date.now() / 1000 - t;
  if (s < 90) return 'adesso';
  if (s < 3600) return `${Math.round(s / 60)} minuti fa`;
  const d = new Date(t * 1000), oggi = new Date();
  const ora = d.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
  if (d.toDateString() === oggi.toDateString()) return `oggi alle ${ora}`;
  oggi.setDate(oggi.getDate() - 1);
  if (d.toDateString() === oggi.toDateString()) return `ieri alle ${ora}`;
  return d.toLocaleDateString('it-IT', { day: 'numeric', month: 'long', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
}

// --- server --------------------------------------------------------------------------------------

/** Un errore con una frase che si può mostrare così com'è. `conferma`: basta ripetere la chiamata con `?conferma=1`. */
export class Errore extends Error {
  constructor(messaggio, stato = 0, conferma = false) {
    super(messaggio);
    Object.assign(this, { stato, conferma });
  }
}

const SPENTA = 'Incastro non risponde. Controlla che il programma sia aperto sul computer.';

async function _leggi(r) {
  let dati = null;
  try {
    dati = await r.json();
  } catch { /* risposta senza corpo */ }
  if (!r.ok) throw new Errore(dati?.errore || `Qualcosa non ha funzionato (codice ${r.status}).`, r.status, !!dati?.conferma);
  return dati;
}

async function _chiama(metodo, percorso, corpo) {
  let r;
  try {
    r = await fetch(percorso, {
      method: metodo,
      headers: corpo === undefined ? {} : { 'Content-Type': 'application/json' },
      body: corpo === undefined ? undefined : JSON.stringify(corpo),
    });
  } catch {
    throw new Errore(SPENTA);
  }
  return _leggi(r);
}

export const api = {
  get: (p) => _chiama('GET', p),
  post: (p, corpo = {}) => _chiama('POST', p, corpo),
  put: (p, corpo) => _chiama('PUT', p, corpo),
  patch: (p, corpo) => _chiama('PATCH', p, corpo),
  del: (p) => _chiama('DELETE', p),

  /** Manda i byte di un file; `avanza(0..1)` segue il caricamento. */
  carica(percorso, file, { nome = file.name, avanza, segnale } = {}) {
    return new Promise((bene, male) => {
      const x = new XMLHttpRequest();
      x.open('POST', percorso);
      x.setRequestHeader('Content-Type', 'application/octet-stream');
      if (nome) x.setRequestHeader('X-Nome', encodeURIComponent(nome));
      x.upload.onprogress = (e) => e.lengthComputable && avanza?.(e.loaded / e.total);
      x.onerror = () => male(new Errore(SPENTA));
      x.onabort = () => male(new Errore('Caricamento fermato.'));
      x.onload = () => {
        let dati = null;
        try {
          dati = JSON.parse(x.responseText);
        } catch { /* senza corpo */ }
        if (x.status >= 200 && x.status < 300) bene(dati);
        else male(new Errore(dati?.errore || `Il file non è arrivato (codice ${x.status}).`, x.status, !!dati?.conferma));
      };
      segnale?.addEventListener('abort', () => x.abort());
      x.send(file);
    });
  },
};

/** Gli eventi del server. `ascolta(tipo, fn)` restituisce la funzione per smettere; tipo '*' = tutti.
 *  Quando il collegamento torna dopo una caduta arriva l'evento 'riaperto': si rilegge tutto. */
const _orecchie = new Map();
export function ascolta(tipo, fn) {
  if (!_orecchie.has(tipo)) _orecchie.set(tipo, new Set());
  _orecchie.get(tipo).add(fn);
  return () => _orecchie.get(tipo)?.delete(fn);
}

export function annuncia(evento) {
  for (const t of [evento.tipo, '*']) for (const fn of [...(_orecchie.get(t) || [])]) fn(evento);
}

let _flusso = null, _caduto = false;
export function apriEventi() {
  if (_flusso) return;
  _flusso = new EventSource('/api/eventi');
  _flusso.onmessage = (m) => {
    try {
      annuncia(JSON.parse(m.data));
    } catch { /* battito o riga rovinata */ }
  };
  _flusso.onopen = () => {
    if (_caduto) annuncia({ tipo: 'riaperto' });
    _caduto = false;
  };
  _flusso.onerror = () => {
    if (!_caduto) annuncia({ tipo: 'caduto' });
    _caduto = true;
    if (_flusso.readyState === EventSource.CLOSED) {
      _flusso = null;
      setTimeout(apriEventi, 2000);
    }
  };
}

/** Chiude il flusso; `apriEventi` lo riapre. Il telefono lo fa quando la pagina va in secondo piano: una linea
 *  rimasta aperta mentre dorme sembra viva e non porta più niente. */
export function chiudiEventi() {
  _flusso?.close();
  _flusso = null;
}

// --- avvisi e dialoghi ---------------------------------------------------------------------------

let _pila = null;
/** Una frase che passa in basso. `azione`: { testo, su }. Gli errori restano di più. */
export function avviso(testo, { male = false, azione, dura = male ? 9000 : 4500 } = {}) {
  if (!_pila?.isConnected) {
    _pila = h('div', { class: 'avvisi', role: 'status', 'aria-live': 'polite' });
    document.body.append(_pila);
  }
  const via = () => a.remove();
  const a = h('div', { class: male ? 'avviso male' : 'avviso' }, h('span', {}, testo),
    azione && bottone(azione.testo, { su: () => { via(); return azione.su(); } }));
  while (_pila.children.length > 2) _pila.firstChild.remove();
  _pila.append(a);
  setTimeout(via, dura);
  return via;
}

/** Mostra un errore preso da qualsiasi parte. */
export function guaio(e) {
  if (!(e instanceof Errore)) console.error(e);
  avviso(e instanceof Errore ? e.message : 'Qualcosa non ha funzionato nella pagina. Ricaricala e riprova.', { male: true });
}

/** Apre un dialogo e aspetta: dialogo({ titolo, corpo, azioni: [{ testo, valore, forte, pericolo }] }).
 *  Restituisce il valore dell'azione scelta, o null se si chiude. `corpo` può essere una funzione che
 *  riceve `chiudi(valore)`. */
export function dialogo({ titolo, corpo, azioni = [{ testo: 'Chiudi', valore: null }], larghezza }) {
  return new Promise((bene) => {
    let esito = null;
    const chiudi = (v = null) => {
      esito = v;
      d.close();
    };
    const id = `d${Math.random().toString(36).slice(2)}`;
    const d = h('dialog', { class: 'dialogo', 'aria-labelledby': id, style: larghezza ? { width: `min(${larghezza}px, calc(100vw - 32px))` } : {} },
      h('div', {}, h('h2', { id }, titolo), typeof corpo === 'function' ? corpo(chiudi) : typeof corpo === 'string' ? h('p', {}, corpo) : corpo,
        azioni.length ? h('div', { class: 'fila' }, azioni.map((a) => bottone(a.testo, { ...a, su: () => chiudi(a.valore), testo: undefined, valore: undefined }))) : null));
    d.addEventListener('close', () => {
      d.remove();
      bene(esito);
    });
    d.addEventListener('pointerdown', (e) => {
      if (e.target === d) chiudi();
    });
    document.body.append(d);
    d.showModal();
  });
}

/** Chiede conferma: true o false. */
export const conferma = ({ titolo, testo, si = 'Continua', no = 'Annulla', pericolo = false }) => dialogo({
  titolo, corpo: testo, azioni: [{ testo: no, valore: false }, { testo: si, valore: true, forte: !pericolo, pericolo }],
}).then(Boolean);

// --- percorsi ------------------------------------------------------------------------------------

/** '#/p/6ca102ec/foto' -> { puzzle: '6ca102ec', fase: 'foto' } */
export function dove() {
  const m = location.hash.match(/^#\/p\/([\w-]+)(?:\/(\w+))?/);
  return m ? { puzzle: m[1], fase: m[2] || null } : { puzzle: null, fase: null };
}

export const vai = (percorso) => {
  location.hash = percorso;
};

/** Aspetta che le chiamate si calmino: utile per i campi di testo e i cursori. */
export function conCalma(fn, ms = 250) {
  let t;
  return (...a) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...a), ms);
  };
}

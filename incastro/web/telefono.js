// Il telefono sul tavolo: fotografa i pezzi, guida il montaggio col pollice, chiede a Claude.
//
// Un telefono si addormenta, perde il Wi-Fi e torna di continuo. Per questo quello che si vede viene sempre dal
// computer, riletto a ogni risveglio, e quello che si fa (le foto, i pezzi messi) sta in una coda che riprova da
// sola finché il computer non ha risposto.

import {
  api, apriEventi, ascolta, avanzamento, avviso, bottone, cambia, chiudiEventi, conCalma, conferma, conta, dialogo, dove,
  Errore, guaio, h, icona, metti, numeroPezzo, plurale, posto, scrivi, vai,
} from './nucleo.js';

const app = document.getElementById('app');
const FOTO_INSIEME = 2;         // foto che partono insieme
const MUTO = 'Il computer non risponde. Riprovo da solo.';
const GIALLO = '#ffcf1a';

let stato = null;               // l'ultima risposta di /api/stato
let puzzle = null;              // il puzzle aperto
let qui = null;                 // la schermata aperta: { tipo, id, aggiorna(), lavoro(), foto(), stato(), smonta() }

// --- attrezzi --------------------------------------------------------------------------------------

const dopo = (ms) => new Promise((bene) => setTimeout(bene, ms));
const base = (id = puzzle.id) => `/api/puzzle/${id}`;
const senzaMoto = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const densita = () => Math.min(devicePixelRatio || 1, 3);
/** Dalla galleria di un iPhone o di un iPad le foto HEIC arrivano già in JPEG solo se si chiede il JPEG per nome.
 *  Un iPad si presenta come un Mac: lo tradisce lo schermo che si tocca. */
const DELLA_GALLERIA = /iPhone|iPad/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1)
  ? { accept: 'image/jpeg,image/png' } : {};

/** Una risposta che non arriva in tempo vale come una rete caduta: un telefono non se ne accorge da solo. */
const entro = (promessa, ms = 12000) => Promise.race([promessa, dopo(ms).then(() => { throw new Errore(MUTO); })]).then((r) => {
  collegato(true);
  return r;
}, (e) => {
  collegato(!!e.stato);
  throw e;
});
/** Vero se vale la pena riprovare: non ha risposto nessuno, oppure il computer ha avuto un inciampo. */
const passera = (e) => !(e instanceof Errore) || !e.stato || e.stato >= 500 || e.stato === 408;

/** Un ricordo piccolo nella memoria del telefono; se è vietata si fa senza. */
const ricordo = {
  leggi(chiave) {
    try {
      return JSON.parse(localStorage.getItem(`incastro-${chiave}`));
    } catch {
      return null;
    }
  },
  scrivi(chiave, valore) {
    try {
      if (valore == null) localStorage.removeItem(`incastro-${chiave}`);
      else localStorage.setItem(`incastro-${chiave}`, JSON.stringify(valore));
    } catch { /* piena o vietata */ }
  },
};

/** La fotocamera del telefono, o la galleria. Si apre con .click() dentro a un tocco. */
function ingresso(attributi, su) {
  const i = h('input', { type: 'file', accept: 'image/*', class: 'solo-voce', tabindex: '-1', 'aria-hidden': 'true', ...attributi });
  i.addEventListener('change', () => {
    const scelte = [...i.files];
    i.value = '';               // la stessa foto si deve poter riscegliere
    if (scelte.length) su(scelte);
  });
  return i;
}

/** Una copia più piccola di una foto, già dritta: { blob, larghezza, altezza }. Una alla volta: aperte tutte
 *  insieme riempirebbero la memoria del telefono. */
let _fila = Promise.resolve();
function riduci(file, lato, qualita = 0.86) {
  const fai = async () => {
    const url = URL.createObjectURL(file), im = new Image();
    try {
      im.src = url;
      await im.decode();
      const k = Math.min(1, lato / Math.max(im.naturalWidth, im.naturalHeight));
      const tela = h('canvas', { width: Math.round(im.naturalWidth * k), height: Math.round(im.naturalHeight * k) });
      tela.getContext('2d').drawImage(im, 0, 0, tela.width, tela.height);
      const fuori = { larghezza: tela.width, altezza: tela.height };
      fuori.blob = await new Promise((bene) => tela.toBlob(bene, 'image/jpeg', qualita));
      tela.width = tela.height = 0;
      if (!fuori.blob) throw new Error('tela vuota');
      return fuori;
    } finally {
      URL.revokeObjectURL(url);
    }
  };
  return (_fila = _fila.then(fai, fai));
}

/** Un'immagine pronta da disegnare, tenuta da parte: il pezzo dopo deve comparire subito. */
const _immagini = new Map();
function immagine(url) {
  let p = _immagini.get(url);
  if (!p) {
    const im = new Image();
    im.src = url;
    p = im.decode().then(() => im);
    p.catch(() => _immagini.delete(url));
  }
  _immagini.delete(url);
  _immagini.set(url, p);
  if (_immagini.size > 24) _immagini.delete(_immagini.keys().next().value);
  return p;
}

const versione = (nome) => (nome === 'tavolo' ? puzzle.raccolta : puzzle.soluzione)?.versione ?? 0;

/** 'tavolo' o 'montato': le sagome, lette una volta per versione. */
const _scene = new Map();
function scena(nome) {
  const chiave = `${base()}/${nome}.json?v=${versione(nome)}`;
  if (!_scene.has(chiave)) {
    const p = api.get(chiave);
    p.catch(() => _scene.delete(chiave));
    if (_scene.size > 3) _scene.delete(_scene.keys().next().value);
    _scene.set(chiave, p);
  }
  return _scene.get(chiave);
}

function tessera(nome) {
  const v = versione(nome), b = base();
  return (liv, x, y) => `${b}/${nome}/${liv}/${x}_${y}.jpg?v=${v}`;
}
const strato = (nome, s, altro) => ({ id: nome, livelli: s.livelli, tessera: s.tessera, opacita: 1, url: tessera(nome), ...altro });
const ritaglio = (n) => `${base()}/pezzo/${n}.png?px=300&v=${versione('tavolo')}`;

/** Il visore si scarica solo quando serve davvero. */
let _visore = null;
async function nuovaMappa(posto_, opzioni) {
  _visore ??= import('./mappa.js').catch((e) => {
    _visore = null;
    throw e;
  });
  const { Mappa } = await _visore;
  const m = new Mappa(posto_, opzioni);
  if (m.tetto) m.tetto = Math.min(m.tetto, 6e7);        // due mappe aperte su un telefono di qualche anno fa
  return m;
}

/** Tiene acceso lo schermo mentre partono le foto, se il browser lo permette: in http di solito no. */
let _veglia = null, _sveglio = false;
async function tieniAcceso(si) {
  _sveglio = si;
  if (!navigator.wakeLock) return;
  try {
    if (si && !_veglia && !document.hidden) {
      _veglia = await navigator.wakeLock.request('screen');
      _veglia.addEventListener('release', () => { _veglia = null; });
      if (!_sveglio) await _veglia?.release();
    } else if (!si) await _veglia?.release();
  } catch { /* batteria scarica o non permesso: si va avanti lo stesso */ }
}

// --- foto in partenza ------------------------------------------------------------------------------

/** Le foto non ancora arrivate: { chiave, puzzle, nome, file, mini, quota, stato, errore, prove, dopo, alposto }.
 *  `stato`: 'attesa', 'invio' o 'no' (il computer non la vuole); `alposto`: la foto da togliere quando arriva. */
const partenze = [];
/** Le copie piccole fatte qui, anche dopo l'arrivo: si vedono subito, senza riscaricarle. foto -> { url, ... } */
const copie = new Map();
let _serie = 0;

/** Una foto scattata non si deve perdere. Mentre la fotocamera è aperta il telefono può chiudere la pagina: quello
 *  che non è ancora arrivato al computer sta anche qui, e alla riapertura riparte. */
const cassetto = {
  async fai(modo, fn) {
    try {
      this.db ??= new Promise((bene, male) => {
        const r = indexedDB.open('incastro', 1);
        r.onupgradeneeded = () => r.result.createObjectStore('foto', { autoIncrement: true });
        r.onsuccess = () => bene(r.result);
        r.onerror = () => male(r.error);
      });
      const db = await this.db;
      return await new Promise((bene, male) => {
        const r = fn(db.transaction('foto', modo).objectStore('foto'));
        r.onsuccess = () => bene(r.result);
        r.onerror = () => male(r.error);
      });
    } catch {
      return null;              // navigazione privata o spazio finito: resta la coda in memoria
    }
  },
  metti: (c) => cassetto.fai('readwrite', (s) => s.add({ puzzle: c.puzzle, nome: c.nome, file: c.file, alposto: c.alposto })),
  togli: (c) => c.cassetto?.then((k) => k != null && cassetto.fai('readwrite', (s) => s.delete(k))),
  async leggi() {
    const [chiavi, voci] = await Promise.all([cassetto.fai('readonly', (s) => s.getAllKeys()), cassetto.fai('readonly', (s) => s.getAll())]);
    return (voci || []).map((v, i) => ({ ...v, cassetto: Promise.resolve(chiavi?.[i]) }));
  },
};

/** Ogni foto ha un nome suo: se la risposta si perde per strada, dal nome si capisce che era già arrivata. */
function nomeLibero(nome) {
  const presi = new Set([...puzzle.foto.map((f) => f.nome), ...partenze.map((c) => c.nome)]);
  const [, inizio, fine] = nome.match(/^(.*?)(\.\w+)?$/);
  let libero = nome;
  for (let k = 2; presi.has(libero); k++) libero = `${inizio} (${k})${fine || ''}`;
  return libero;
}

function aggiungi(file, { scatto = false, alposto = null } = {}) {
  const ora = new Date().toLocaleTimeString('it-IT').replaceAll(':', '.');
  for (const f of file) {
    const c = {
      chiave: `p${++_serie}`, puzzle: puzzle.id, nome: nomeLibero(scatto ? `Scatto delle ${ora}.jpg` : f.name || 'foto.jpg'),
      file: f, copia: null, quota: 0, stato: 'attesa', errore: null, prove: 0, dopo: 0, alposto,
    };
    alposto = null;             // se ne sceglie più d'una, solo la prima prende il posto di quella da rifare
    c.cassetto = cassetto.metti(c);
    partenze.push(c);
    copiaPiccola(c);
  }
  muovi();
}

async function copiaPiccola(c) {
  try {
    const { blob, larghezza, altezza } = await riduci(c.file, 1400, 0.8);
    c.copia = { url: URL.createObjectURL(blob), larghezza, altezza };
    if (c.foto) copie.set(c.foto, c.copia);
    qui?.foto?.();
  } catch { /* un formato che questo telefono non sa mostrare: il computer sì */ }
}

/** Fa partire le foto che possono partire. */
function muovi() {
  const ora = Date.now();
  let liberi = FOTO_INSIEME - partenze.filter((c) => c.stato === 'invio').length;
  for (const c of [...partenze]) {
    if (liberi <= 0) break;
    if (c.stato !== 'attesa' || c.dopo > ora) continue;
    liberi--;
    manda(c);
  }
  tieniAcceso(partenze.some((c) => c.stato !== 'no'));
  qui?.foto?.();
}

async function manda(c) {
  Object.assign(c, { stato: 'invio', quota: 0 });
  const freno = new AbortController();
  let mosso = Date.now();
  // se il Wi-Fi sparisce a metà il browser può restare in attesa per minuti: dopo un po' di silenzio si riparte
  const guardia = setInterval(() => Date.now() - mosso > (c.quota >= 1 ? 45000 : 12000) && freno.abort(), 1500);
  try {
    let foto = null;
    if (c.prove) foto = (await entro(api.get(base(c.puzzle)))).foto.find((f) => f.nome === c.nome);
    foto ??= (await api.carica(`${base(c.puzzle)}/foto?conferma=1`, c.file, {
      nome: c.nome,
      segnale: freno.signal,
      avanza: (q) => {
        mosso = Date.now();
        c.quota = q;
        qui?.foto?.(c);
      },
    })).foto;
    arrivata(c, foto);
  } catch (e) {
    c.prove++;
    if (e.stato === 404) lascia(c);     // il puzzle non c'è più
    else if (passera(e) && !(e.stato >= 500 && c.prove > 4)) {
      const pausa = Math.min(15000, 1000 * 2 ** (c.prove - 1));
      Object.assign(c, { stato: 'attesa', quota: 0, dopo: Date.now() + pausa });
      setTimeout(muovi, pausa + 20);
    } else Object.assign(c, { stato: 'no', errore: e.message });
  } finally {
    clearInterval(guardia);
    muovi();
  }
}

function arrivata(c, foto) {
  c.foto = foto.id;
  if (c.copia) copie.set(foto.id, c.copia);
  lascia(c);
  if (puzzle?.id !== c.puzzle) return;
  if (!puzzle.foto.some((f) => f.id === foto.id)) puzzle.foto.push(foto);
  qui?.foto?.(c);
  if (c.alposto) api.del(`${base(c.puzzle)}/foto/${c.alposto}?conferma=1`).then(prendi, () => {});
}

function lascia(c) {
  const i = partenze.indexOf(c);
  if (i >= 0) partenze.splice(i, 1);
  cassetto.togli(c);
}

/** Le foto rimaste a metà l'ultima volta che la pagina era aperta. */
async function riprendiFoto() {
  for (const v of await cassetto.leggi()) {
    if (!v.file?.size) {
      cassetto.togli(v);
      continue;
    }
    const c = { ...v, chiave: `p${++_serie}`, copia: null, quota: 0, stato: 'attesa', errore: null, prove: 1, dopo: 0 };
    partenze.push(c);
    copiaPiccola(c);
  }
  if (partenze.length) muovi();
}

// --- pezzi messi, in partenza ----------------------------------------------------------------------

/** Quello che si è toccato e il computer non sa ancora: [{ azione, casella }]. Sta anche nella memoria del
 *  telefono, così un pezzo messo col Wi-Fi spento non si dimentica. */
let coda = [];
let _svuoto = null, _attesaCoda = 0;
const salvaCoda = () => ricordo.scrivi(`coda-${puzzle.id}`, coda.length ? coda : null);

function leggiCoda() {
  coda = ricordo.leggi(`coda-${puzzle.id}`) || [];
  if (coda.length) svuotaCoda();
}

function accoda(azione, casella) {
  coda.push({ azione, casella });
  salvaCoda();
  svuotaCoda();
}

/** Manda le azioni al computer, nell'ordine in cui sono state fatte; quelle uguali di fila partono insieme. */
function svuotaCoda() {
  _svuoto ??= _svuota().finally(() => {
    _svuoto = null;
    qui?.aggiorna?.();
  });
  return _svuoto;
}

async function _svuota() {
  if (!puzzle) return;
  clearTimeout(_attesaCoda);
  const id = puzzle.id;
  let inciampi = 0;
  while (coda.length && puzzle?.id === id) {
    const { azione } = coda[0], altra = coda.findIndex((a) => a.azione !== azione);
    const insieme = coda.slice(0, altra < 0 ? 50 : altra);
    try {
      const r = await entro(api.post(`${base(id)}/montaggio`, { azione, caselle: insieme.map((a) => a.casella) }));
      if (puzzle?.id !== id) return;
      coda.splice(0, insieme.length);
      salvaCoda();
      inciampi = 0;
      prendi(r.puzzle);
    } catch (e) {
      if (puzzle?.id !== id) return;
      if (passera(e) && !(e.stato >= 500 && ++inciampi > 3)) {
        _attesaCoda = setTimeout(svuotaCoda, 3000);
        return;
      }
      // il computer ha detto di no: si torna a quello che sa lui
      coda.splice(0, insieme.length);
      salvaCoda();
      avviso(e.message, { male: true });
      rileggi();
    }
  }
}

// --- collegamento ----------------------------------------------------------------------------------

const striscia = h('div', { class: 't-rete', role: 'status', hidden: true }, icona('rete'), h('span', {}, 'Non sento il computer. Riprovo da solo.'));
const schermo = h('div', { class: 't-schermo' });
let _caduta = 0, _nascosta = 0, _chiusura = 0;

function collegato(si) {
  if (si) {
    clearTimeout(_caduta);
    _caduta = 0;
    striscia.hidden = true;
  } else {
    _caduta ||= setTimeout(() => {
      striscia.hidden = false;
    }, 2500);
  }
}

/** Dopo un'assenza si rilegge tutto e si rimanda quello che era rimasto. */
function sveglia() {
  if (!qui) return;
  rileggi();
  leggiStato().catch(() => {});
  for (const c of partenze) c.dopo = 0;
  muovi();
  svuotaCoda();
  if (_sveglio) tieniAcceso(true);
}

ascolta('caduto', () => collegato(false));
ascolta('riaperto', () => {
  collegato(true);
  sveglia();
});
addEventListener('offline', () => collegato(false));
addEventListener('online', sveglia);
addEventListener('pageshow', (e) => e.persisted && sveglia());
document.addEventListener('visibilitychange', () => {
  clearTimeout(_chiusura);
  if (document.hidden) {
    _nascosta = Date.now();
    _chiusura = setTimeout(chiudiEventi, 25000);        // chi apre la fotocamera per un attimo resta collegato
    return;
  }
  if (Date.now() - _nascosta > 4000) {
    chiudiEventi();
    apriEventi();
  }
  sveglia();
});

async function leggiStato() {
  stato = await entro(api.get('/api/stato'));
  qui?.stato?.();
  return stato;
}

/** Il puzzle come lo dà il computer. Le risposte in ritardo, più vecchie di quella che c'è, non contano. */
function prendi(p) {
  if (!p?.id || p.id !== dove().puzzle || (puzzle?.id === p.id && p.aggiornato < puzzle.aggiornato)) return;
  puzzle = p;
  mostra();
}

let _lettura = 0;
const rileggi = conCalma(async () => {
  const id = dove().puzzle, questa = ++_lettura;
  if (!id) return;
  try {
    const p = await entro(api.get(base(id)));
    if (questa === _lettura) prendi(p);
  } catch (e) {
    if (e.stato === 404) sparito();
    else if (e.stato === 401 || e.stato === 403) scaduto();
    else if (questa === _lettura) setTimeout(rileggi, 4000);
  }
}, 50);

ascolta('puzzle', (e) => e.puzzle === dove().puzzle && rileggi());
ascolta('elenco', () => leggiStato().then(() => {
  if (puzzle && !stato.puzzle.some((p) => p.id === puzzle.id)) rileggi();      // eliminato? lo dice la risposta
}).catch(() => {}));
ascolta('stato', () => leggiStato().catch(() => {}));
ascolta('lavoro', (e) => {
  if (e.puzzle !== puzzle?.id) return;
  const cambiato = puzzle.lavoro?.tipo !== e.lavoro?.tipo;
  puzzle.lavoro = e.lavoro;
  qui?.lavoro?.(e.lavoro);
  if (cambiato) rileggi();      // cominciato o finito: può volerci un'altra schermata
});

// --- pezzi della pagina ----------------------------------------------------------------------------

/** La fascia in alto: il nome del puzzle (si tocca per cambiare) e i tasti che non servono spesso. */
function testa({ cerca } = {}) {
  const nome = h('span', { class: 't-titolo' }), sotto = h('span', { class: 't-sotto cifre' });
  const claude = bottone('Chiedi', { icona: 'claude', quieto: true, 'aria-label': 'Chiedi a Claude', su: () => { apriChat(); } });
  const e = h('header', { class: 't-testa' },
    h('button', { type: 'button', class: 't-nome', 'aria-haspopup': 'dialog', onclick: () => { menu(); } }, h('span', {}, nome, icona('giu')), sotto),
    cerca && bottone('Ho un pezzo in mano', { icona: 'cerca', solo: true, quieto: true, su: cerca }), claude);
  e.scrivi = (testo) => {
    scrivi(nome, puzzle.nome || 'Puzzle');
    scrivi(sotto, testo || '');
    claude.classList.toggle('al-lavoro', puzzle.claude?.stato === 'al lavoro');
  };
  return e;
}

/** Quello che si raggiunge dal nome in alto: le altre schermate, l'ordine, gli altri puzzle. */
async function menu() {
  const risolto = puzzle.soluzione?.stato === 'pronta', m = puzzle.montaggio, id = puzzle.id;
  await dialogo({
    titolo: puzzle.nome || 'Puzzle',
    azioni: [],
    corpo: (chiudi) => {
      const voce = (testo, nome, percorso, attiva) => h('button', {
        type: 'button', class: 't-voce', 'aria-current': attiva ? 'page' : null,
        onclick: () => {
          chiudi();
          vai(percorso);
        },
      }, icona(nome), h('span', {}, testo), attiva && icona('fatto'));
      const modo = (testo, quale) => bottone(testo, {
        'aria-pressed': String((m.ordine || 'bordo') === quale),
        su: async () => {
          chiudi();
          prendi((await api.post(`${base(id)}/montaggio`, { azione: 'ordine', modo: quale })).puzzle);
        },
      });
      return h('div', { class: 't-menu' },
        risolto && voce('Montaggio', 'pezzo', `#/p/${id}`, qui.tipo === 'monta'),
        voce('Foto dei pezzi', 'fotocamera', `#/p/${id}/foto`, qui.tipo === 'scatta'),
        voce('Tutti i puzzle', 'elenco', '#/'),
        risolto && m.prossima != null && h('div', { class: 't-ordine' }, h('span', {}, 'Si comincia'),
          h('div', { class: 'scelta' }, modo('dal bordo', 'bordo'), modo('riga per riga', 'righe'))));
    },
  });
}

/** Quanto girare un pezzo, detto come lo si dice a voce: accanto c'è la freccia. `g`: gradi in senso orario. */
function giro(g) {
  const a = Math.abs(g), verso = g > 0 ? 'a destra' : 'a sinistra';
  if (a < 12) return 'È già dritto';
  if (a < 60) return `Un po’ ${verso}`;
  if (a < 115) return `Un quarto ${verso}`;
  return a < 158 ? 'Quasi mezzo giro' : 'Mezzo giro';
}

/** «in alto a destra»: in quale parte dell'immagine sta un punto. Le soglie sono quelle di `fasi/pezzo.js`: dello
 *  stesso pezzo telefono e computer devono dire la stessa cosa. */
function zona([x, y], larghezza, altezza) {
  const o = x / larghezza, v = y / altezza;
  const alto = v < 0.34 ? 'in alto' : v > 0.66 ? 'in basso' : '';
  return [alto, o < 0.36 ? 'a sinistra' : o > 0.64 ? 'a destra' : ''].filter(Boolean).join(' ') || 'al centro';
}

/** Una tela grande quanto il suo posto nella pagina, pulita e misurata in punti di pagina. */
function pulisci(tela) {
  const l = tela.clientWidth, a = tela.clientHeight, d = densita();
  const L = Math.round(l * d), A = Math.round(a * d);
  if (tela.width !== L || tela.height !== A) [tela.width, tela.height] = [L, A];
  const c = tela.getContext('2d');
  c.setTransform(d, 0, 0, d, 0, 0);
  c.clearRect(0, 0, l, a);
  return { c, l, a };
}

/** Il rettangolo attorno a una sagoma [x, y, x, y...]. */
function scatola(p) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (let i = 0; i < p.length; i += 2) {
    [x0, x1] = [Math.min(x0, p[i]), Math.max(x1, p[i])];
    [y0, y1] = [Math.min(y0, p[i + 1]), Math.max(y1, p[i + 1])];
  }
  return { x0, y0, l: x1 - x0, a: y1 - y0 };
}

const MARGINE_RITRATTO = 5;

/** La sagoma del pezzo in cartone: c'è subito, la foto ci arriva sopra. `p`: contorno già girato com'è nel puzzle. */
function sagomaDi(tela, p) {
  const { c, l, a } = pulisci(tela), b = scatola(p), m = MARGINE_RITRATTO;
  c.translate(l / 2, a / 2);
  c.scale(...Array(2).fill(Math.min((l - 2 * m) / b.l, (a - 2 * m) / b.a)));
  c.translate(-b.x0 - b.l / 2, -b.y0 - b.a / 2);
  c.beginPath();
  for (let i = 0; i < p.length; i += 2) c[i ? 'lineTo' : 'moveTo'](p[i], p[i + 1]);
  c.fillStyle = '#b4c1c4';
  c.fill();
}

/** Il pezzo già girato com'è nel puzzle, grande quanto ci sta. `im`: il ritaglio, girato come sul tavolo. */
function ritrattoDi(tela, im, gradi) {
  const r = (gradi * Math.PI) / 180, w = im.naturalWidth || im.width, k = im.naturalHeight || im.height;
  const cos = Math.abs(Math.cos(r)), sen = Math.abs(Math.sin(r)), L = Math.ceil(w * cos + k * sen), A = Math.ceil(w * sen + k * cos);
  const g = (ritrattoDi.appoggio ??= h('canvas', {}).getContext('2d', { willReadFrequently: true }));
  [g.canvas.width, g.canvas.height] = [L, A];
  g.translate(L / 2, A / 2);
  g.rotate(r);
  g.drawImage(im, -w / 2, -k / 2);
  // girandolo, attorno al pezzo resta del vuoto: si cerca la parte piena
  const punti = g.getImageData(0, 0, L, A).data;
  let x0 = L, y0 = A, x1 = 0, y1 = 0;
  for (let y = 0; y < A; y++) {
    for (let x = 0; x < L; x++) {
      if (punti[4 * (y * L + x) + 3] < 110) continue;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
  }
  if (x1 <= x0) return;
  const { c, l, a } = pulisci(tela), m = MARGINE_RITRATTO, s = Math.min((l - 2 * m) / (x1 - x0 + 1), (a - 2 * m) / (y1 - y0 + 1));
  c.imageSmoothingQuality = 'high';
  c.drawImage(g.canvas, l / 2 - ((x0 + x1 + 1) / 2) * s, a / 2 - ((y0 + y1 + 1) / 2) * s, L * s, A * s);
}

/** Cerchi attorno ai pezzi da guardare, i vicini insieme: da lontano il contorno di un pezzo è una macchia, un cerchio
 *  no. `sagome`: contorni; `lato`: quanto è grande un pezzo. */
function cerchi(sagome, lato) {
  const gruppi = [];
  for (const p of sagome) {
    const b = scatola(p), qui_ = [b.x0, b.y0, b.x0 + b.l, b.y0 + b.a];
    const vicini = gruppi.filter((g) => g[0] - lato < qui_[2] && qui_[0] < g[2] + lato && g[1] - lato < qui_[3] && qui_[1] < g[3] + lato);
    for (const g of vicini) {
      gruppi.splice(gruppi.indexOf(g), 1);
      for (const k of [0, 1]) [qui_[k], qui_[k + 2]] = [Math.min(qui_[k], g[k]), Math.max(qui_[k + 2], g[k + 2])];
    }
    gruppi.push(qui_);
  }
  return gruppi.map(([x0, y0, x1, y1], i) => {
    const x = (x0 + x1) / 2, y = (y0 + y1) / 2, rx = (x1 - x0) / 1.5 + 0.5 * lato, ry = (y1 - y0) / 1.5 + 0.5 * lato;
    return { id: `cerchio${i}`, c: [x, y], testo: '', cerchio: true, p: Array.from({ length: 80 }, (_, k) => {
      const a = (Math.PI * (k - (k % 2))) / 40;
      return k % 2 ? y + ry * Math.sin(a) : x + rx * Math.cos(a);
    }) };
  });
}

/** Il segno giallo di una figurina: dove guardare adesso. Resta intero anche per un pezzo d'angolo. */
function segno(c, x, y, l, a, r = 5) {
  [x, y] = [Math.min(Math.max(x, r + 2), l - r - 2), Math.min(Math.max(y, r + 2), a - r - 2)];
  for (const [raggio, colore] of [[r + 2, 'rgb(20 26 30 / 0.85)'], [r, GIALLO]]) {
    c.beginPath();
    c.arc(x, y, raggio, 0, 7);
    c.fillStyle = colore;
    c.fill();
  }
}

/** Una pagina con una cosa sola da dire. */
function muro({ nome, titolo, testo, azione }) {
  qui?.smonta?.();
  qui = null;
  schermo.className = 't-schermo';
  cambia(schermo, h('main', { class: 't-vuoto' }, icona(nome), h('h1', {}, titolo), h('p', {}, testo), azione));
}

function scaduto() {
  chiudiEventi();
  muro({ nome: 'qr', titolo: 'Inquadra di nuovo il codice', testo: 'Questo collegamento non vale più. Sul computer apri Incastro, premi «Telefono» e inquadra il codice con la fotocamera.' });
}

function sparito() {
  avviso('Questo puzzle non c’è più: è stato eliminato dal computer.', { male: true });
  vai('#/');
}

// --- schermata: tutti i puzzle ---------------------------------------------------------------------

const FASI = { figura: 'Manca la foto della scatola', foto: 'Da fotografare', soluzione: 'Da risolvere', finito: 'Finito' };

function elenco(radice) {
  const lista = h('div', { class: 't-schede' });
  const nuovo = bottone('Nuovo puzzle', { icona: 'piu', grande: true, su: async () => vai(`#/p/${(await api.post('/api/puzzle')).id}`) });
  metti(radice, h('header', { class: 't-testa' }, h('img', { src: '/web/icona.svg', alt: '', width: 36, height: 36 }), h('span', { class: 't-insegna' }, 'Incastro')),
    h('main', { class: 't-corpo' }, lista), h('footer', { class: 't-azioni' }, nuovo));
  return {
    aggiorna() {
      const schede = stato.puzzle;
      nuovo.classList.toggle('forte', !schede.length);
      if (!schede.length) {
        cambia(lista, h('div', { class: 't-niente' }, h('h1', {}, 'Cominciamo un puzzle'),
          h('p', {}, 'Fotografa la scatola e poi i pezzi sul tavolo. Il computer li numera e trova dove vanno.')));
        return;
      }
      cambia(lista, schede.map((s) => h('a', { class: 't-scheda', href: `#/p/${s.id}` },
        h('span', { class: 't-copertina' }, s.figura ? h('img', { src: `${base(s.id)}/anteprima.jpg?v=${s.aggiornato}`, alt: '', loading: 'lazy' }) : icona('pezzo')),
        h('span', { class: 't-dati' }, h('b', {}, s.nome || 'Puzzle senza nome'),
          h('span', { class: 'cifre' }, FASI[s.fase] || `${conta(s.fatti)} di ${conta(s.totale)} pezzi`),
          s.fase === 'montaggio' && avanzamento(s.totale ? s.fatti / s.totale : 0)))));
    },
    stato() { this.aggiorna(); },
  };
}

// --- schermata: fotografare ------------------------------------------------------------------------

const CONSIGLI = [
  ['A faccia in su, staccati', 'Basta un dito fra un pezzo e l’altro.'],
  ['Dritto da sopra, con buona luce', 'Ogni foto prende un po’ di quella accanto.'],
  ['Dopo le foto non spostarli', 'Il numero di un pezzo vale finché resta lì. Tavolo piccolo? Un vassoio alla volta, lasciato com’è.'],
];

/** Lo stesso angolo di tavolo tre volte: i pezzi staccati, le due foto che si accavallano, i numeri. Sui pezzi c'è
 *  la figura della scatola appena fotografata. */
async function figurine(caselle, figura) {
  const { s, taglia } = await import('./sagome.js');
  const foglio = taglia({ righe: 2, colonne: 3, passo: 19, seme: 11 });
  const posti = [[19, 21, -12], [53, 17, 24], [86, 24, -38], [30, 56, 58], [72, 58, 8]], spenti = ['#a9b9bd', '#c9b8a0', '#8ea7b3', '#b9c4b4', '#cfc6b8'];
  const foto = (x, y) => s('rect', { x, y, width: 57, height: 62, rx: 3, fill: 'none', stroke: '#fff', 'stroke-width': 1.75 });
  caselle.forEach((casella, quale) => {
    const pezzi = posti.map(([x, y, g], i) => {
      const d = foglio.sagoma(i % 2, i % 3), id = `f${quale}${i}`;
      return s('g', { transform: `translate(${x} ${y}) rotate(${g})` }, figura
        ? [s('clipPath', { id }, s('path', { d })), s('image', { href: figura, x: -112 + 23 * i, y: -140 + 28 * ((i * 3) % 5), width: 130, height: 170, preserveAspectRatio: 'xMidYMid slice', 'clip-path': `url(#${id})` })]
        : s('path', { d, fill: spenti[i] }));
    });
    const sopra = quale === 1 ? [s('path', { d: 'M42 11h20v56H42z', fill: GIALLO, opacity: 0.45 }), foto(5, 5), foto(42, 11)]
      : quale === 2 ? posti.map(([x, y], i) => s('g', { transform: `translate(${x} ${y})` }, s('rect', { x: -8, y: -9, width: 16, height: 18, rx: 4, fill: '#f5f7f6' }),
        s('text', { y: 5, 'text-anchor': 'middle', 'font-size': 14, 'font-weight': 700, fill: '#2342c9' }, String(i + 1)))) : [];
    cambia(casella, s('svg', { viewBox: '0 0 104 80', 'aria-hidden': 'true' }, pezzi, sopra));
  });
}

/** Un puzzle intero in cartone fra i quattro segni gialli del mirino: come va inquadrata la scatola. */
async function mirino(posto_) {
  const { caso, s, taglia } = await import('./sagome.js');
  const righe = 7, colonne = 5, passo = 40, r = caso(5), f = taglia({ righe, colonne, passo, seme: 21, dritti: ['su', 'giu', 'sinistra', 'destra'] });
  const L = colonne * passo, A = righe * passo, b = 26, tinte = ['#c5cfd1', '#cbd4d6', '#bfcacc', '#d1d9da'], pezzi = [];
  for (let i = 0; i < righe; i++) {
    for (let j = 0; j < colonne; j++) {
      const [x, y] = f.centro(i, j);
      pezzi.push(s('path', { d: f.sagoma(i, j), transform: `translate(${x} ${y})`, fill: tinte[Math.floor(r() * 4)], stroke: '#8b9a9f', 'stroke-width': 0.9 }));
    }
  }
  const m = `M${-b} 14V${-b}H14M${L - 14} ${-b}H${L + b}V14M${L + b} ${A - 14}V${A + b}H${L - 14}M14 ${A + b}H${-b}V${A - 14}`;
  cambia(posto_, s('svg', { viewBox: `${-b - 3} ${-b - 3} ${L + 2 * b + 6} ${A + 2 * b + 6}`, 'aria-hidden': 'true' }, pezzi,
    s('path', { d: m, fill: 'none', stroke: GIALLO, 'stroke-width': 4, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })));
}

function scatta(radice) {
  let scelta = null;            // quello che si guarda: 'tavolo', l'id di una foto o la chiave di una in partenza
  let segui = true;             // finché non se ne tocca una, si guarda sempre l'ultima
  let daRifare = null, senzaScatola = false, bastano = false, modo = '', mappa = null, aperta = null, chiusa = false;
  const tenute = new Set(ricordo.leggi('tenute') || []);

  const capo = testa(), titolo = h('h1', {}), sotto = h('p', { role: 'status' }), barra = avanzamento();
  const quadro = h('div', { class: 't-mappa' }), responso = h('div', { class: 't-responso', role: 'status' }), pellicola = h('div', { class: 't-pellicola' });
  const togli = h('div', { class: 't-angolo scuro' }, bottone('Togli questa foto', { icona: 'cestino', solo: true, su: () => butta(scelta) }));
  const buio = h('section', { class: 't-scena scuro' }, quadro, togli, h('div', { class: 't-basso' }, responso, pellicola));
  const consigli = h('ol', { class: 't-consigli' }, CONSIGLI.map(([breve, lungo]) => h('li', {}, h('span', { class: 't-figurina' }), h('div', {}, h('b', {}, breve), h('p', {}, lungo)))));
  const inquadra = h('div', { class: 't-scena scuro t-mirino' });
  const azioni = h('footer', { class: 't-azioni' });

  const arrivano = (scatto) => (file) => {
    aggiungi(file, { scatto, alposto: daRifare });
    daRifare = null;
    segui = true;
    foto();
  };
  const mandaFigura = async ([file]) => {
    titolo.textContent = 'Mando la scatola';
    try {
      prendi(await api.carica(`${base()}/figura`, file, { avanza: (q) => { barra.hidden = false; barra.quota(q); } }));
    } catch (e) {
      guaio(e);
    }
    disegna();
  };
  const camera = ingresso({ capture: 'environment' }, arrivano(true)), galleria = ingresso({ multiple: true, ...DELLA_GALLERIA }, arrivano(false));
  const cameraScatola = ingresso({ capture: 'environment' }, mandaFigura), galleriaScatola = ingresso({ ...DELLA_GALLERIA }, mandaFigura);
  metti(radice, capo, h('section', { class: 't-conto' }, titolo, sotto, barra), buio, consigli, inquadra, azioni,
    camera, galleria, cameraScatola, galleriaScatola);

  // --- che cosa c'è
  const mie = () => partenze.filter((c) => c.puzzle === puzzle.id);
  const lavora = () => mie().some((c) => c.stato !== 'no') || puzzle.foto.some((f) => f.stato === 'attesa' || f.stato === 'analisi')
    || (puzzle.lavoro && puzzle.lavoro.tipo !== 'soluzione') || puzzle.raccolta?.stato === 'in corso';
  const pronto = () => puzzle.raccolta?.stato === 'pronta' && !lavora();
  const mancano = () => {
    const d = puzzle.figura?.dichiarati, n = puzzle.raccolta?.pezzi || 0;
    return d && n < 0.95 * d ? d - n : 0;
  };
  /** Quello da guardare se nessuno ha scelto: l'ultima foto, e alla fine tutto il tavolo. */
  function ultima() {
    const c = mie().at(-1);
    if (c) return c.chiave;
    const f = puzzle.foto.at(-1);
    if (f && f.avviso && !tenute.has(f.id)) return f.id;
    return puzzle.raccolta?.versione && !lavora() ? 'tavolo' : f?.id ?? null;
  }

  async function butta(id) {
    const c = partenze.find((x) => x.chiave === id);
    if (c) {
      lascia(c);
      segui = true;
      foto();
      return;
    }
    if (!await conferma({ titolo: 'Togliere questa foto?', si: 'Togli', pericolo: true, testo: daCapo() || 'I pezzi che si vedono solo qui non si contano più.' })) return;
    segui = true;
    prendi(await api.del(`${base()}/foto/${id}?conferma=1`));
  }

  /** Vero finché la soluzione vale: cambiata una foto se ne va appena finito di ricontare. */
  const risolto = () => puzzle.soluzione?.stato === 'pronta' && !lavora();
  /** Che cosa si perde a cambiare le foto adesso; '' se niente. */
  function daCapo() {
    const n = puzzle.montaggio.messi.length;
    if (!risolto()) return '';
    return `I pezzi prendono numeri nuovi e il puzzle si risolve da capo.${n ? ` Hai già messo ${plurale(n, 'pezzo', 'pezzi')}: si riparte da zero.` : ''}`;
  }

  /** Apre la fotocamera o la galleria; chi ha già risolto prima sa che cosa succede. */
  async function apri(quale) {
    const testo = daCapo();
    if (testo && !await conferma({ titolo: 'Aggiungere foto?', si: 'Aggiungi', testo: `${testo} Se ne hai solo spostato qualcuno, nel montaggio c’è «Che pezzo è?».` })) return;
    quale.click();
  }
  const rifai = (f) => {
    daRifare = f.id;
    apri(camera);
  };
  const scattaOra = () => {
    daRifare = null;
    apri(camera);
  };

  // --- disegno
  function racconta() {
    const p = puzzle, r = p.raccolta, l = p.lavoro, inPartenza = mie().filter((c) => c.stato !== 'no'), n = p.foto.length + inPartenza.length;
    const fermo = inPartenza.length && inPartenza.every((c) => c.stato === 'attesa' && c.prove);
    const lavoro = l && l.tipo !== 'soluzione' ? l : null;
    if (!p.figura && !senzaScatola && !n) {
      scrivi(titolo, 'Prima la scatola');
      scrivi(sotto, 'Fotografa la figura del puzzle finito: dritta, tutta intera e senza riflessi.');
      barra.hidden = true;
      return;
    }
    scrivi(titolo, r?.pezzi ? plurale(r.pezzi, 'pezzo', 'pezzi') : n ? `${n} foto` : 'Fotografa i pezzi');
    let frase = '';
    if (fermo) frase = `${inPartenza.length === 1 ? 'Una foto aspetta' : `${inPartenza.length} foto aspettano`} il Wi-Fi. ${inPartenza.length === 1 ? 'Riparte' : 'Ripartono'} da sole.`.replace('Riparte da sole', 'Riparte da sola');
    else if (inPartenza.length) frase = `Mando ${inPartenza.length === 1 ? 'una foto' : `${inPartenza.length} foto`} al computer.${navigator.wakeLock ? '' : ' Tieni acceso lo schermo.'}`;
    else if (lavoro) frase = lavoro.testo;
    else if (r?.stato === 'errore') frase = r.errore;
    else if (p.soluzione?.stato === 'errore') frase = p.soluzione.errore;
    else if (!n) frase = p.figura ? 'La scatola è arrivata. Adesso il tavolo, una zona per foto.' : 'Una zona del tavolo per foto.';
    else if (pronto()) frase = `In ${n} foto. ${!p.figura?.dichiarati ? 'Ci sono tutti?' : mancano() ? `Ne mancano circa ${conta(mancano())}.` : 'Ci sono tutti.'}`;
    else frase = r?.pezzi ? `In ${n} foto.` : `${n === 1 ? 'La' : 'Le'} guardo e conto i pezzi.`;
    scrivi(sotto, frase);
    sotto.classList.toggle('male', !lavora() && (r?.stato === 'errore' || p.soluzione?.stato === 'errore'));
    barra.hidden = !(lavoro || inPartenza.length) || !!fermo;
    barra.quota(inPartenza.length ? inPartenza.reduce((s, c) => s + c.quota, 0) / inPartenza.length : lavoro?.quota);
  }

  function disegnaTasti() {
    const n = puzzle.foto.length + mie().length;
    const ora = !puzzle.figura && !senzaScatola && !n ? 'scatola' : risolto() ? 'risolto'
      : pronto() && puzzle.figura && (!mancano() || bastano) ? 'risolvi' : pronto() && !puzzle.figura ? 'manca' : 'scatta';
    if (ora === modo) return;
    modo = ora;
    const due = (forte, camera_, galleria_) => {
      const primo = bottone(forte, { icona: 'fotocamera', forte: true, su: camera_ });
      primo.classList.toggle('lungo', forte.length > 10);
      return h('div', { class: 't-incastro' }, primo, bottone('Dalla galleria', { icona: 'immagini', su: galleria_ }));
    };
    const piccoli = () => h('div', { class: 'fila' }, bottone(ora === 'risolto' ? 'Aggiungi foto' : 'Scatta ancora', { icona: 'fotocamera', su: scattaOra }),
      bottone('Galleria', { icona: 'immagini', su: () => apri(galleria) }));
    cambia(azioni, {
      scatola: () => [bottone('La figura la metto dal computer', { quieto: true, su: () => { senzaScatola = true; disegna(); } }),
        due('Fotografa la scatola', () => cameraScatola.click(), () => galleriaScatola.click())],
      scatta: () => due('Scatta', scattaOra, () => apri(galleria)),
      manca: () => [piccoli(), bottone('Fotografa la scatola', { icona: 'fotocamera', forte: true, grande: true, su: () => cameraScatola.click() })],
      risolvi: () => [piccoli(), bottone('Risolvi il puzzle', { icona: 'pezzo', forte: true, grande: true, su: async () => prendi(await api.post(`${base()}/risolvi`)) })],
      risolto: () => [piccoli(), bottone('Torna al montaggio', { icona: 'pezzo', forte: true, grande: true, su: () => vai(`#/p/${puzzle.id}`) })],
    }[ora]());
  }

  /** La pellicola: il tavolo intero, le foto in partenza, quelle arrivate; le ultime per prime. */
  const provini = new Map();
  function disegnaPellicola() {
    const voci = [
      puzzle.raccolta?.versione && { chiave: 'tavolo', src: tessera('tavolo')(livelliTavolo(), 0, 0), testo: 'Tavolo' },
      ...mie().reverse().map((c) => ({ chiave: c.chiave, src: c.copia?.url, quota: c.stato === 'no' ? null : c.quota, male: c.stato === 'no' })),
      ...[...puzzle.foto].reverse().map((f) => ({ chiave: f.id, src: copie.get(f.id)?.url || f.mini, cerca: f.stato === 'attesa' || f.stato === 'analisi',
        testo: f.stato === 'pronta' ? conta(f.pezzi) : '', male: f.stato === 'errore', forse: f.avviso && !tenute.has(f.id) })),
    ].filter(Boolean);
    const vive = new Set(voci.map((v) => v.chiave));
    for (const [k, e] of provini) {
      if (vive.has(k)) continue;
      e.remove();
      provini.delete(k);
    }
    voci.forEach((v, i) => {
      let e = provini.get(v.chiave);
      if (!e) {
        const im = h('img', { alt: '', draggable: 'false' }), testo = h('span', { class: 'cifre' }), quota = avanzamento();
        e = h('button', { type: 'button', onclick: () => { segui = false; scelta = v.chiave; foto(); } }, im, testo, quota);
        Object.assign(e, { im, testo, quota });
        provini.set(v.chiave, e);
      }
      if (v.src && e.im.getAttribute('src') !== v.src) e.im.src = v.src;
      e.im.hidden = !v.src;
      e.className = ['t-provino', v.cerca && 'cerca', v.male && 'male', v.forse && 'forse'].filter(Boolean).join(' ');
      cambia(e.testo, v.male || v.forse ? icona('attenzione') : null, v.testo || '');
      e.quota.hidden = v.quota == null;
      e.quota.quota(v.quota);
      e.setAttribute('aria-pressed', String(v.chiave === scelta));
      e.setAttribute('aria-label', v.chiave === 'tavolo' ? 'Tutto il tavolo' : `Foto${v.testo ? `, ${v.testo} pezzi` : ''}`);
      if (pellicola.children[i] !== e) pellicola.insertBefore(e, pellicola.children[i] || null);
    });
  }
  const livelliTavolo = () => {
    const r = puzzle.raccolta;
    return Math.max(0, Math.ceil(Math.log2(Math.max(r.larghezza, r.altezza) / 512)));
  };

  /** Che cosa è venuto fuori dalla foto che si guarda, e che cosa farci. */
  function disegnaResponso() {
    const c = partenze.find((x) => x.chiave === scelta), f = puzzle.foto.find((x) => x.id === scelta), r = puzzle.raccolta;
    let tono = '', testo = null, tasti = [];
    if (c) testo = c.stato === 'no' ? c.errore : c.stato === 'invio' ? (c.quota >= 1 ? 'Arrivata, la apro' : `Parte: ${Math.round(100 * c.quota)}%`) : c.prove ? 'Aspetta il Wi-Fi' : 'In fila';
    if (c?.stato === 'no') {
      tono = 'male';
      tasti = [bottone('Togli', { su: () => butta(c.chiave) })];
    } else if (f?.stato === 'errore') {
      [tono, testo] = ['male', f.avviso];
      tasti = [bottone('Rifai la foto', { icona: 'fotocamera', forte: true, su: () => rifai(f) }), bottone('Togli', { su: () => butta(f.id) })];
    } else if (f?.stato === 'pronta') {
      testo = h('b', {}, plurale(f.pezzi, 'pezzo', 'pezzi'));
      if (f.avviso && !tenute.has(f.id)) {
        tono = 'forse';
        testo = f.avviso;
        tasti = [bottone('Rifai la foto', { icona: 'fotocamera', forte: true, su: () => rifai(f) }), bottone('Va bene così', { su: () => {
          tenute.add(f.id);
          ricordo.scrivi('tenute', [...tenute].slice(-200));
          foto();
        } })];
      }
    } else if (f) testo = 'Cerco i pezzi';
    else if (scelta === 'tavolo' && r) {
      const tagliati = r.avvisi?.tagliato || 0;
      if (mancano() && !bastano && !puzzle.soluzione) {
        tono = 'forse';
        testo = `Ne vedo ${conta(r.pezzi)}, la scatola ne dichiara ${conta(puzzle.figura.dichiarati)}. Fotografa anche gli altri.`;
        tasti = puzzle.figura && !lavora() ? [bottone('Risolvi con questi', { su: () => { bastano = true; disegna(); } })] : [];
      } else if (tagliati && !puzzle.soluzione) testo = `${plurale(tagliati, 'pezzo è tagliato', 'pezzi sono tagliati')} dal bordo delle foto. Se puoi, scattane una dove è cerchiato.`;
      else testo = 'Tutto il tavolo, in una foto sola';
    }
    responso.className = `t-responso ${tono}`;
    responso.hidden = !testo;
    cambia(responso, h('p', {}, testo), tasti.length ? h('div', { class: 'fila' }, tasti) : null);
    responso.classList.toggle('breve', !tasti.length && !tono);
    togli.hidden = !f && !c;
  }

  /** Mette nel riquadro la foto scelta, con le sagome trovate. */
  async function guarda() {
    const c = partenze.find((x) => x.chiave === scelta), f = puzzle.foto.find((x) => x.id === scelta || (c?.foto && x.id === c.foto));
    const copia = c?.copia || copie.get(f?.id);
    const src = scelta === 'tavolo' ? `tavolo${versione('tavolo')}` : copia?.url || f?.mini;
    quadro.classList.toggle('via', !src);
    if (!src) return;
    if (aperta?.src !== src) {
      const questa = aperta = { src, scelta, sagome: false };
      try {
        const s = scelta === 'tavolo' ? await scena('tavolo') : null;
        const larghezza = s?.larghezza || f?.larghezza || copia.larghezza, altezza = s?.altezza || f?.altezza || copia.altezza;
        if (chiusa || aperta !== questa) return;
        const strati = [s ? strato('tavolo', s) : { id: 'foto', url: () => src, livelli: 1, tessera: Math.max(larghezza, altezza) }];
        const nuova = await nuovaMappa(quadro, { larghezza, altezza, strati, etichetta: 'La foto dei pezzi' });
        if (chiusa || aperta !== questa) {
          nuova.distruggi();
          return;
        }
        mappa?.distruggi();
        mappa = nuova;
        Object.assign(questa, { larghezza, altezza });
        bordi();
      } catch {
        if (aperta === questa) aperta = null;   // il Wi-Fi: si riprova al prossimo giro
        return;
      }
    }
    vesti(f);
  }

  async function vesti(f) {
    const questa = aperta;
    if (!questa || questa.sagome || (scelta !== 'tavolo' && f?.stato !== 'pronta')) return;
    questa.sagome = true;
    try {
      const s = scelta === 'tavolo' ? await scena('tavolo') : await api.get(`${base()}/foto/${f.id}.json`);
      if (chiusa || aperta !== questa || !mappa) return;
      const k = scelta === 'tavolo' ? 1 : questa.larghezza / s.larghezza;
      const dove_ = (p) => (k === 1 ? p : p.map((v) => v * k));
      const forme = s.pezzi.map((q, i) => ({ id: q.n ?? `f${i}`, p: dove_(q.p), testo: q.n ? String(q.n) : '', fuori: q.tagliato }));
      const guai = forme.filter((_, i) => s.pezzi[i].avviso?.tipo === 'tagliato' || (f?.avviso && s.pezzi[i].attaccato));
      mappa.forme([...forme, ...cerchi(guai.map((q) => q.p), s.casella || (f.lato || 140) * k)]);
      const numeri = () => (s.casella || 0) * mappa.vista.scala > 47;
      let grandi = false;
      mappa.aspetto((q) => (q.cerchio ? { bordo: GIALLO, spessore: 2.5, sopra: true, testo: false }
        : { bordo: q.fuori ? 'rgb(255 255 255 / 0.3)' : 'rgb(255 255 255 / 0.85)', spessore: scelta === 'tavolo' ? 1 : 1.5, testo: grandi && q.testo }));
      mappa.su('vista', () => {
        if (grandi !== numeri()) {
          grandi = !grandi;
          mappa.ridisegna();
        }
        // ingrandendo serve la foto vera: si scarica solo allora
        if (f && !questa.piena && mappa.vista.scala > 2.2 * Math.min(mappa.vista.larghezza / questa.larghezza, mappa.vista.altezza / questa.altezza)) {
          questa.piena = true;
          mappa.aggiorna?.({ id: 'foto', url: () => f.url });
        }
      });
    } catch {
      questa.sagome = false;
    }
  }

  const bordi = () => mappa?.bordi?.({ sotto: buio.querySelector('.t-basso').offsetHeight + 4, sopra: 8 });

  function foto() {
    if (segui || !(scelta === 'tavolo' ? puzzle.raccolta?.versione : puzzle.foto.some((f) => f.id === scelta) || partenze.some((c) => c.chiave === scelta))) {
      segui = true;
      scelta = ultima();
    }
    const vuoto = !puzzle.foto.length && !mie().length;
    const scatola = vuoto && !puzzle.figura && !senzaScatola;
    buio.hidden = vuoto;
    consigli.hidden = !vuoto || scatola;
    inquadra.hidden = !scatola;
    if (scatola && !inquadra.childElementCount) mirino(inquadra).catch(() => {});
    if (!consigli.hidden && consigli.dataset.figura !== (puzzle.figura?.url || '')) {
      consigli.dataset.figura = puzzle.figura?.url || '';
      figurine([...consigli.querySelectorAll('.t-figurina')], puzzle.figura && `${base()}/anteprima.jpg?v=${encodeURIComponent(puzzle.figura.url)}`).catch(() => {});
    }
    radice.classList.toggle('vuota', vuoto);
    racconta();
    disegnaTasti();
    if (vuoto) return;
    disegnaPellicola();
    disegnaResponso();
    bordi();
    guarda();
  }
  function disegna() {
    capo.scrivi('Foto dei pezzi');
    foto();
  }

  return {
    aggiorna: disegna,
    foto,
    lavoro: () => foto(),
    smonta() {
      chiusa = true;
      mappa?.distruggi();
    },
  };
}

// --- schermata: risolvere --------------------------------------------------------------------------

/** Mentre il computer pensa la figura si riempie, pezzo dopo pezzo, quanto è avanti davvero. */
function risolvo(radice) {
  const capo = testa(), fase = h('p', { role: 'status' }), barra = avanzamento(), tela = h('canvas', { class: 't-mosaico' });
  metti(radice, capo, h('section', { class: 't-conto' }, h('h1', {}, 'Risolvo il puzzle'), fase, barra),
    h('section', { class: 't-scena scuro' }, tela),
    h('footer', { class: 't-azioni' }, h('p', { class: 'piano' }, 'Puoi posare il telefono: il computer va avanti da solo.'),
      bottone('Ferma', { icona: 'ferma', su: async () => prendi(await api.post(`${base()}/ferma`)) })));

  let c = null, pezzi = [], messi = 0, meta = 0, passo = 0;
  async function prepara() {
    const [im, { caso, taglia }] = await Promise.all([immagine(`${base()}/anteprima.jpg?v=${encodeURIComponent(puzzle.figura?.url || '')}`), import('./sagome.js')]);
    if (!tela.isConnected) return;
    const p = pulisci(tela), k = Math.min((p.l - 32) / im.naturalWidth, (p.a - 32) / im.naturalHeight);
    const L = im.naturalWidth * k, A = im.naturalHeight * k, x0 = (p.l - L) / 2, y0 = (p.a - A) / 2, lato = Math.max(18, Math.sqrt((L * A) / 280));
    const colonne = Math.round(L / lato), righe = Math.round(A / lato), sx = L / colonne / 100, sy = A / righe / 100;
    const foglio = taglia({ righe, colonne, passo: 100, seme: 4, dritti: ['su', 'giu', 'sinistra', 'destra'] });
    pezzi = Array.from({ length: righe * colonne }, (_, i) => {
      const [r, q] = [Math.floor(i / colonne), i % colonne], [x, y] = foglio.centro(r, q), sagoma = new Path2D();
      sagoma.addPath(new Path2D(foglio.sagoma(r, q)), new DOMMatrix([sx, 0, 0, sy, x0 + x * sx, y0 + y * sy]));
      return sagoma;
    });
    c = p.c;
    c.globalAlpha = 0.16;
    c.drawImage(im, x0, y0, L, A);
    c.globalAlpha = 1;
    c.lineWidth = 0.75;
    c.strokeStyle = 'rgb(255 255 255 / 0.1)';
    for (const sagoma of pezzi) c.stroke(sagoma);
    c.strokeStyle = 'rgb(28 36 41 / 0.6)';
    c.fillStyle = c.createPattern(im, 'no-repeat');
    c.fillStyle.setTransform(new DOMMatrix([k, 0, 0, k, x0, y0]));
    // un ordine a caso ma sempre lo stesso: chi rientra ritrova la figura com'era
    const r = caso(7);
    for (let i = pezzi.length - 1; i; i--) {
      const j = Math.floor(r() * (i + 1));
      [pezzi[i], pezzi[j]] = [pezzi[j], pezzi[i]];
    }
    messi = 0;
    accendi();
  }
  function accendi() {
    cancelAnimationFrame(passo);
    if (!c || !tela.isConnected) return;
    const fino = Math.min(pezzi.length, Math.ceil(meta * pezzi.length));
    for (let n = senzaMoto() ? pezzi.length : Math.max(1, Math.ceil((fino - messi) / 14)); n && messi < fino; n--) {
      const sagoma = pezzi[messi++];
      c.fill(sagoma);
      c.stroke(sagoma);
    }
    if (messi < fino) passo = requestAnimationFrame(accendi);
  }
  function lavoro(l) {
    if (!l) return;
    scrivi(fase, l.testo);
    barra.quota(l.quota);
    meta = Math.max(meta, l.quota);
    accendi();
  }
  const mosaico = () => prepara().catch(() => {});       // senza figura restano il testo e la barra
  mosaico();
  const gira = conCalma(mosaico, 200);
  addEventListener('resize', gira);
  tieniAcceso(true);
  return {
    aggiorna() {
      capo.scrivi('');
      if (puzzle.lavoro) lavoro(puzzle.lavoro);
      else if (!fase.textContent) scrivi(fase, 'Un momento');
    },
    lavoro,
    smonta() {
      removeEventListener('resize', gira);
      cancelAnimationFrame(passo);
      tieniAcceso(partenze.some((c) => c.stato !== 'no'));
    },
  };
}

// --- schermata: montare ----------------------------------------------------------------------------

function monta(radice) {
  let tavolo = null, montato = null, versioneMontato = 0, casellaDi = new Map();
  let vista = 'tavolo';         // quello che si guarda in grande: 'tavolo' (o la foto appena scattata) o 'puzzle'
  let scelta = null;            // null: il prossimo; altrimenti { casella }, { n } senza posto, { foto: indice }
  let scatto = null;            // la foto di «Che pezzo è?»: { url, larghezza, altezza, pezzi, stato }
  let pensa = null;             // mentre si rifanno i conti dopo un «Non entra»: { n }
  let detto = null;             // una frase da leggere sopra la foto: { testo, tono }
  let indico = false;           // si sta cercando col dito, sul tavolo, il pezzo che si ha in mano
  let ultimo = '', ultimaVista = '', toccato = 0, chiusa = false, disegno = 0, leggibile = false;
  let visto = !!ricordo.leggi('visto');
  let vivo = { messi: new Set(), nMessi: new Set(), n: null, casella: null };
  const fatte = [], mappe = {}, aprendo = {};

  const capo = testa({ cerca: () => { cerca(); } });
  const numero = h('div', { class: 't-numero' }), verso = h('p', { class: 't-verso' }), ritratto = h('canvas', { class: 't-ritratto', 'aria-hidden': 'true' });
  const cartello = h('section', { class: 't-pezzo', 'aria-live': 'polite' }, h('div', {}, numero, verso), ritratto);
  const quadri = { tavolo: h('div', { class: 't-mappa' }), scatto: h('div', { class: 't-mappa' }), puzzle: h('div', { class: 't-mappa' }) };
  const cartellini = h('div', { class: 't-cartellini', 'aria-hidden': 'true' });
  const nota = h('div', { class: 't-detto', role: 'status', hidden: true });
  const penso = h('div', { class: 't-penso', role: 'status', hidden: true });
  const vista_ = (quale) => {
    const tela = h('canvas', { 'aria-hidden': 'true' }), nome = h('b', {}), dov = h('span', { class: 'cifre' });
    return Object.assign(h('button', { type: 'button', onclick: () => guarda(quale) }, tela, h('span', {}, nome, dov)), { tela, nome, dov });
  };
  const verTavolo = vista_('tavolo'), verPuzzle = vista_('puzzle');
  const viste = h('div', { class: 't-viste', role: 'group', 'aria-label': 'Che cosa guardare' }, verTavolo, verPuzzle);
  const buio = h('section', { class: 't-scena scuro' }, Object.values(quadri), cartellini, nota, viste, penso);

  const camera = ingresso({ capture: 'environment' }, (file) => riconosci(file[0]));
  const tAnnulla = bottone('Annulla l’ultimo', { icona: 'torna', solo: true, su: () => annulla() });
  const tSalta = bottone('Non lo trovo', { su: () => salta() });
  const tNonEntra = bottone('Non entra', { su: () => nonEntra() });
  const tChe = bottone('Che pezzo è?', { icona: 'fotocamera', su: () => camera.click() });
  const tMesso = bottone('Messo', { icona: 'fatto', forte: true, su: () => messo() });
  const tTutti = bottone('Tutti i puzzle', { icona: 'elenco', su: () => vai('#/') });
  tTutti.hidden = true;
  tAnnulla.classList.add('t-annulla');
  tChe.classList.add('t-che');
  tMesso.classList.add('t-messo');
  const azioni = h('footer', { class: 't-azioni' }, h('div', { class: 'fila' }, tAnnulla, tSalta, tNonEntra, tTutti), h('div', { class: 'fila' }, tChe, tMesso));
  metti(radice, capo, cartello, buio, azioni, camera);

  // --- a che punto siamo, contando anche quello che il computer non sa ancora
  function punto() {
    const m = puzzle.montaggio, messi = new Set(m.messi), saltati = new Set(m.saltati);
    let fila = [m.prossima, ...m.seguenti].filter((c) => c != null);
    for (const { azione, casella } of coda) {
      if (azione === 'messo') {
        messi.add(casella);
        saltati.delete(casella);
      } else {
        messi.delete(casella);
        fila = fila.filter((c) => c !== casella);
        if (azione === 'salta') {
          saltati.add(casella);
          fila.push(casella);
        } else {
          saltati.delete(casella);
          fila.unshift(casella);
        }
      }
    }
    fila = fila.filter((c) => !messi.has(c));
    const prossima = fila.find((c) => !saltati.has(c)) ?? fila[0] ?? null;
    return { messi, fila, prossima, fatti: messi.size, totale: m.totale, finito: m.prossima == null && !coda.length };
  }

  /** Il pezzo di cui si parla: `gradi` com'è girato nel puzzle rispetto al tavolo, `giro` quanto girarlo adesso. */
  function attuale(p = punto()) {
    if (indico || scatto?.stato === 'guardo') return { chiave: indico ? 'indico' : 'guardo', casella: null, n: null, gradi: 0, giro: null, messo: false };
    const da = (casella) => {
      const q = montato.caselle[casella];
      return { chiave: `c${casella}n${q.n}`, casella, n: q.n ?? null, gradi: q.g ?? 0, giro: q.g ?? null, s: q.s, sagoma: q.p, messo: p.messi.has(casella) };
    };
    if (scelta?.foto != null) {
      const q = scatto.pezzi[scelta.foto];
      const b = q.casella != null ? da(q.casella) : { casella: null, gradi: 0, messo: false };
      return { ...b, chiave: `f${scelta.foto}c${q.casella}`, n: q.n ?? null, giro: q.g ?? null, forse: q.n != null && q.s < 3, foto: q };
    }
    if (scelta?.casella != null) return da(scelta.casella);
    if (scelta) return { chiave: `n${scelta.n}`, casella: null, n: scelta.n, gradi: 0, giro: null, messo: false };
    return p.prossima == null ? null : da(p.prossima);
  }

  // --- disegno
  function dipingi() {
    if (!montato || chiusa) return;
    const p = punto();
    if (scelta?.casella != null && scelta.casella === p.prossima && !coda.length) scelta = null;
    const a = attuale(p), m = puzzle.soluzione, fine = p.finito && !scelta && !scatto;
    vivo = { messi: p.messi, nMessi: new Set([...p.messi].map((c) => montato.caselle[c].n)), n: a?.n ?? null, casella: a?.casella ?? null, foto: scelta?.foto ?? null };
    capo.scrivi(`${conta(p.fatti)} di ${conta(p.totale)}`);
    radice.classList.toggle('finito', fine);
    tSalta.hidden = tNonEntra.hidden = tMesso.hidden = fine;
    tTutti.hidden = !fine;
    tChe.hidden = fine && !m.vuote;
    if (fine) {
      vista = 'puzzle';
      dipingiFine(p, m);
    } else {
      dipingiPezzo(a);
      dipingiTasti(p, a);
    }
    dipingiNota(a);
    dipingiViste(p, a);
    dipingiMappe(a, fine);
    // i prossimi si scaricano adesso, così dopo «Messo» compaiono subito
    for (const c of p.fila.slice(0, 4)) if (montato.caselle[c].n) immagine(ritaglio(montato.caselle[c].n)).catch(() => {});
  }

  function dipingiPezzo(a) {
    if (a?.chiave === ultimo) return;
    ultimo = a?.chiave;
    const cifre = String(a?.n ?? '?').length;
    numero.style.setProperty('--cifre', Math.max(3, cifre));
    cambia(numero, a?.n ? numeroPezzo(a.n) : h('span', { class: 'numero' }, a ? '?' : ''));
    const g = a?.giro;
    if (!a) cambia(verso, 'Aspetto il computer');
    else if (indico) cambia(verso, 'Quale hai in mano?');
    else if (a.chiave === 'guardo') cambia(verso, 'Guardo la foto');
    else if (a.n == null) cambia(verso, 'Questo non lo riconosco');
    else if (a.casella == null) cambia(verso, 'Non so ancora dove va');
    else cambia(verso, g != null && Math.abs(g) >= 12 && icona(g > 0 ? 'gira' : 'annulla'), g != null ? giro(g) : '');
    if (a?.sagoma) sagomaDi(ritratto, a.sagoma);
    else pulisci(ritratto);
    if (!a || (a.n == null && !a.foto)) return;
    const chi = a.chiave, da = a.n == null ? ritaglioFoto(a.foto) : immagine(ritaglio(a.n));
    Promise.resolve(da).then((im) => {
      if (ultimo !== chi || !im || chiusa) return;
      ritrattoDi(ritratto, im, a.gradi);
      if (senzaMoto() || !a.giro) return;
      // parte girato come lo si vede sul tavolo e si mette com'è nel puzzle: è il gesto da fare
      ritratto.animate([{ transform: `rotate(${-a.giro}deg) scale(0.8)`, opacity: 0 }, { opacity: 1, offset: 0.3 }, { transform: 'none' }],
        { duration: 460, easing: 'cubic-bezier(0.3, 0.8, 0.3, 1)' });
    }, () => {});
  }

  /** Il ritaglio di un pezzo dalla foto appena scattata, per quelli che non hanno un numero. */
  function ritaglioFoto(q) {
    if (!scatto?.im) return null;
    const b = scatola(q.p), k = Math.min(1, 400 / Math.max(b.l, b.a));
    const t = h('canvas', { width: Math.ceil(b.l * k), height: Math.ceil(b.a * k) }), c = t.getContext('2d');
    c.scale(k, k);
    c.translate(-b.x0, -b.y0);
    c.beginPath();
    for (let i = 0; i < q.p.length; i += 2) c[i ? 'lineTo' : 'moveTo'](q.p[i], q.p[i + 1]);
    c.clip();
    c.drawImage(scatto.im, 0, 0, scatto.larghezza, scatto.altezza);
    return t;
  }

  function dipingiTasti(p, a) {
    const fuori = scatto || indico || (scelta && scelta.casella !== p.prossima), n = p.prossima != null && montato.caselle[p.prossima].n;
    testoDi(tSalta, fuori ? (n ? `Torna al ${n}` : 'Torna indietro') : 'Non lo trovo');
    testoDi(tMesso, a?.messo ? 'Toglilo' : 'Messo');
    tMesso.classList.toggle('forte', !a?.messo);
    tMesso.disabled = !!pensa || a?.casella == null || a.n == null || indico;
    tNonEntra.disabled = !!pensa || a?.casella == null || a.n == null || a.messo || indico;
    tSalta.disabled = !!pensa || !a;
    tChe.disabled = !!pensa || scatto?.stato === 'guardo';
    tAnnulla.disabled = !!pensa || !(fatte.length || p.messi.size);
  }
  const testoDi = (b, testo) => b.lastChild.nodeType === 3 && b.lastChild.data !== testo && (b.lastChild.data = testo);

  function dipingiFine(p, s) {
    if (ultimo !== 'fine') {
      ultimo = 'fine';
      const vuote = montato.caselle.filter((q) => !q.n).length, avanzati = montato.avanzati || [];
      cambia(numero, h('h1', {}, vuote ? 'Ci siamo quasi' : 'Finito'));
      cambia(verso, vuote ? `${plurale(vuote, 'casella è vuota', 'caselle sono vuote')}: per ${vuote === 1 ? 'quella' : 'quelle'} non ho trovato il pezzo.${avanzati.length ? ' Prova con ' : ''}` : `${conta(p.fatti)} pezzi, tutti al loro posto.`,
        vuote > 0 && avanzati.slice(0, 6).map((n) => [numeroPezzo(n, () => scegliPezzo(n)), ' ']));
      pulisci(ritratto);
    }
    tAnnulla.disabled = !p.messi.size;
    tChe.disabled = false;
  }

  function dipingiNota(a) {
    let d = detto;
    if (!visto && !scelta && !scatto && vista === 'tavolo' && (!d || d.inizio)) d = { testo: `${d ? `${d.testo} ` : ''}Cerca sul tavolo il pezzo cerchiato, giralo come lo vedi in alto e mettilo.` };
    if (indico) d = { testo: leggibile ? 'Adesso tocca il pezzo.' : 'Tocca il punto del tavolo da cui lo hai preso.' };
    else if (!d && a?.foto && a.n == null) d = { testo: 'Si vede male, oppure non è fra i pezzi numerati. Rifai la foto più da vicino.', tono: 'forse' };
    else if (!d && a && a.n != null && a.casella == null) d = { testo: `Per il ${a.n} non ho ancora trovato il posto. Mettilo da parte: torna buono alla fine.`, tono: 'forse' };
    else if (!d && a?.forse) d = { testo: `Mi sembra il ${a.n}, ma non sono sicuro. Confrontalo con la figura in alto.`, tono: 'forse' };
    else if (!d && a?.messo) d = { testo: `Il ${a.n} risulta già messo.` };
    else if (!d && a?.s === 1 && !scatto) d = { testo: 'Di questo non sono sicuro: se non entra, dimmelo.', tono: 'forse' };
    const chiave = d ? `${d.tono || ''}|${d.testo}` : '';
    if (nota.dataset.chiave !== chiave) {
      nota.dataset.chiave = chiave;
      nota.className = `t-detto ${d?.tono || ''}`;
      cambia(nota, d && h('p', {}, d.testo));
    }
    penso.hidden = !pensa && scatto?.stato !== 'guardo';
    nota.hidden = !d || !penso.hidden;
    if (!penso.hidden && !penso.childElementCount) {
      penso.barra = avanzamento();
      penso.barra.classList.add('vaga');
      cambia(penso, h('h2', {}, pensa ? 'Ci ripenso' : 'Guardo che pezzo è'), h('p', {}, pensa ? `Tolgo il ${pensa.n} da lì e rifaccio i conti.` : 'Pochi secondi.'), penso.barra);
    } else if (penso.hidden) penso.replaceChildren();
  }

  /** Le due viste: in piccolo si vede sempre tutto, col segno giallo; quella accesa è anche in grande. */
  async function dipingiViste(p, a) {
    const questo = ++disegno, nellaFoto = !!scatto;
    scrivi(verTavolo.nome, nellaFoto ? 'Nella foto' : 'Sul tavolo');
    scrivi(verPuzzle.nome, 'Nel puzzle');
    const sulTavolo = nellaFoto ? a?.foto?.c : a?.n != null ? tavolo?.pezzi[a.n - 1]?.c : null;
    const misure = nellaFoto ? scatto : tavolo;
    scrivi(verTavolo.dov, sulTavolo && misure ? zona(sulTavolo, misure.larghezza, misure.altezza) : '');
    scrivi(verPuzzle.dov, a?.casella != null ? posto(a.casella, montato.colonne).replace('colonna ', 'colonna\u00a0') : a ? 'da trovare' : '');
    verTavolo.setAttribute('aria-pressed', String(vista === 'tavolo'));
    verPuzzle.setAttribute('aria-pressed', String(vista === 'puzzle'));
    const k = montato.livelli - 1, s = tessera('montato')(k, 0, 0), f = tessera('figura')(k, 0, 0);
    const prendile = [misure && (nellaFoto ? scatto.im : immagine(tessera('tavolo')(tavolo.livelli - 1, 0, 0))), immagine(s), immagine(f)];
    const [tav, pieno, stampa] = await Promise.all(prendile.map((x) => Promise.resolve(x).catch(() => null)));
    if (questo !== disegno || chiusa) return;
    if (tav && misure) {
      verTavolo.tela.style.aspectRatio = `${misure.larghezza} / ${misure.altezza}`;
      const { c, l, a: alto } = pulisci(verTavolo.tela);
      c.drawImage(tav, 0, 0, l, alto);
      c.fillStyle = 'rgb(20 26 30 / 0.35)';
      c.fillRect(0, 0, l, alto);
      if (sulTavolo) segno(c, (sulTavolo[0] / misure.larghezza) * l, (sulTavolo[1] / misure.altezza) * alto, l, alto);
    }
    if (pieno && stampa) {
      verPuzzle.tela.style.aspectRatio = `${montato.larghezza} / ${montato.altezza}`;
      const { c, l, a: alto } = pulisci(verPuzzle.tela), q = l / montato.larghezza, z = pieno.naturalWidth / montato.larghezza, L = montato.casella;
      c.fillStyle = '#1b2327';
      c.fillRect(0, 0, l, alto);
      c.globalAlpha = 0.3;
      c.drawImage(stampa, 0, 0, l, alto);
      c.globalAlpha = 1;
      for (const i of p.messi) {
        const [x, y] = montato.caselle[i].c;
        c.drawImage(pieno, (x - L / 2) * z, (y - L / 2) * z, L * z, L * z, (x - L / 2) * q, (y - L / 2) * q, L * q + 0.4, L * q + 0.4);
      }
      if (a?.casella != null) {
        const [x, y] = montato.caselle[a.casella].c;
        segno(c, x * q, y * q, l, alto);
      }
    }
  }

  const aspettoTavolo = (f) => {
    if (f.id === vivo.n) return { bordo: GIALLO, spessore: 3.5, sopra: true, testo: false };
    if (vivo.nMessi.has(f.id)) return { spessore: 0, riempi: 'rgb(24 30 34 / 0.88)', testo: false };      // sul tavolo non c'è più
    return indico && leggibile ? { bordo: 'rgb(255 255 255 / 0.85)', spessore: 1.5, testo: f.testo } : null;
  };
  const aspettoPuzzle = (f) => {
    if (f.id === vivo.casella) return { bordo: GIALLO, spessore: 3.5, sopra: true, testo: false };
    return vivo.messi.has(f.id) ? null : { bordo: 'rgb(255 255 255 / 0.2)', spessore: 1, testo: false };
  };
  const aspettoScatto = (f) => (f.id === vivo.foto ? { bordo: GIALLO, spessore: 3.5, sopra: true, testo: false }
    : { bordo: 'rgb(255 255 255 / 0.85)', spessore: 1.5, testo: false });

  /** Porta a un pezzo e lo fa grande `punti` sullo schermo, quale che sia lo spazio rimasto fra i pannelli. */
  const orli = () => ({ sopra: nota.hidden ? 0 : nota.offsetHeight + 16, sotto: viste.hidden ? 8 : viste.offsetHeight + 16 });

  function vicino(m, id, p, punti, orli_, anima) {
    const b = scatola(p), lato = Math.max(b.l, b.a), { larghezza, altezza } = m.vista;
    const margine = Math.min((larghezza * lato) / punti - b.l, ((altezza - orli_.sopra - orli_.sotto) * lato) / punti - b.a) / (2 * lato);
    m.inquadra({ ids: [id], margine: Math.max(0.15, margine), anima });
  }

  function dipingiMappe(a, fine) {
    const quale = vista === 'puzzle' ? 'puzzle' : scatto ? 'scatto' : 'tavolo';
    for (const [k, e] of Object.entries(quadri)) e.classList.toggle('via', k !== quale);
    cartellini.hidden = quale !== 'scatto';
    const chiave = `${quale}|${a?.chiave}|${indico}|${fine}|${scatto?.url}`, mossa = chiave !== ultimaVista;
    ultimaVista = chiave;
    viste.hidden = fine || indico;
    const o = orli();
    for (const m of Object.values(mappe)) m.bordi?.(o);
    if (mappe.tavolo && (indico || a?.n != null)) {
      mappe.tavolo.velo(indico ? null : new Set([a.n]), 0.52);
      mappe.tavolo.ridisegna();
      if (mossa && indico) mappe.tavolo.inquadra({ tutto: true });
      else if (mossa) vicino(mappe.tavolo, a.n, tavolo.pezzi[a.n - 1].p, 74, o, quale === 'tavolo');
    }
    if (mappe.puzzle) {
      mappe.puzzle.maschera('montato', new Set([...vivo.messi, ...(a?.casella != null ? [a.casella] : [])]));
      mappe.puzzle.ridisegna();
      if (mossa && (fine || a?.casella == null)) mappe.puzzle.inquadra({ tutto: true });
      else if (mossa) vicino(mappe.puzzle, a.casella, montato.caselle[a.casella].p, 62, o, quale === 'puzzle');
    } else if (quale === 'puzzle') apriPuzzle();
    if (mappe.scatto) {
      mappe.scatto.ridisegna();
      scatto?.tag?.forEach((e, i) => {
        const q = scatto.pezzi[i];
        e.classList.toggle('attivo', i === vivo.foto);
        e.classList.toggle('fatto', q.casella != null && vivo.messi.has(q.casella));
      });
      appoggia();
    }
  }

  /** I numeri sopra la foto appena scattata, ognuno sul suo pezzo. Se due si coprono resta il più utile: l'altro
   *  ricompare ingrandendo, e il suo pezzo si può toccare lo stesso. */
  function appoggia() {
    if (!scatto?.tag || !mappe.scatto) return;
    const utile = (i) => (i === vivo.foto ? 3 : scatto.tag[i].classList.contains('fatto') ? 0 : scatto.pezzi[i].n ? 2 : 1);
    const presi = [];
    for (const i of [...scatto.tag.keys()].sort((a, b) => utile(b) - utile(a))) {
      const [x, y] = mappe.scatto.schermo(...scatto.pezzi[i].c), e = scatto.tag[i], largo = 4.4 * e.textContent.length + 6;
      const libero = presi.every(([X, Y, L]) => Math.abs(X - x) >= L + largo || Math.abs(Y - y) >= 20);
      if (libero) presi.push([x, y, largo]);
      e.style.visibility = libero ? '' : 'hidden';
      e.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`;
    }
  }

  // --- mappe
  const apri = (nome, fai) => (aprendo[nome] ??= fai().catch(() => { aprendo[nome] = null; }));

  const apriTavolo = () => apri('tavolo', async () => {
    tavolo = await scena('tavolo');
    if (chiusa) return;
    dipingi();
    const m = await nuovaMappa(quadri.tavolo, { larghezza: tavolo.larghezza, altezza: tavolo.altezza, strati: [strato('tavolo', tavolo)],
      etichetta: 'I pezzi sul tavolo. Tocca un pezzo per sapere dove va.' });
    if (chiusa) {
      m.distruggi();
      return;
    }
    mappe.tavolo = m;
    m.aspetto(aspettoTavolo);
    m.forme(tavolo.pezzi.map((q) => ({ id: q.n, p: q.p, c: q.c, testo: String(q.n) })));
    m.su('tocca', ({ id, x, y }) => {
      if (indico && !leggibile) {
        // da lontano un pezzo è più piccolo di un dito: il primo tocco porta lì vicino, il secondo sceglie
        const lontano = (q) => (q.c[0] - x) ** 2 + (q.c[1] - y) ** 2;
        const q = tavolo.pezzi.reduce((a, b) => (lontano(b) < lontano(a) ? b : a));
        vicino(m, q.n, q.p, 78, orli(), true);
      } else if (id != null) scegliPezzo(id);
    });
    m.su('vista', ({ scala }) => {
      const adesso = tavolo.casella * scala > 47;       // sotto, i numeri sarebbero più piccoli di quanto si legge
      if (adesso === leggibile) return;
      leggibile = adesso;
      if (!indico) return;
      m.ridisegna();
      dipingiNota(attuale());
    });
    ultimaVista = '';
    dipingi();
  });

  const formePuzzle = () => montato.caselle.map((q, i) => ({ id: i, p: q.p, c: q.c, testo: '' }));
  const apriPuzzle = () => apri('puzzle', async () => {
    const s = montato;
    const m = await nuovaMappa(quadri.puzzle, { larghezza: s.larghezza, altezza: s.altezza, strati: [strato('figura', s, { opacita: 0.3 }), strato('montato', s)],
      etichetta: 'Il puzzle che si riempie. Tocca una casella per sapere che pezzo ci va.' });
    if (chiusa) {
      m.distruggi();
      return;
    }
    mappe.puzzle = m;
    m.aspetto(aspettoPuzzle);
    m.forme(formePuzzle());
    m.su('tocca', ({ id }) => id != null && scegliCasella(id));
    ultimaVista = '';
    dipingi();
  });

  /** Dopo un ricalcolo le caselle e le immagini del puzzle sono nuove. */
  async function leggiMontato() {
    const v = versione('montato');
    if (v === versioneMontato && montato) return;
    const s = await scena('montato');
    if (chiusa) return;
    if (v !== versione('montato')) {
      await leggiMontato();
      return;
    }
    const prima = montato;
    [montato, versioneMontato] = [s, v];
    casellaDi = new Map(s.caselle.map((q, i) => [q.n, i]));
    casellaDi.delete(undefined);
    if (scatto?.pezzi) for (const q of scatto.pezzi) rimetti(q, prima);
    if (mappe.puzzle) {
      if (prima.larghezza !== s.larghezza || prima.altezza !== s.altezza) {
        mappe.puzzle.distruggi();
        mappe.puzzle = aprendo.puzzle = null;
        delete mappe.puzzle;
      } else {
        for (const nome of ['figura', 'montato']) mappe.puzzle.aggiorna({ id: nome, url: tessera(nome) });
        mappe.puzzle.forme(formePuzzle());
      }
    }
    ultimo = '';
    dipingi();
  }

  /** Un pezzo della foto dopo un ricalcolo: se ha cambiato posto cambia anche quanto va girato. */
  function rimetti(q, prima) {
    if (q.n == null) return;
    const c = casellaDi.get(q.n);
    if (q.casella != null && q.g != null && c != null) q.g = ((((q.g - prima.caselle[q.casella].g + montato.caselle[c].g) % 360) + 540) % 360) - 180;
    q.casella = c ?? null;
  }

  // --- che cosa si può fare
  function guarda(quale) {
    vista = quale;
    ultimaVista = '';
    dipingi();
  }

  function scegliPezzo(n) {
    const c = casellaDi.get(n);
    detto = null;
    indico = false;
    chiudiScatto();
    scelta = c == null ? { n } : { casella: c };
    dipingi();
  }

  function scegliCasella(c) {
    if (scatto || !montato.caselle[c]) return;
    detto = montato.caselle[c].n ? null : { testo: 'Per questa casella non ho ancora trovato il pezzo.', tono: 'forse' };
    if (montato.caselle[c].n) scelta = { casella: c };
    dipingi();
  }

  /** Dal pezzo scelto a mano si torna alla fila. */
  function torna() {
    chiudiScatto();
    [scelta, detto, indico, vista] = [null, null, false, 'tavolo'];
    dipingi();
  }

  /** Due tocchi troppo vicini sono un dito che trema, non due pezzi. */
  function trema() {
    const ora = performance.now(), si = ora - toccato < 320;
    if (!si) toccato = ora;
    return si;
  }

  function messo() {
    const a = attuale();
    if (!a || a.casella == null || trema()) return;
    detto = null;
    if (a.messo) {
      accoda('tolto', a.casella);
      dipingi();
      return;
    }
    fatte.push(a.casella);
    navigator.vibrate?.(12);
    ricordo.scrivi('visto', visto = true);
    accoda('messo', a.casella);
    avanti();
  }

  /** Il pezzo dopo: quello seguente nella foto appena scattata, oppure quello in fila. */
  function avanti() {
    scelta = null;
    vista = 'tavolo';
    if (scatto) {
      const { messi } = punto(), i = scatto.pezzi.findIndex((q) => q.casella != null && !messi.has(q.casella));
      if (i >= 0) scelta = { foto: i };
      else {
        chiudiScatto();
        detto = { testo: 'Quelli della foto sono a posto.' };
      }
    }
    dipingi();
  }

  function salta() {
    if (scatto || scelta || indico) {
      torna();
      return;
    }
    const a = attuale();
    if (!a || trema()) return;
    fatte.push(a.casella);
    accoda('salta', a.casella);
    detto = { testo: `Il ${a.n} torna alla fine. Se lo hai spostato, fotografa i pezzi sparsi con «Che pezzo è?».` };
    vista = 'tavolo';
    dipingi();
  }

  function annulla() {
    const c = fatte.pop() ?? puzzle.montaggio.messi.at(-1);
    if (c == null) return;
    chiudiScatto();
    scelta = { casella: c };
    detto = { testo: `Il ${montato.caselle[c].n} è di nuovo da mettere.` };
    accoda('tolto', c);
    dipingi();
  }

  async function nonEntra() {
    const a = attuale(), prima = montato;
    if (!a || a.casella == null) return;
    pensa = { n: a.n };
    detto = null;
    dipingi();
    try {
      await svuotaCoda();
      if (coda.length) throw new Errore(MUTO);
      const r = await api.post(`${base()}/montaggio`, { azione: 'non_entra', casella: a.casella });
      prendi(r.puzzle);
      await leggiMontato();
      if (chiusa) return;
      const adesso = montato.caselle[a.casella].n, altre = r.cambiate.filter((c) => c !== a.casella && montato.caselle[c].n !== prima.caselle[c]?.n).length;
      const nuova = casellaDi.get(a.n), coda_ = altre ? ` ${altre === 1 ? 'È cambiato anche un altro posto.' : `Sono cambiati anche altri ${altre} posti.`}` : '';
      if (scatto) detto = { testo: nuova != null ? `Allora il ${a.n} va a ${posto(nuova, montato.colonne)}.${coda_}` : `Per il ${a.n} non trovo un altro posto. Mettilo da parte.` };
      else {
        detto = { testo: adesso && adesso !== a.n ? `Rimetti il ${a.n} dov’era. Qui adesso prova il ${adesso}.${coda_}`
          : `Rimetti il ${a.n} dov’era. Per quel posto non ho un altro pezzo: andiamo avanti.` };
        scelta = adesso && adesso !== a.n ? { casella: a.casella } : null;
      }
      vista = 'tavolo';
    } catch (e) {
      if (passera(e)) {
        avviso(`Il collegamento è caduto mentre ci pensavo. Se qui vedi ancora il ${a.n}, tocca di nuovo «Non entra».`, { male: true });
        rileggi();
      } else guaio(e);
    } finally {
      pensa = null;
      ultimaVista = '';
      dipingi();
    }
  }

  // --- «Che pezzo è?»
  function chiudiScatto() {
    if (!scatto) return;
    mappe.scatto?.distruggi();
    delete mappe.scatto;
    if (scatto.url) URL.revokeObjectURL(scatto.url);
    cartellini.replaceChildren();
    scatto = null;
    if (scelta?.foto != null) scelta = null;
  }

  async function riconosci(file) {
    chiudiScatto();
    const questo = scatto = { stato: 'guardo', pezzi: [] };
    [scelta, detto, indico, vista] = [null, null, false, 'tavolo'];
    dipingi();
    try {
      const { blob, larghezza, altezza } = await riduci(file, 3000).catch(() => { throw new Errore('Questa foto non si apre. Scattane un’altra.', 415); });
      if (scatto !== questo || chiusa) return;
      Object.assign(questo, { url: URL.createObjectURL(blob), larghezza, altezza });
      questo.im = await immagine(questo.url);
      const m = await nuovaMappa(quadri.scatto, { larghezza, altezza, strati: [{ id: 'scatto', url: () => questo.url, livelli: 1, tessera: Math.max(larghezza, altezza) }],
        etichetta: 'La foto che hai appena scattato. Tocca un pezzo per sapere dove va.' });
      if (scatto !== questo || chiusa) {
        m.distruggi();
        return;
      }
      mappe.scatto = m;
      m.su('tocca', ({ id }) => {
        if (id == null) return;
        scelta = { foto: id };
        detto = null;
        dipingi();
      });
      m.su('vista', appoggia);
      dipingi();
      const r = await entro(api.carica(`${base()}/riconosci`, blob, { nome: 'che-pezzo.jpg' }), 90000);
      if (scatto !== questo || chiusa) return;
      if (!r.pezzi.length) throw new Errore('Qui non vedo pezzi. Mettili su un fondo di un colore solo, staccati fra loro, e riprova.', 422);
      const k = larghezza / r.larghezza;
      questo.pezzi = r.pezzi.map((q) => ({ ...q, p: q.p.map((v) => v * k), c: q.c.map((v) => v * k) }));
      questo.stato = 'pronto';
      questo.tag = questo.pezzi.map((q) => (q.n ? numeroPezzo(q.n) : h('span', { class: 'numero ignoto' }, '?')));
      cambia(cartellini, questo.tag);
      m.aspetto(aspettoScatto);
      m.forme(questo.pezzi.map((q, i) => ({ id: i, p: q.p, c: q.c, testo: '' })));
      const p = punto(), cercato = questo.pezzi.findIndex((q) => q.casella != null && q.casella === p.prossima);
      const primo = questo.pezzi.findIndex((q) => q.casella != null && !p.messi.has(q.casella));
      scelta = { foto: Math.max(0, cercato >= 0 ? cercato : primo) };
      const ignoti = questo.pezzi.filter((q) => q.n == null).length;
      if (cercato >= 0 && questo.pezzi.length > 1) detto = { testo: `Eccolo: il ${questo.pezzi[cercato].n} è questo.` };
      else if (questo.pezzi.length > 1) detto = { testo: `${conta(questo.pezzi.length)} pezzi${ignoti ? `, ${ignoti} senza numero` : ''}. Tocca il tuo.` };
      ultimaVista = '';
      dipingi();
    } catch (e) {
      if (scatto !== questo) return;
      chiudiScatto();
      avviso(passera(e) ? 'La foto non è arrivata al computer. Riprova fra un momento.' : e.message, { male: true });
      dipingi();
    }
  }

  // --- «Ho un pezzo in mano»: si scrive il numero, o si tocca sulla foto
  async function cerca() {
    if (!montato) return;
    const quanti = puzzle.raccolta.pezzi;
    let scritto = '';
    const esito = await dialogo({
      titolo: 'Che numero ha?',
      azioni: [],
      corpo: (chiudi) => {
        const mostra_ = h('output', { class: 't-scritto' }), dice = h('p', { class: 't-dice', role: 'status' }), tela = h('canvas', { class: 't-ritratto', 'aria-hidden': 'true' });
        const vai_ = bottone('Vai', { forte: true, su: () => chiudi(Number(scritto)) });
        const batti = (t) => {
          scritto = t === '<' ? scritto.slice(0, -1) : (scritto + t).replace(/^0+/, '').slice(0, 4);
          const n = Number(scritto), c = casellaDi.get(n), c_e = n >= 1 && n <= quanti;
          cambia(mostra_, scritto ? numeroPezzo(scritto) : null);
          scrivi(dice, !scritto ? '' : !c_e ? `I pezzi arrivano a ${quanti}.` : c == null ? 'Non so ancora dove va.' : `Va a ${posto(c, montato.colonne)}.`);
          vai_.disabled = !c_e;
          if (!c_e) pulisci(tela);
          else immagine(ritaglio(n)).then((im) => Number(scritto) === n && tela.isConnected && ritrattoDi(tela, im, c == null ? 0 : montato.caselle[c].g ?? 0), () => {});
        };
        const tasti = [1, 2, 3, 4, 5, 6, 7, 8, 9].map((t) => bottone(String(t), { su: () => batti(String(t)) }));
        vai_.disabled = true;
        const corpo = h('div', { class: 't-cerca' }, h('div', { class: 't-foglietto' }, h('div', {}, mostra_, dice), tela),
          h('div', { class: 't-tastiera' }, tasti, bottone('Cancella', { icona: 'indietro', solo: true, su: () => batti('<') }), bottone('0', { su: () => batti('0') }), vai_),
          bottone('Non ha il numero: lo tocco sulla foto', { icona: 'indica', quieto: true, su: () => chiudi('foto') }));
        corpo.addEventListener('keydown', (e) => {
          if (/^\d$/.test(e.key)) batti(e.key);
          else if (e.key === 'Backspace') batti('<');
          else if (e.key === 'Enter' && !vai_.disabled) chiudi(Number(scritto));
          else return;
          e.preventDefault();
        });
        return corpo;
      },
    });
    if (chiusa || !esito) return;
    if (esito === 'foto') {
      chiudiScatto();
      [scelta, detto, indico, vista] = [null, null, true, 'tavolo'];
      dipingi();
      return;
    }
    scegliPezzo(esito);
    if (casellaDi.has(esito)) guarda('puzzle');
  }

  const osserva = new ResizeObserver(conCalma(() => {
    ultimo = ultimaVista = '';
    dipingi();
  }, 120));
  osserva.observe(buio);

  async function aggiorna() {
    capo.scrivi('');
    try {
      await leggiMontato();
      dipingi();
      await apriTavolo();
      if (!chiusa) setTimeout(() => !chiusa && apriPuzzle(), 400);
    } catch (e) {
      if (!passera(e)) guaio(e);
      else if (!chiusa) setTimeout(() => !chiusa && aggiorna(), 3000);
    }
  }

  return {
    aggiorna,
    lavoro(l) {
      if (!l?.quota || !pensa || !penso.barra) return;
      penso.barra.classList.remove('vaga');
      penso.barra.quota(l.quota);
    },
    attuale: () => (montato ? attuale() : null),
    mostra: (n) => montato && scegliPezzo(n),
    /** Il computer ha appena finito di risolvere: si dice com'è andata, una volta. */
    risolto() {
      const { sicuri, dubbi, probabili } = puzzle.soluzione, incerti = dubbi + probabili;
      detto = { testo: `Risolto: ${conta(sicuri)} pezzi sicuri${incerti ? `, ${conta(incerti)} da provare` : ''}.`, inizio: true };
    },
    smonta() {
      chiusa = true;
      chiudiScatto();
      osserva.disconnect();
      Object.values(mappe).forEach((m) => m.distruggi());
    },
  };
}

// --- chiedere a Claude -----------------------------------------------------------------------------

let chat = null, attivita = '';
ascolta('claude', (e) => {
  if (e.puzzle !== puzzle?.id) return;
  if (e.evento === 'azione' || e.evento === 'pensiero') attivita = e.testo || attivita;
  else if (e.evento === 'avvio' || e.evento === 'fine') attivita = '';
  chat?.dipingi();
});

/** Il testo di Claude: paragrafi, elenchi e grassetti, senza altro. */
function paragrafi(testo) {
  const vivo = (riga) => riga.split(/\*\*(.+?)\*\*/).map((t, i) => (i % 2 ? h('b', {}, t) : t));
  return testo.trim().split(/\n\s*\n/).map((b) => {
    const righe = b.split('\n');
    return righe.every((r) => /^\s*[-*•]\s/.test(r)) ? h('ul', {}, righe.map((r) => h('li', {}, vivo(r.replace(/^\s*[-*•]\s/, '')))))
      : h('p', {}, righe.flatMap((r, i) => (i ? [h('br', {}), ...vivo(r)] : vivo(r))));
  });
}

function apriChat() {
  if (chat || !puzzle) return;
  const id = puzzle.id, lista = h('div', { class: 't-messaggi', role: 'log' }), vivo = h('div', { class: 't-vivo', role: 'status' }), pronte = h('div', { class: 't-pronte' });
  const campo = h('textarea', { rows: '1', placeholder: 'Scrivi a Claude', 'aria-label': 'Domanda per Claude', enterkeyhint: 'send', autocomplete: 'off' });
  const manda_ = bottone('Manda', { icona: 'manda', solo: true, forte: true, su: () => chiedi(campo.value) });
  const d = h('dialog', { class: 't-chat', 'aria-label': 'Chiedi a Claude' },
    h('header', { class: 't-testa' }, icona('claude'), h('h2', {}, 'Chiedi a Claude'), bottone('Chiudi', { icona: 'chiudi', solo: true, quieto: true, su: () => d.close() })),
    h('div', { class: 't-corpo' }, lista, vivo), h('footer', {}, pronte, h('div', { class: 't-scrivi' }, campo, manda_)));
  let ultimi = '';

  async function chiedi(testo) {
    if (!testo.trim()) return;
    prendi(await api.post(`${base(id)}/claude`, { testo: testo.trim() }));
    campo.value = '';
    allunga();
    dipingi();
  }
  const allunga = () => {
    campo.style.height = 'auto';
    campo.style.height = `${Math.min(campo.scrollHeight + 2, 132)}px`;
    manda_.disabled = !campo.value.trim() || puzzle?.claude.stato === 'al lavoro';
  };
  campo.addEventListener('input', allunga);
  campo.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
    e.preventDefault();
    if (!manda_.disabled) manda_.click();
  });

  const apriPezzo = (n) => {
    d.close();
    if (qui?.tipo === 'monta') qui.mostra(n);
  };
  function dipingi() {
    if (puzzle?.id !== id) return;
    const { messaggi, stato: come } = puzzle.claude, c = stato?.claude, manca = c && (!c.trovato || c.accesso === false);
    const chiave = messaggi.map((m) => `${m.id}${m.testo.length}`).join();
    if (chiave !== ultimi) {
      ultimi = chiave;
      cambia(lista, messaggi.slice(-30).map((m) => h('div', { class: `t-messaggio ${m.da}` }, m.da === 'claude' && icona('claude'),
        h('div', {}, m.da === 'tu' ? h('p', {}, m.testo) : paragrafi(m.testo),
          m.pezzi?.length > 0 && puzzle.soluzione?.stato === 'pronta' && h('p', { class: 't-pezzi' }, m.pezzi.slice(0, 12).map((n) => numeroPezzo(n, apriPezzo)))))));
      requestAnimationFrame(() => lista.parentElement.scrollTo({ top: 1e6 }));
    }
    const lavora = come === 'al lavoro';
    vivo.hidden = !lavora && !manca;
    if (manca) cambia(vivo, h('p', { class: 'nota forse' }, icona('attenzione'), h('span', {}, c.errore || 'Sul computer Claude non è pronto: apri Incastro lì e segui le istruzioni.')));
    else if (lavora) {
      cambia(vivo, icona('claude'), h('span', {}, attivita || 'Ci penso'), bottone('Ferma', { quieto: true, su: async () => prendi(await api.post(`${base(id)}/claude/ferma`)) }));
      requestAnimationFrame(() => lista.parentElement.scrollTo({ top: 1e6 }));
    }
    const a = qui?.attuale?.(), idee = a?.n ? [`Il ${a.n} non entra`, `Non trovo il ${a.n}`] : ['Le foto vanno bene?', 'Che cosa manca?'];
    pronte.hidden = lavora || !!manca;
    if (!pronte.hidden) cambia(pronte, idee.map((t) => bottone(t, { su: () => chiedi(t) })));
    campo.disabled = !!manca;
    allunga();
  }

  // la tastiera copre la pagina senza rimpicciolirla: il foglio segue la parte che si vede davvero
  const vv = window.visualViewport;
  const misura = () => {
    d.style.setProperty('--alto', `${vv.height}px`);
    d.style.setProperty('--sopra', `${vv.offsetTop}px`);
  };
  vv?.addEventListener('resize', misura);
  vv?.addEventListener('scroll', misura);
  if (vv) misura();
  d.addEventListener('close', () => {
    vv?.removeEventListener('resize', misura);
    vv?.removeEventListener('scroll', misura);
    d.remove();
    chat = null;
  });
  document.body.append(d);
  chat = { dipingi, chiudi: () => d.close() };
  d.showModal();
  dipingi();
}

// --- percorsi e avvio ------------------------------------------------------------------------------

const SCHERMATE = { elenco, scatta, risolvo, monta };

/** Che cosa mostrare: di solito quello che serve adesso, a meno che non si chiedano le foto. */
function giusta() {
  const { puzzle: id, fase } = dove();
  if (!id) return 'elenco';
  const s = puzzle.soluzione?.stato;
  if (s === 'in corso') return 'risolvo';
  return s === 'pronta' && fase !== 'foto' ? 'monta' : 'scatta';
}

function mostra() {
  const tipo = giusta(), id = dove().puzzle;
  if (qui?.tipo !== tipo || qui.id !== id) {
    const prima = qui?.id === id ? qui?.tipo : '';
    qui?.smonta?.();
    schermo.className = `t-schermo t-${tipo}`;
    schermo.replaceChildren();
    qui = { tipo, id };
    Object.assign(qui, SCHERMATE[tipo](schermo));
    if (prima === 'risolvo' && tipo === 'monta') qui.risolto();
  }
  document.title = puzzle ? `${puzzle.nome || 'Puzzle'} · Incastro` : 'Incastro';
  qui.aggiorna?.();
  chat?.dipingi();
}

async function naviga() {
  const { puzzle: id } = dove();
  chat?.chiudi();
  document.querySelectorAll('dialog.dialogo').forEach((d) => d.close());
  if (!id) {
    puzzle = null;
    mostra();
    leggiStato().catch(() => {});
    return;
  }
  if (puzzle?.id !== id) {
    const p = await entro(api.get(base(id)));
    if (dove().puzzle !== id) return;
    puzzle = p;
    leggiCoda();
  }
  mostra();
}

async function parti() {
  try {
    await leggiStato();
    if (!dove().puzzle && stato.puzzle.length === 1) history.replaceState(null, '', `#/p/${stato.puzzle[0].id}`);
    apriEventi();
    await naviga();
    riprendiFoto();
  } catch (e) {
    if (e.stato === 401 || e.stato === 403) scaduto();
    else if (e.stato === 404) {
      history.replaceState(null, '', '#/');
      parti();
    } else {
      muro({ nome: 'rete', titolo: 'Non trovo il computer', testo: 'Controlla che Incastro sia aperto e che il telefono usi lo stesso Wi-Fi. Riprovo da solo.',
        azione: bottone('Riprova adesso', { icona: 'riprova', forte: true, grande: true, su: () => location.reload() }) });
      setTimeout(parti, 3000);
    }
  }
}

addEventListener('hashchange', () => naviga().catch((e) => (e.stato === 404 ? sparito() : guaio(e))));
app.replaceChildren(striscia, schermo);
muro({ nome: 'telefono', titolo: 'Un momento', testo: 'Mi collego al computer.' });
parti();

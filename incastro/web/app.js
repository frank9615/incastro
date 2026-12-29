// L'ossatura: testata, le quattro fasi, il pannello di Claude, il telefono. Ogni schermata è un modulo
// con monta(radice, ctx) -> { aggiorna(puzzle), smonta() }.

import {
  annuncia, api, apriEventi, ascolta, avanzamento, avviso, bottone, cambia, conCalma, dialogo, dove, guaio, h, icona, scrivi, vai,
} from './nucleo.js';
import * as inizio from './inizio.js';
import * as figura from './fasi/figura.js';
import * as foto from './fasi/foto.js';
import * as soluzione from './fasi/soluzione.js';
import * as montaggio from './fasi/montaggio.js';
import * as claude from './claude.js';

const FASI = [
  { id: 'figura', nome: 'Figura', modulo: figura, fatta: (p) => !!p.figura },
  { id: 'foto', nome: 'Foto', modulo: foto, fatta: (p) => p.raccolta?.stato === 'pronta' },
  { id: 'soluzione', nome: 'Soluzione', modulo: soluzione, fatta: (p) => p.soluzione?.stato === 'pronta' },
  { id: 'montaggio', nome: 'Montaggio', modulo: montaggio, fatta: (p) => p.soluzione?.stato === 'pronta' && p.montaggio.prossima == null },
];

let stato = null;       // ultima risposta di /api/stato
let puzzle = null;      // il puzzle aperto
let ctx = null;
let schermata = null;   // quello che ha restituito monta()
let aperta = '';        // 'inizio' oppure 'id/fase'
let pannello = null;    // il pannello di Claude, se aperto
const scene = new Map();

// --- testata -------------------------------------------------------------------------------------

const nome = h('input', { 'aria-label': 'Nome del puzzle', spellcheck: 'false', maxlength: '80' });
nome.addEventListener('change', async () => {
  try {
    if (nome.value.trim()) prendi(await api.patch(`/api/puzzle/${puzzle.id}`, { nome: nome.value.trim() }));
    else nome.value = puzzle.nome;
  } catch (e) {
    guaio(e);
  }
});
nome.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') nome.blur();
  if (e.key === 'Escape') {
    nome.value = puzzle.nome;
    nome.blur();
  }
});

const passi = h('ol', { class: 'passi' });
const voci = FASI.map((f, i) => {
  const a = h('a', {}, h('span', { class: 'cifre' }, String(i + 1)), h('span', {}, f.nome));
  passi.append(h('li', {}, a));
  return { ...f, a };
});
const navigazione = h('nav', { 'aria-label': 'Fasi del puzzle' }, passi);
const filo = avanzamento();
const tastoTelefono = bottone('Telefono', { icona: 'telefono', su: () => telefono() });
const tastoClaude = bottone('Claude', { icona: 'claude', 'aria-pressed': 'false', su: () => apriClaude(!pannello) });
const corpo = h('div', { class: 'schermata' });
const lato = h('div', { class: 'corpo' }, corpo);

document.getElementById('app').append(
  h('header', { class: 'testata' },
    h('div', { class: 'insegna' }, h('a', { href: '#/', title: 'Tutti i puzzle' }, h('img', { src: '/web/icona.svg', alt: '' }), 'Incastro'), nome),
    navigazione, h('div', { class: 'destra' }, tastoTelefono, tastoClaude), filo),
  lato);

function disegnaTestata() {
  nome.hidden = navigazione.hidden = tastoClaude.hidden = !puzzle;
  filo.hidden = !puzzle?.lavoro;
  document.title = puzzle ? `${puzzle.nome} · Incastro` : 'Incastro';
  if (!puzzle) return;
  if (document.activeElement !== nome) nome.value = puzzle.nome;
  filo.quota(puzzle.lavoro?.quota);
  const { fase } = dove();
  for (const v of voci) {
    v.a.href = `#/p/${puzzle.id}/${v.id}`;
    const fatta = v.fatta(puzzle);
    v.a.classList.toggle('fatto', fatta);
    if (v.id === fase) v.a.setAttribute('aria-current', 'step');
    else v.a.removeAttribute('aria-current');
    const segno = v.a.firstChild;
    if (fatta !== v.eraFatta) segno.replaceWith(fatta ? icona('fatto') : h('span', { class: 'cifre' }, String(FASI.findIndex((f) => f.id === v.id) + 1)));
    v.eraFatta = fatta;
  }
  tastoClaude.classList.toggle('al-lavoro', puzzle.claude.stato === 'al lavoro');
}

// --- puzzle aperto -------------------------------------------------------------------------------

function prendi(p) {
  if (!p?.id || p.id !== dove().puzzle) return p;
  puzzle = p;
  disegnaTestata();
  schermata?.aggiorna?.(p);
  pannello?.aggiorna?.(p);
  return p;
}

const rileggi = conCalma(async () => {
  const id = dove().puzzle;
  if (!id) return;
  try {
    prendi(await api.get(`/api/puzzle/${id}`));
  } catch (e) {
    if (e.stato === 404) vai('#/');
    else guaio(e);
  }
}, 60);

function primaFase(p) {
  if (!p.figura) return 'figura';
  if (p.soluzione?.stato === 'pronta') return p.montaggio.fatti ? 'montaggio' : 'soluzione';
  return p.soluzione ? 'soluzione' : 'foto';
}

/** Tutto quello che serve a una schermata del puzzle aperto. */
function contesto(id) {
  const base = `/api/puzzle/${id}`;
  const smetti = [];
  const versione = (nomeScena) => (nomeScena === 'tavolo' ? puzzle.raccolta : puzzle.soluzione)?.versione ?? 0;
  return {
    base,
    get puzzle() { return puzzle; },
    get stato() { return stato; },
    // chiamate relative al puzzle; se la risposta è un Puzzle la pagina si aggiorna da sola
    get: (p) => api.get(`${base}/${p}`),
    post: async (p, c) => { const r = await api.post(`${base}/${p}`, c); prendi(r?.puzzle ?? r); return r; },
    put: async (p, c) => prendi(await api.put(`${base}/${p}`, c)),
    del: async (p) => prendi(await api.del(`${base}/${p}`)),
    carica: async (p, file, opzioni) => { const r = await api.carica(`${base}/${p}`, file, opzioni); prendi(r); return r; },
    /** 'tavolo' o 'montato': la Scena, letta una volta per versione */
    scena(nomeScena) {
      const chiave = `${id}/${nomeScena}/${versione(nomeScena)}`;
      if (!scene.has(chiave)) {
        if (scene.size > 4) scene.delete(scene.keys().next().value);
        const p = api.get(`${base}/${nomeScena}.json?v=${versione(nomeScena)}`);
        p.catch(() => scene.delete(chiave));
        scene.set(chiave, p);
      }
      return scene.get(chiave);
    },
    /** uno strato per Mappa: 'tavolo', 'montato' o 'figura' */
    strato(nomeStrato, scena, altro = {}) {
      const v = versione(nomeStrato);
      return { id: nomeStrato, livelli: scena.livelli, tessera: scena.tessera, opacita: 1,
        url: (liv, x, y) => `${base}/${nomeStrato}/${liv}/${x}_${y}.jpg?v=${v}`, ...altro };
    },
    /** il ritaglio di un pezzo, girato come sul tavolo */
    pezzo: (n, px = 300) => `${base}/pezzo/${n}.png?px=${px}&v=${versione('tavolo')}`,
    vai: (fase) => vai(`#/p/${id}/${fase}`),
    /** ascolta 'lavoro', 'claude', 'evidenzia': si toglie da solo quando la schermata si smonta */
    su(tipo, fn) { const s = ascolta(tipo, (e) => (!e.puzzle || e.puzzle === id) && fn(e)); smetti.push(s); return s; },
    /** porta l'occhio su questi pezzi nella schermata aperta */
    evidenzia(numeri) {
      if (!['foto', 'soluzione', 'montaggio'].includes(dove().fase)) {
        vai(`#/p/${id}/${puzzle.soluzione?.stato === 'pronta' ? 'soluzione' : 'foto'}`);
        setTimeout(() => annuncia({ tipo: 'evidenzia', puzzle: id, pezzi: numeri }), 600);
      } else annuncia({ tipo: 'evidenzia', puzzle: id, pezzi: numeri });
    },
    /** apre il pannello di Claude e gli manda una domanda */
    async chiedi(testo) {
      apriClaude(true);
      if (testo) await this.post('claude', { testo });
    },
    telefono,
    chiudi: () => smetti.splice(0).forEach((s) => s()),
  };
}

// --- percorsi ------------------------------------------------------------------------------------

function togli() {
  schermata?.smonta?.();
  schermata = null;
  ctx?.chiudi?.();
  corpo.replaceChildren();
  corpo.scrollTop = 0;
}

async function naviga() {
  let { puzzle: id, fase } = dove();
  if (!id) {
    apriClaude(false, true);
    puzzle = null;
    if (aperta !== 'inizio') {
      togli();
      aperta = 'inizio';
      corpo.className = 'schermata s-inizio';
      disegnaTestata();
      schermata = inizio.monta(corpo, { get stato() { return stato; }, api, telefono });
      schermata?.aggiorna?.(stato);
    }
    rileggiStato();
    return;
  }
  if (puzzle?.id !== id) {
    try {
      puzzle = await api.get(`/api/puzzle/${id}`);
    } catch (e) {
      guaio(e);
      vai('#/');
      return;
    }
    if (dove().puzzle !== id) return;
  }
  if (!FASI.some((f) => f.id === fase)) {
    history.replaceState(null, '', `#/p/${id}/${primaFase(puzzle)}`);
    ({ fase } = dove());
  }
  disegnaTestata();
  if (aperta === `${id}/${fase}`) return;
  togli();
  aperta = `${id}/${fase}`;
  ctx = contesto(id);
  corpo.className = `schermata s-${fase}`;
  schermata = FASI.find((f) => f.id === fase).modulo.monta(corpo, ctx);
  schermata?.aggiorna?.(puzzle);
  if (localStorage.getItem('claude-aperto') !== 'no' && innerWidth > 1180) apriClaude(true);
}

// --- Claude --------------------------------------------------------------------------------------

function apriClaude(si, muto = false) {
  if (si && !pannello && puzzle) {
    const radice = h('aside', { class: 'pannello-claude', 'aria-label': 'Claude' });
    lato.append(radice);
    const suo = Object.assign(contesto(puzzle.id), { chiudiPannello: () => apriClaude(false, true) });
    const m = claude.monta(radice, suo);
    pannello = { ...m, aggiorna: (p) => m.aggiorna?.(p), togli: () => { m.smonta?.(); suo.chiudi(); radice.remove(); } };
    m.aggiorna?.(puzzle);
  } else if (!si && pannello) {
    pannello.togli();
    pannello = null;
  }
  tastoClaude.setAttribute('aria-pressed', String(!!pannello));
  if (!muto) localStorage.setItem('claude-aperto', pannello ? 'si' : 'no');
}

// --- telefono ------------------------------------------------------------------------------------

/** Il codice da inquadrare. Resta giusto anche se il computer cambia rete mentre lo si guarda. */
async function telefono() {
  const accendi = () => api.post('/api/telefono', { acceso: true, puzzle: puzzle?.id });
  let rete;
  try {
    rete = await accendi();
  } catch (e) {
    guaio(e);
    return;
  }
  const collegati = h('p', { class: 'stato' }, 'In attesa del telefono');
  const segna = (n) => {
    collegati.className = n ? 'stato bene' : 'stato';
    scrivi(collegati, n ? 'Telefono collegato' : 'In attesa del telefono');
  };
  segna(stato?.telefoni);
  const qr = h('img', { alt: 'Codice da inquadrare con il telefono', class: 'qr' });
  const problema = h('span', {}), nota = h('p', { class: 'nota forse' }, icona('attenzione'), problema);
  const mostra = () => {
    qr.hidden = collegati.hidden = !rete.qr;
    if (rete.qr) qr.src = `data:image/svg+xml;utf8,${encodeURIComponent(rete.qr)}`;
    nota.hidden = !rete.avviso;
    scrivi(problema, rete.avviso || '');
  };
  mostra();
  const smetti = [ascolta('telefoni', (e) => segna(e.collegati)), ascolta('stato', async () => {
    try {
      const ora = (await api.get('/api/stato')).rete;
      if (!ora.acceso || (ora.indirizzo === rete.indirizzo && ora.avviso === rete.avviso)) return;
      rete = await accendi();
      mostra();
    } catch { /* che Incastro non risponde lo dice già l'avviso in basso */ }
  })];
  await dialogo({
    titolo: 'Usa il telefono sul tavolo',
    corpo: h('div', { class: 'pila', style: { gap: '14px' } },
      h('p', {}, 'Inquadra il codice con la fotocamera. Dal telefono scatti le foto dei pezzi e, quando il puzzle è risolto, vedi quale pezzo prendere e dove va.'),
      qr, collegati, nota,
      h('p', { class: 'minuto piano' }, 'Il telefono deve stare sulla stessa rete Wi-Fi. Se il computer chiede un permesso per la rete premi «Consenti»; se ci sono caselle da spuntare, spuntale tutte.')),
    azioni: [{ testo: 'Fatto', valore: true, forte: true }],
  });
  for (const basta of smetti) basta();
}

// --- eventi --------------------------------------------------------------------------------------

const rileggiStato = conCalma(async () => {
  try {
    stato = await api.get('/api/stato');
    if (aperta === 'inizio') schermata?.aggiorna?.(stato);
    pannello?.aggiorna?.(puzzle);
  } catch (e) {
    guaio(e);
  }
}, 80);

let cadutoDa = null;
ascolta('puzzle', (e) => (e.puzzle === dove().puzzle ? rileggi() : aperta === 'inizio' && rileggiStato()));
ascolta('elenco', rileggiStato);
ascolta('stato', rileggiStato);
ascolta('telefoni', (e) => { if (stato) stato.telefoni = e.collegati; });
ascolta('lavoro', (e) => {
  if (!puzzle || e.puzzle !== puzzle.id) return;
  const cambiato = !puzzle.lavoro !== !e.lavoro || puzzle.lavoro?.tipo !== e.lavoro?.tipo;
  puzzle.lavoro = e.lavoro;
  filo.hidden = !e.lavoro;
  filo.quota(e.lavoro?.quota);
  if (cambiato) schermata?.aggiorna?.(puzzle);
});
ascolta('caduto', () => {
  cadutoDa ??= setTimeout(() => avviso('Incastro non risponde. Controlla che il programma sia aperto sul computer.', { male: true, dura: 60000 }), 3000);
});
ascolta('riaperto', () => {
  clearTimeout(cadutoDa);
  cadutoDa = null;
  document.querySelector('.avvisi')?.replaceChildren();
  rileggiStato();
  rileggi();
});

// --- avvio ---------------------------------------------------------------------------------------

addEventListener('hashchange', naviga);
// un file lasciato cadere fuori posto non deve portare via la pagina
for (const t of ['dragover', 'drop']) addEventListener(t, (e) => e.preventDefault());

try {
  stato = await api.get('/api/stato');
  apriEventi();
  await naviga();
} catch (e) {
  cambia(corpo, h('div', { class: 'al-centro' }, h('h2', {}, e.message), bottone('Riprova', { icona: 'riprova', forte: true, su: () => location.reload() })));
}

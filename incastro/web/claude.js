// Il pannello di Claude: che cosa sta facendo, la conversazione, dove gli si scrive. Quello che scrive lui è sempre
// e solo testo; i numeri dei pezzi che nomina portano al pezzo.

import { annuncia, api, avviso, bottone, cambia, dialogo, dove, guaio, h, icona, numeroPezzo, quando, scrivi } from './nucleo.js';

const STACCO = 15 * 60;         // secondi di silenzio dopo i quali si riscrive l'ora
const RIGHE = 7;                // il campo cresce fin qui, poi scorre
const TERMINALE = /mac/i.test(navigator.platform)
  ? ['Apri il Terminale del Mac', '(tasto Comando e spazio, scrivi «terminale», Invio)']
  : ['Apri il terminale di Windows', '(tasto Windows, scrivi «terminale», Invio)'];
const COMPITI = { scatola: 'Legge la scatola', controllo: 'Controlla i pezzi dubbi', chat: 'Cerca la risposta' };

/** Quello che si stava scrivendo, per puzzle: resta anche se il pannello si chiude. */
const bozze = new Map();

/** I pezzi nominati in una frase: «pezzo 231», «i pezzi 12, 45 e 99», «il 744». Gli altri numeri non sono pezzi. */
const NOMINATI = new RegExp('\\bpezz[oi]\\s+(?:numero\\s+)?\\d{1,5}(?:\\s*(?:,|e|ed|o|poi)\\s*(?:il\\s+|al\\s+|l[\'’])?\\d{1,5}\\b)*'
  + '|\\b(?:il|al|col|dal|del|sul)\\s\\d{1,5}\\b(?!\\s*(?:%|per cento|gradi|caselle|pezzi|righe|colonne))', 'gi');

function conNumeri(testo, quanti, apri) {
  testo = testo.replace(/\b(riga|colonna) (?=\d)/gi, '$1\u00a0');        // un posto non si spezza a fine riga
  const parti = [];
  let da = 0;
  for (const frase of testo.matchAll(NOMINATI)) {
    for (const cifre of frase[0].matchAll(/\d+/g)) {
      const n = Number(cifre[0]), qui = frase.index + cifre.index;
      if (n < 1 || n > quanti) continue;
      const coda = testo.slice(qui + cifre[0].length).match(/^[,.;:!?)»]/)?.[0] || '';      // la virgola non va a capo da sola
      parti.push(testo.slice(da, qui), h('span', { class: 'unito' }, numeroPezzo(n, apri), coda));
      da = qui + cifre[0].length + coda.length;
    }
  }
  return [...parti, testo.slice(da)];
}

const oraDi = (t) => {
  const d = new Date(t * 1000);
  return d.toDateString() === new Date().toDateString() ? d.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' }) : quando(t);
};

async function copia(testo, dentro) {
  try {
    await navigator.clipboard.writeText(testo);
    avviso('Copiato: incollalo nel terminale.');
  } catch {
    getSelection().selectAllChildren(dentro);
    avviso('Non riesco a copiarlo da solo: è selezionato, premi Ctrl+C.');
  }
}

/** Un comando da terminale con il suo bottone per copiarlo. */
function comando(testo) {
  const codice = h('code', {}, testo);
  return h('span', { class: 'comando' }, codice, bottone('Copia il comando', { icona: 'copia', solo: true, quieto: true, su: () => copia(testo, codice) }));
}

export function monta(radice, ctx) {
  const id = ctx.puzzle.id;
  let smontato = false, chiave = null;
  let viste = [], collegato = '', idee = '';      // che cosa c'è già sullo schermo, per non rifarlo
  let fatte = [], parla = '', inizio = 0, battito = 0;

  const puo = () => {
    const c = ctx.stato?.claude;
    return !c || (c.trovato && c.accesso);        // finché non si sa si lascia scrivere
  };
  const lavora = () => ctx.puzzle.claude.stato === 'al lavoro';

  // --- in testa: chi è e che cosa sta facendo ----------------------------------------------------

  const compito = h('p', { class: 'compito', role: 'status' });
  const ferma = bottone('Ferma', { icona: 'ferma', su: () => ctx.post('claude/ferma') });
  const testa = h('header', {}, icona('claude'), h('div', {}, h('h2', {}, 'Claude'), compito), ferma,
    bottone('Chiudi', { icona: 'chiudi', solo: true, quieto: true, su: () => ctx.chiudiPannello?.() }));

  // --- la conversazione --------------------------------------------------------------------------

  const voci = h('ol', { class: 'voci', role: 'log', 'aria-label': 'La conversazione con Claude' });
  const vivo = h('ul', { class: 'vivo', 'aria-live': 'polite' });
  const pronte = h('div', { class: 'pronte' });
  const daFare = h('section', { class: 'da-fare' });
  const racconto = h('div', { class: 'racconto' }, h('div', { class: 'foglio' }, voci, vivo, pronte, daFare));
  const giu = bottone('Vai all’ultimo messaggio', { icona: 'giu', solo: true, su: () => inFondo(true) });
  giu.hidden = true;
  let attaccato = true;           // si segue la conversazione finché non si scorre indietro
  racconto.addEventListener('scroll', () => {
    attaccato = racconto.scrollHeight - racconto.scrollTop - racconto.clientHeight < 40;
    giu.hidden = attaccato;
  }, { passive: true });
  const inFondo = (dolce) => racconto.scrollTo({ top: racconto.scrollHeight, behavior: dolce ? 'smooth' : 'instant' });
  const crescita = new ResizeObserver(() => attaccato && inFondo());
  crescita.observe(racconto);
  crescita.observe(racconto.firstChild);

  /** Porta sui pezzi; se il pannello copre la schermata si toglie di mezzo. */
  function mostra(pezzi) {
    // il fuoco non resta sul numero: l'Invio che segue deve valere per il pezzo, non riaprirlo
    if (!document.activeElement?.matches(':focus-visible')) document.activeElement?.blur();
    if (matchMedia('(max-width: 1100px)').matches) ctx.chiudiPannello?.();
    ctx.evidenzia(pezzi);
  }

  function voce(m, prima) {
    const quanti = ctx.puzzle.raccolta?.pezzi || 0, testo = (t) => conNumeri(t, quanti, (n) => mostra([n]));
    const corpo = m.testo.trim().split(/\n\s*\n/).map((t) => h('p', {}, testo(t)));
    const pezzi = (m.pezzi || []).filter((n) => n <= quanti);
    return h('li', { class: `voce da-${m.da}` },
      (!prima || m.quando - prima.quando > STACCO) && h('p', { class: 'ora' }, oraDi(m.quando)),
      h('div', { class: 'detto' }, h('span', { class: 'solo-voce' }, { tu: 'Tu: ', claude: 'Claude: ', app: 'Incastro: ' }[m.da]), corpo),
      m.azioni?.length > 0 && h('ul', { class: 'azioni', 'aria-label': 'Che cosa ha fatto' }, m.azioni.map((a) => h('li', {}, icona('fatto'), h('span', {}, testo(a))))),
      pezzi.length > 1 && h('button', { type: 'button', class: 'rimando', onclick: () => mostra(pezzi) }, 'Mostrameli tutti'));
  }

  function conversazione(messaggi) {
    const firme = messaggi.map((m) => `${m.id}/${m.testo.length}/${ctx.puzzle.raccolta?.pezzi || 0}`);
    if (firme.length === viste.length && firme.every((f, i) => f === viste[i])) return;
    const seguito = viste.length && viste.every((f, i) => f === firme[i]);
    if (!seguito) voci.replaceChildren();
    for (let i = seguito ? viste.length : 0; i < messaggi.length; i++) voci.append(voce(messaggi[i], messaggi[i - 1]));
    viste = firme;
  }

  /** Quello che succede mentre lavora: le ultime azioni, e quello che dice strada facendo. */
  function dipingiVivo() {
    const si = lavora(), da = Math.floor((Date.now() - inizio) / 60e3);
    radice.classList.toggle('al-lavoro', si);
    ferma.hidden = !si;
    scrivi(compito, !si ? '' : `${COMPITI[ctx.puzzle.claude.compito] || 'Lavora'}${inizio && da >= 1 ? `, da ${da === 1 ? 'un minuto' : `${da} minuti`}` : ''}`);
    vivo.hidden = !si;
    if (si && !battito) battito = setInterval(dipingiVivo, 15e3);
    if (!si && battito) battito = clearInterval(battito) || 0;
    if (!si) return;
    const ultime = fatte.slice(-4), nuova = JSON.stringify([ultime, parla]);
    if (nuova === chiave && vivo.firstChild) return;
    chiave = nuova;
    cambia(vivo, ultime.map((a, i) => h('li', { class: i === ultime.length - 1 && !parla ? 'adesso' : '' }, i === ultime.length - 1 && !parla ? h('i') : icona('fatto'), h('span', {}, a))),
      parla && h('li', { class: 'dice' }, parla),
      !ultime.length && !parla && h('li', { class: 'adesso' }, h('i'), h('span', {}, 'Ci pensa')));
  }

  // --- domande pronte: solo finché non se ne è fatta una -----------------------------------------

  async function domande(p) {
    if (!puo() || lavora() || p.claude.messaggi.some((m) => m.da === 'tu')) return [];
    const m = p.montaggio, s = p.soluzione;
    if (s?.stato !== 'pronta') {
      return !p.figura ? ['Come si comincia?', 'Che foto servono?']
        : !p.foto.length ? ['Come faccio delle buone foto?', 'Posso fotografare i pezzi poco alla volta?']
          : ['Le foto vanno bene?', p.raccolta?.stato === 'pronta' ? 'Quali punti saranno i più difficili?' : 'Che cosa manca per risolverlo?'];
    }
    if (dove().fase !== 'montaggio') {
      return [s.dubbi > 0 && { testo: s.dubbi === 1 ? 'Controlla il pezzo dubbio' : `Controlla i ${s.dubbi} pezzi dubbi`, compito: 'controllo' },
        'Da dove conviene cominciare?', 'Quali sono i punti più difficili?'].filter(Boolean);
    }
    if (m.prossima == null) return ['Com’è andata?'];
    const n = (await ctx.scena('montato')).caselle[m.prossima]?.n;
    return [n && `Non trovo il pezzo ${n}: com’è fatto?`, n && `Il pezzo ${n} non entra`, 'Quali pezzi si riconoscono a colpo d’occhio?'].filter(Boolean);
  }

  async function dipingiPronte(p) {
    let lista = [];
    try {
      lista = await domande(p);
    } catch { /* la scena non si legge: lo dice già la schermata */ }
    if (smontato) return;
    const vuoto = !p.claude.messaggi.length, nuove = JSON.stringify([lista, vuoto]);
    if (nuove === idee) return;
    idee = nuove;
    pronte.hidden = !lista.length;
    cambia(pronte, vuoto && [h('h3', {}, 'Vede quello che vedi tu'),
      h('p', { class: 'piano' }, 'La figura, il tavolo, ogni pezzo e il suo posto. Chiedigli dove va un pezzo, o di ricontrollare un punto che non ti convince.')],
    lista.map((d) => bottone(d.testo || d, { su: () => (d.compito ? ctx.post('claude', { compito: d.compito }) : ctx.post('claude', { testo: d })) })));
  }

  // --- dove si scrive ----------------------------------------------------------------------------

  const campo = h('textarea', { rows: '1', placeholder: 'Scrivi a Claude', 'aria-label': 'Scrivi a Claude', autocomplete: 'off', maxlength: '4000' });
  const manda = bottone('Manda', { icona: 'manda', solo: true, quieto: true, title: 'Manda (Invio)', su: async () => {
    const testo = campo.value;
    if (!testo.trim()) {
      campo.focus();
      return;
    }
    attaccato = true;
    await ctx.post('claude', { testo: testo.trim() });
    if (campo.value === testo) campo.value = '';          // se intanto si è continuato a scrivere, resta
    cresce();
  } });
  const scrive = h('form', { class: 'scrive', onsubmit: (e) => e.preventDefault() }, campo, manda);
  function cresce() {
    bozze.set(id, campo.value);
    campo.style.height = 'auto';
    const riga = parseFloat(getComputedStyle(campo).lineHeight) || 21;
    campo.style.height = `${Math.min(campo.scrollHeight, riga * RIGHE + 20)}px`;
    manda.classList.toggle('forte', !!campo.value.trim());
    manda.classList.toggle('quieto', !campo.value.trim());
  }
  campo.value = bozze.get(id) || '';
  campo.addEventListener('input', cresce);
  campo.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') campo.blur();
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
    e.preventDefault();
    manda.click();
  });

  // --- in fondo: da solo, e da un terminale ------------------------------------------------------

  const daSolo = h('input', { type: 'checkbox' });
  daSolo.addEventListener('change', async () => {
    try {
      await api.post('/api/impostazioni', { claude_da_solo: daSolo.checked });
      if (ctx.stato?.impostazioni) ctx.stato.impostazioni.claude_da_solo = daSolo.checked;
    } catch (e) {
      daSolo.checked = !daSolo.checked;
      guaio(e);
    }
  });
  const collega = bottone('Collega una tua sessione', { icona: 'terminale', quieto: true, su: () => { spiega(); } });
  const sotto = h('footer', {}, h('label', { class: 'interruttore' }, daSolo, h('span', {}, 'Claude lavora da solo', h('small', {}, 'Legge la scatola e controlla i dubbi'))), collega);

  const spiega = () => dialogo({
    titolo: 'Collega una tua sessione', larghezza: 600,
    corpo: h('div', { class: 'claude-collega' },
      h('p', {}, 'Se usi già Claude Code per conto tuo, può aiutarti anche da lì: vede il tavolo, la figura e ogni pezzo, e quello che cambia compare qui.'),
      h('ol', {}, h('li', {}, `${TERMINALE.join(' ')}.`),
        h('li', {}, 'Incolla questo comando e premi Invio. Basta una volta.', comando(ctx.stato.claude.comando)),
        h('li', {}, 'Scrivi «claude», premi Invio e chiedigli del puzzle.')),
      h('p', { class: 'minuto piano' }, 'Funziona finché Incastro è aperto. Dentro il comando c’è la chiave della tua app: non darlo ad altri.')),
    azioni: [{ testo: 'Chiudi', valore: null }],
  });

  /** Claude Code che manca o senza accesso: i passi per averlo, al posto del campo. */
  function collegamento() {
    const st = ctx.stato, c = st?.claude, firma = JSON.stringify([c, st?.impostazioni]);
    if (firma === collegato) return;
    collegato = firma;
    const va = puo();
    daFare.hidden = va;
    scrive.hidden = !va;
    sotto.hidden = !va || !c;
    daSolo.checked = st?.impostazioni?.claude_da_solo !== false;
    collega.hidden = !c?.comando;
    if (va) return;
    const sito = h('a', { href: 'https://claude.com/claude-code', target: '_blank', rel: 'noreferrer' }, 'claude.com/claude-code');
    const passi = c.trovato ? [[`${TERMINALE.join(' ')}.`], ['Scrivi ', comando('claude'), ' e premi Invio.'], ['Segui le istruzioni per entrare con il tuo abbonamento, poi torna qui.']]
      : [['Scaricalo da ', sito, ' e installalo.'], [`${TERMINALE[0]}, scrivi `, comando('claude'), ' e premi Invio.'], ['Entra con il tuo abbonamento, poi torna qui.']];
    cambia(daFare, h('h3', {}, c.trovato ? 'A Claude Code manca l’accesso' : 'Claude Code non è su questo computer'),
      h('p', { class: 'piano' }, 'Incastro funziona anche senza. Con Claude, però, la scatola la legge lui e i pezzi dubbi li ricontrolla lui.'),
      h('ol', {}, passi.map((x) => h('li', {}, h('span', {}, x)))),
      bottone('Ricontrolla', { icona: 'riprova', su: async () => {
        const nuovo = (await api.get('/api/stato')).claude;
        annuncia({ tipo: 'stato' });
        if (!(nuovo.trovato && nuovo.accesso)) avviso(nuovo.errore || 'Non è ancora pronto.', { dura: 7000 });
      } }));
  }

  // ----------------------------------------------------------------------------------------------

  radice.append(testa, h('div', { class: 'mezzo' }, racconto, giu), scrive, sotto);

  ctx.su('claude', (e) => {
    if (e.evento === 'avvio') {
      fatte = [];
      parla = '';
      inizio = Date.now();
    } else if (e.evento === 'azione' && e.testo) {
      if (e.testo !== fatte.at(-1)) fatte.push(e.testo);
      parla = '';
    } else if (e.evento === 'testo') parla = e.testo;
    if (e.evento !== 'fine') dipingiVivo();
  });

  // le domande pronte cambiano con la schermata, e il pannello resta aperto da una all'altra
  const altrove = () => !smontato && ctx.puzzle?.id === id && dipingiPronte(ctx.puzzle);
  addEventListener('hashchange', altrove);

  let primaVolta = true;
  return {
    aggiorna(p) {
      collegamento();
      conversazione(p.claude.messaggi);
      if (!lavora()) {
        fatte = [];
        parla = '';
        inizio = 0;
      }
      dipingiVivo();
      dipingiPronte(p);
      if (!primaVolta) return;
      primaVolta = false;
      cresce();
      inFondo();
    },
    smonta() {
      smontato = true;
      removeEventListener('hashchange', altrove);
      clearInterval(battito);
      crescita.disconnect();
    },
  };
}

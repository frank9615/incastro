// La soluzione: da qui si fa risolvere il puzzle, si vedono i pezzi volare al loro posto e poi si guarda com'è
// andata, un pezzo alla volta se serve.

import { avanzamento, bottone, cambia, conferma, conta, guaio, h, icona, numeroPezzo, plurale, posto, scrivi } from '../nucleo.js';
import { Mappa } from '../mappa.js';
import { Palco, senzaMoto } from './volo.js';
import { Ritratto, Tavoletta, colonna, comeGira, riga, ritagliaStrato, zona } from './pezzo.js';

const GRUPPI = [
  { id: 'sicuri', uno: 'sicuro', molti: 'sicuri', testo: 'Combaciano coi vicini e con la figura.' },
  { id: 'probabili', uno: 'quasi sicuro', molti: 'quasi sicuri', testo: 'Tornano bene, manca solo una conferma.' },
  { id: 'dubbi', uno: 'dubbio', molti: 'dubbi', testo: 'Lì ci starebbe bene anche un altro pezzo.' },
  { id: 'vuote', uno: 'posto vuoto', molti: 'posti vuoti', testo: 'Il pezzo giusto non è nelle foto.' },
  { id: 'avanzati', uno: 'avanzato', molti: 'avanzati', testo: 'Pezzi senza un posto: li decidi tu.' },
];

const FIDUCIA = {
  3: ['bene', 'Sicuro', 'Combacia coi vicini e con la figura.'],
  2: ['bene', 'Quasi sicuro', 'Combacia bene, ma non l’ho confrontato con tutti i vicini.'],
  1: ['forse', 'Dubbio', 'Ci starebbe bene anche un altro pezzo: provalo con le mani.'],
};

// il volo parte da solo una volta per ogni soluzione fatta da capo; le correzioni non lo fanno ripartire
const chiaveVolo = (p) => `volo/${p.id}`;
export const voloVisto = (p) => localStorage.getItem(chiaveVolo(p)) === String(p.raccolta?.versione);
const segnaVolo = (p) => localStorage.setItem(chiaveVolo(p), String(p.raccolta?.versione));
const scordaVolo = (p) => localStorage.removeItem(chiaveVolo(p));

export function monta(radice, ctx) {
  let smontata = false, fase = '', mappa = null, palco = null, scena = null, tavolo = null, versione = null;
  let giro = null;            // { nome, voci: [{ casella } | { n }], i }: quello che si guarda uno alla volta
  let scelta = null;          // { casella } o { n } aperto nel pannello
  let quota = 0, numeri = localStorage.getItem('soluzione-numeri') === 'si', pensa = false;
  let novita = null;          // dopo «Non è lui»: { casella, prima, altre: Set } finché si guarda quel pezzo
  let volando = null;         // il volo in corso: { salta } oppure null
  let accesi = null, buio = 0, giroBuio = 0;    // le caselle in luce mentre si guardano una alla volta

  // --- scena -------------------------------------------------------------------------------------
  const tela = h('div', { class: 'tela' });
  const quadro = h('div', { class: 'quadro' });
  const messaggio = h('div', { class: 'al-centro' });
  tela.append(quadro, messaggio);

  const cursore = h('input', { type: 'range', min: '0', max: '100', value: '0', 'aria-label': 'Dai pezzi veri alla figura della scatola' });
  cursore.addEventListener('input', () => sfuma(cursore.value / 100));
  const versoPezzi = h('button', { type: 'button', class: 'capo', onclick: () => sfuma(0, true) }, 'Pezzi');
  const versoFigura = h('button', { type: 'button', class: 'capo', onclick: () => sfuma(1, true) }, 'Figura');
  const tastoNumeri = bottone('Numeri', { icona: 'testo', title: 'Scrivi i numeri sui pezzi', 'aria-pressed': String(numeri), su: () => {
    numeri = !numeri;
    localStorage.setItem('soluzione-numeri', numeri ? 'si' : 'no');
    tastoNumeri.setAttribute('aria-pressed', String(numeri));
    mappa?.ridisegna();
  } });
  const strumenti = h('div', { class: 'consolle' },
    h('div', { class: 'cursore' }, versoPezzi, cursore, versoFigura),
    h('div', { class: 'fila' }, tastoNumeri, bottone('Tutto', { icona: 'tutto', title: 'Vedi il puzzle intero', su: () => mappa?.inquadra({ tutto: true }) }),
      bottone('Rivedi', { icona: 'parti', title: 'Rivedi i pezzi che vanno al loro posto', su: () => vola() })));
  const passo = h('p', { class: 'passo', role: 'status' }), barra = avanzamento(), percento = h('span', { class: 'cifre' });
  const lavoro = h('div', { class: 'consolle' }, passo, barra, percento);
  const inVolo = h('div', { class: 'consolle' }, h('p', { class: 'passo' }, 'I pezzi vanno al loro posto'),
    bottone('Salta', { icona: 'avanti', su: salta }));
  const quieta = h('div', { class: 'consolle' }, h('p', { class: 'passo' }, 'Il tuo tavolo, visto dall’alto'), h('p', { class: 'cifre' }));

  const pannello = h('section', { class: 'pannello', 'aria-label': 'Com’è andata' });
  const banco = h('div', { class: 'banco' },
    h('section', { class: 'scena scuro', 'aria-label': 'Il puzzle' }, tela, strumenti, lavoro, inVolo, quieta), pannello);
  radice.append(banco);

  const mostra = (quale) => {
    for (const c of [strumenti, lavoro, inVolo, quieta]) c.hidden = c !== quale;
  };

  // --- palco: il tavolo prima e durante, il volo alla fine ---------------------------------------

  async function preparaPalco(grande = 24) {
    tavolo = await ctx.scena('tavolo');
    if (smontata || palco) return;
    palco = new Palco(quadro);
    palco.tela.addEventListener('click', salta);
    await palco.carica(tavolo, ctx.strato('tavolo', tavolo).url, grande);
  }

  function togliPalco() {
    palco?.distruggi();
    palco = null;
  }

  /** Dove si vedrà il puzzle finito, nei punti della tela. */
  const vistaMappa = () => {
    const [x, y] = mappa.schermo(0, 0);
    return { s: mappa.vista.scala, x, y };
  };

  function salta() {
    if (volando) volando.salta = true;
    palco?.salta();
  }

  /** Un volo lasciato a metà: è cominciato un altro lavoro, o si cambia schermata. */
  function interrompi() {
    if (!volando) return;
    volando = null;
    banco.classList.remove('vola');
    togliPalco();
  }

  async function vola() {
    if (volando || !mappa || !scena) return;
    const mio = volando = { salta: false }, sono = () => volando === mio && !smontata;
    segnaVolo(ctx.puzzle);
    chiudi(false);
    mostra(inVolo);
    banco.classList.add('vola');
    try {
      mappa.inquadra({ tutto: true, anima: false });
      sfuma(0);
      await preparaPalco(mappa.vista.scala * scena.casella);
      if (!sono()) return;
      if (!senzaMoto() && !mio.salta) {
        await new Promise((r) => setTimeout(r, palco.quota == null ? 450 : 120));
        if (!sono()) return;
        if (!mio.salta) await palco.vola(scena, vistaMappa);
      }
      // senza movimento, o saltando: il tavolo sfuma nel puzzle finito
      if (sono()) await dissolvi(senzaMoto() ? 900 : 320);
    } catch (e) {
      if (sono()) guaio(e);
    } finally {
      if (sono()) {
        interrompi();
        if (fase === 'risolto') mostra(strumenti);
      }
    }
  }

  const dissolvi = (ms) => (palco ? palco.tela.animate([{ opacity: 1 }, { opacity: 0 }], { duration: ms, easing: 'ease-in-out', fill: 'forwards' }).finished : null);

  // --- mappa: il puzzle ricomposto ---------------------------------------------------------------

  async function mostraPuzzle(p) {
    const nuova = await ctx.scena('montato');
    if (smontata || versione === p.soluzione.versione) return;
    versione = p.soluzione.versione;
    const altra = !scena || scena.larghezza !== nuova.larghezza || scena.altezza !== nuova.altezza || scena.colonne !== nuova.colonne;
    scena = nuova;
    const sagome = scena.caselle.map((c, k) => ({ id: k, p: c.p, c: c.c, testo: c.n ? String(c.n) : '' }));
    if (altra) {
      mappa?.distruggi();
      const posto_ = h('div', { class: 'mappa' });
      quadro.querySelector('.mappa')?.remove();
      quadro.prepend(posto_);
      mappa = new Mappa(posto_, { larghezza: scena.larghezza, altezza: scena.altezza,
        etichetta: 'Il puzzle ricomposto. Frecce per spostarsi, più e meno per ingrandire, zero per vederlo tutto, invio per scegliere il pezzo al centro.',
        strati: [ctx.strato('montato', scena), ctx.strato('figura', scena, { opacita: quota })] });
      mappa.aspetto(aspetto);
      mappa.su('tocca', ({ id }) => (volando ? salta() : id == null ? chiudi() : apri({ casella: id })));
    } else {
      for (const nome of ['montato', 'figura']) mappa.aggiorna(ctx.strato(nome, scena));
    }
    mappa.forme(sagome);
    // solo le sagome: attorno al puzzle e nei posti vuoti si vede il fondo della scena
    mappa.maschera('montato', new Set(scena.caselle.flatMap((c, k) => (c.n ? [k] : []))));
    buchi();
    velo();
    disegnaPannello(p);
  }

  /** Il giallo indica una casella sola, quella aperta; i dubbi hanno un filo bianco; gli altri contorni si
   *  vedono appena, e solo dove serve: sulla figura, per capire dove passano i tagli. */
  function aspetto(f) {
    const c = scena.caselle[f.id];
    const testo = numeri && c.n ? String(c.n) : '';
    if (scelta?.casella === f.id) return { bordo: '#ffcf1a', spessore: 4, testo, sopra: true };
    if (novita?.altre.has(f.id)) return { bordo: '#fff', spessore: 2.5, testo, sopra: true };
    // il velo si stende pezzo per pezzo: fuori dal puzzle il fondo resta quello della scena
    if (buio > 0 && !accesi.has(f.id)) return { bordo: 'transparent', spessore: 0, riempi: `rgb(12 17 20 / ${buio.toFixed(2)})`, testo: '' };
    if (!c.n) return { bordo: 'rgb(255 255 255 / 0.55)', spessore: 1.5, testo: '' };
    if (c.s === 1) return { bordo: 'rgb(255 255 255 / 0.95)', spessore: 1.5, testo, sopra: true };
    return { bordo: `rgb(20 28 32 / ${(0.1 + 0.42 * quota).toFixed(2)})`, spessore: 1, testo };
  }

  /** Guardando un posto vuoto, nei buchi si vede la figura: è così che è fatto il pezzo da cercare. */
  function buchi() {
    const vuota = scelta?.casella != null && !scena.caselle[scelta.casella].n;
    mappa.maschera('figura', new Set(vuota ? vociDi('vuote').map((v) => v.casella) : scena.caselle.keys()));
    mappa.opacita('figura', vuota ? 1 : quota);
  }

  function velo() {
    const quali = giro?.voci.flatMap((v) => (v.casella != null ? [v.casella] : [])) ?? [];
    if (quali.length) accesi = new Set(quali);
    const meta = quali.length ? 0.7 : 0;
    cancelAnimationFrame(giroBuio);
    const passo = () => {
      buio = senzaMoto() || Math.abs(meta - buio) < 0.03 ? meta : buio + (meta - buio) * 0.22;
      mappa?.ridisegna();
      if (buio !== meta) giroBuio = requestAnimationFrame(passo);
    };
    if (buio !== meta || quali.length) passo();
  }

  function sfuma(v, anima = false) {
    quota = v;
    if (cursore.value !== String(Math.round(v * 100))) cursore.value = Math.round(v * 100);
    versoPezzi.classList.toggle('acceso', v < 0.5);
    versoFigura.classList.toggle('acceso', v >= 0.5);
    if (mappa && scena && scelta?.casella != null) buchi();
    else mappa?.opacita('figura', v, anima);
    mappa?.ridisegna();
  }

  // --- un pezzo alla volta -----------------------------------------------------------------------

  const vociDi = (nome) => {
    if (nome === 'avanzati') return scena.avanzati.map((n) => ({ n }));
    const quale = { sicuri: (c) => c.n && c.s === 3, probabili: (c) => c.n && c.s === 2, dubbi: (c) => c.n && c.s === 1, vuote: (c) => !c.n }[nome];
    return scena.caselle.flatMap((c, k) => (quale(c) ? [{ casella: k }] : []));
  };

  /** Comincia a guardarli uno a uno: prima si vedono tutti insieme, poi si va sul primo. */
  function percorri(nome, voci = vociDi(nome)) {
    if (!voci.length || volando) return;
    giro = { nome, voci, i: 0 };
    velo();
    apri(voci[0], { porta: false });
    if (voci[0].casella == null) return;
    mappa.inquadra({ tutto: true });
    const questo = giro;
    setTimeout(() => {
      if (giro === questo && giro.i === 0 && scelta?.casella === voci[0].casella) porta(voci[0].casella);
    }, 1100);
  }

  function vaiA(di) {
    if (!giro) return;
    giro.i = (giro.i + di + giro.voci.length) % giro.voci.length;
    apri(giro.voci[giro.i]);
  }

  const porta = (casella) => mappa.inquadra({ ids: [casella], margine: 2.6 });

  function apri(voce, { porta: muovi = !!giro } = {}) {
    scelta = voce;
    if (giro) {
      const i = giro.voci.findIndex((v) => v.casella === voce.casella && v.n === voce.n);
      if (i >= 0) giro.i = i;
      else {
        giro = null;          // ne ha toccato un altro: il giro è finito
        velo();
        muovi = false;
      }
    }
    if (novita?.casella !== voce.casella) novita = null;
    if (mappa) buchi();
    mappa?.ridisegna();
    if (voce.casella != null && muovi) porta(voce.casella);
    disegnaPannello(ctx.puzzle);
  }

  function chiudi(anima = true) {
    if (!scelta && !giro) return;
    const era = giro;
    scelta = giro = novita = null;
    velo();
    if (mappa) buchi();
    mappa?.ridisegna();
    if (era && anima) mappa?.inquadra({ tutto: true });
    disegnaPannello(ctx.puzzle);
  }

  async function nonELui(casella) {
    const prima = scena.caselle[casella].n;
    pensa = true;
    disegnaPannello(ctx.puzzle);
    try {
      const r = await ctx.post('montaggio', { azione: 'non_entra', casella });
      if (smontata) return;
      novita = { casella, prima, altre: new Set(r.cambiate.filter((k) => k !== casella)) };
      await mostraPuzzle(r.puzzle);
    } finally {
      pensa = false;
      if (!smontata) {
        mappa?.ridisegna();
        disegnaPannello(ctx.puzzle);
      }
    }
  }

  // --- pannello ----------------------------------------------------------------------------------

  const ritratto = new Ritratto({ lato: 0.47 });
  let tavoletta = null, ultimoRitratto = '';

  function disegnaPannello(p) {
    pannello.setAttribute('aria-busy', String(pensa));
    if (fase === 'risolto') (scelta ? disegnaPezzo : disegnaEsito)(p);
    else if (fase === 'lavoro') disegnaLavoro(p);
    else disegnaPrima(p);
  }

  /** Riempie il pannello solo se è cambiato qualcosa: chi sta leggendo o premendo non deve perdere il posto. */
  let vistoPannello = '';
  function riempi(chiave, ...figli) {
    if (vistoPannello === chiave) return false;
    const stessa = vistoPannello.split('|')[0] === chiave.split('|')[0], su = pannello.scrollTop;
    const fuoco = pannello.contains(document.activeElement) ? document.activeElement.dataset.fuoco : null;
    vistoPannello = chiave;
    cambia(pannello, ...figli.map((f) => (typeof f === 'function' ? f() : f)));
    pannello.scrollTop = stessa ? su : 0;
    if (fuoco) pannello.querySelector(`[data-fuoco="${fuoco}"]`)?.focus({ preventScroll: true });
    return true;
  }

  // prima: che cosa c'è, che cosa manca

  const voce = (titolo, testo, azione, immagine) => h('li', {},
    immagine ? h('img', { src: immagine, alt: '' }) : h('span', { class: 'buco' }, icona('pezzo')),
    h('div', {}, h('h3', {}, titolo), h('p', { class: 'minuto piano' }, testo)), azione);

  function disegnaPrima(p) {
    const f = p.figura, r = p.raccolta, s = p.soluzione, pronta = r?.stato === 'pronta', pronto = f && pronta;
    const errore = pronta ? s?.stato === 'errore' && s.errore : r?.stato === 'errore' && r.errore, fermo = pronta && s?.stato === 'fermato';
    const unisce = !pronta && !errore && p.foto.length > 0 && r?.stato !== 'fermato';
    const pochi = pronta && f?.dichiarati && r.pezzi < f.dichiarati * 0.97;
    const titolo = errore ? (pronta ? 'Non ci sono riuscito' : 'Prima vanno sistemate le foto') : !pronto ? (unisce && f ? 'Quasi pronto' : 'Prima mi serve qualcosa') : fermo ? 'Mi sono fermato' : 'È tutto pronto';
    const testo = errore ? null : pronto ? 'Confronto ogni pezzo con la figura e con tutti gli altri, finché trovo il posto di ognuno. Di solito basta un minuto.'
      : unisce && f ? 'Sto ancora guardando le foto. Appena ho finito puoi risolvere il puzzle.'
        : 'Per capire dove va ogni pezzo mi servono la figura finita e le foto dei pezzi sparsi sul tavolo.';
    const mini = p.foto.find((x) => x.mini)?.mini;
    riempi(`prima|${titolo}|${errore}|${f?.url}|${f?.dichiarati}|${r?.versione}|${p.foto.length}|${r?.pezzi}`,
      h('div', { class: 'pila' }, h('h2', {}, titolo), testo && h('p', { class: 'piano' }, testo)),
      errore && h('p', { class: 'nota male' }, icona('errore'), h('span', {}, errore)),
      () => h('ul', { class: 'occorrente' },
        voce('La figura', f ? [f.titolo && `«${f.titolo}»`, f.dichiarati && plurale(f.dichiarati, 'pezzo', 'pezzi')].filter(Boolean).join(', ') || 'C’è, con gli angoli segnati.' : 'La foto della scatola, o del puzzle finito.',
          bottone(f ? 'Controlla' : 'Aggiungi', { su: () => ctx.vai('figura') }), f?.url),
        voce('I pezzi', pronta ? `${plurale(r.pezzi, 'pezzo', 'pezzi')} in ${plurale(p.foto.length, 'foto', 'foto')}.` : p.foto.length ? `${plurale(p.foto.length, 'foto', 'foto')}, ancora da unire.` : 'Una o più foto del tavolo, dall’alto.',
          bottone(p.foto.length ? 'Controlla' : 'Aggiungi', { su: () => ctx.vai('foto') }), mini)),
      pochi && h('p', { class: 'nota forse' }, icona('attenzione'), h('span', {}, `Sulla scatola ce ne sono ${conta(f.dichiarati)}: ne mancano circa ${conta(f.dichiarati - r.pezzi)}. Puoi risolverlo lo stesso, ma resterà qualche buco.`)),
      () => h('footer', {}, bottone(errore || fermo ? 'Riprova' : 'Risolvi il puzzle', { icona: errore || fermo ? 'riprova' : 'pezzo', forte: true, grande: true, disabled: !pronto, su: risolvi })));
  }

  async function risolvi() {
    scordaVolo(ctx.puzzle);
    await ctx.post('risolvi');
  }

  // durante: i passi veri, uno sotto l'altro

  let passi = [];
  function disegnaLavoro() {
    const elenco = passi.length ? passi : ['Riprendo in mano i pezzi'];     // i primi secondi, prima che il server dica che cosa fa
    riempi(`lavoro|${passi.length}`,
      h('div', { class: 'pila' }, h('h2', {}, 'Sto cercando il posto di ogni pezzo'),
        h('p', { class: 'piano' }, 'Puoi lasciarmi lavorare e tornare fra poco.')),
      () => h('ol', { class: 'passi-lavoro' }, elenco.map((t, i) => h('li', { class: i === elenco.length - 1 ? 'ora' : '' },
        i === elenco.length - 1 ? h('i', { class: 'punto' }) : icona('fatto'), h('span', {}, t)))),
      () => h('footer', {}, bottone('Ferma', { icona: 'ferma', grande: true, su: () => ctx.post('ferma') })));
  }

  // dopo: com'è andata

  function disegnaEsito(p) {
    const s = p.soluzione, m = p.montaggio;
    const quanti = { sicuri: s.sicuri, probabili: s.probabili, dubbi: s.dubbi, vuote: s.vuote, avanzati: s.avanzati };
    const tutti = s.sicuri + s.probabili + s.dubbi + s.vuote;
    const c = p.claude, controlla = c.stato === 'al lavoro' && c.compito === 'controllo', sa = ctx.stato?.claude;
    const titolo = s.vuote || s.avanzati ? 'Quasi tutto al suo posto' : s.dubbi > tutti * 0.2 ? 'Risolto, ma con molti dubbi' : 'Ogni pezzo ha il suo posto';
    riempi(`esito|${s.versione}|${JSON.stringify(quanti)}|${controlla}|${c.stato}|${sa?.trovato}${sa?.accesso}|${m.fatti}|${s.figura_riconosciuta}`,
      h('div', { class: 'pila' }, h('h2', {}, titolo), h('p', { class: 'piano' }, `${conta(tutti)} caselle, ${s.righe} righe per ${s.colonne} colonne.`)),
      s.figura_riconosciuta === false && h('p', { class: 'nota forse' }, icona('attenzione'),
        h('span', {}, 'La figura non combacia coi pezzi: ho guardato quasi solo gli incastri. Controlla i suoi angoli e risolvi di nuovo.')),
      () => h('div', { class: 'esito' },
        h('div', { class: 'striscia', 'aria-hidden': 'true' }, GRUPPI.slice(0, 4).filter((g) => quanti[g.id]).map((g) => h('i', { class: g.id, style: { 'flex-grow': quanti[g.id] } }))),
        GRUPPI.filter((g) => quanti[g.id] || g.id === 'dubbi').map((g) => h('div', { class: `gruppo ${g.id}` },
          h('button', { type: 'button', disabled: !quanti[g.id], title: 'Guardali uno a uno', onclick: () => percorri(g.id), 'data-fuoco': g.id },
            h('strong', { class: 'cifre' }, conta(quanti[g.id])), h('span', {}, quanti[g.id] === 1 ? g.uno : g.molti), quanti[g.id] ? icona('destra') : null),
          h('p', { class: 'minuto piano' }, g.id === 'dubbi' && !quanti.dubbi ? 'Nessun pezzo da ricontrollare.'
            : g.id === 'vuote' && quanti.avanzati ? 'Il pezzo giusto può essere fra gli avanzati.' : g.testo),
          g.id === 'dubbi' && quanti.dubbi > 0 && claudeSuiDubbi(controlla, c, sa)))),
      () => h('div', { class: 'fila altre' },
        h('a', { class: 'bottone quieto', href: `${ctx.base}/mappa.pdf`, download: '', onclick: preparaGuida }, icona('stampa'), 'Stampa la guida'),
        bottone('Risolvi di nuovo', { icona: 'riprova', quieto: true, su: diNuovo })),
      () => h('footer', {}, bottone(m.fatti ? 'Continua a montare' : 'Comincia a montare', { icona: 'indica', forte: true, grande: true, su: () => ctx.vai('montaggio') }),
        m.fatti ? h('p', { class: 'minuto piano' }, `${conta(m.fatti)} di ${conta(m.totale)} già al loro posto.`) : null));
  }

  const vivo = h('span', {}, 'Claude li sta guardando');
  function claudeSuiDubbi(controlla, c, sa) {
    if (controlla) return h('p', { class: 'claude-lavora' }, icona('claude'), vivo, bottone('Ferma', { quieto: true, su: () => ctx.post('claude/ferma') }));
    if (!claudePronto()) return h('p', { class: 'minuto piano' }, 'Con Claude collegato li controlla lui. ', h('button', { type: 'button', class: 'rimando', onclick: () => ctx.chiedi() }, 'Come si collega'));
    return bottone('Falli controllare a Claude', { icona: 'claude', disabled: c.stato !== 'fermo', su: () => ctx.post('claude', { compito: 'controllo' }) });
  }

  /** Il server ci mette qualche secondo a disegnarla e il browser intanto tace: lo dice il bottone, che non ne chiede due. */
  function preparaGuida(e) {
    const a = e.currentTarget;
    if (a.getAttribute('aria-busy')) return e.preventDefault();
    a.setAttribute('aria-busy', 'true');
    a.lastChild.textContent = 'Preparo la guida…';
    setTimeout(() => {
      a.removeAttribute('aria-busy');
      a.lastChild.textContent = 'Stampa la guida';
    }, 8000);
  }

  async function diNuovo() {
    const si = await conferma({ titolo: 'Risolvere di nuovo?', si: 'Risolvi di nuovo',
      testo: ctx.puzzle.montaggio.fatti ? 'Rifaccio tutti i conti da capo. I pezzi che hai già messo restano dove sono.' : 'Rifaccio tutti i conti da capo: ci vuole circa un minuto.' });
    if (si) await risolvi();
  }

  // un pezzo solo

  function disegnaPezzo(p) {
    const { casella } = scelta, c = casella != null ? scena.caselle[casella] : null, n = c ? c.n : scelta.n;
    const g = giro && giro.nome && GRUPPI.find((x) => x.id === giro.nome);
    const intestazione = giro ? `${giro.titolo || maiuscola(g?.uno || 'pezzo')} ${conta(giro.i + 1)} di ${conta(giro.voci.length)}` : 'Questo pezzo';
    const messo = casella != null && p.montaggio.messi.includes(casella);
    riempi(`pezzo|${versione}|${casella}|${n}|${giro?.nome}|${giro?.i}|${pensa}|${messo}|${novita?.prima}`,
      () => h('header', { class: 'fila larga' }, h('h2', {}, intestazione), h('div', { class: 'fila' },
        giro && giro.voci.length > 1 && bottone('Precedente', { solo: true, icona: 'sinistra', 'data-fuoco': 'prima', su: () => vaiA(-1) }),
        giro && giro.voci.length > 1 && bottone('Successivo', { solo: true, icona: 'destra', 'data-fuoco': 'dopo', su: () => vaiA(1) }),
        bottone('Chiudi', { solo: true, icona: 'chiudi', 'data-fuoco': 'chiudi', su: () => chiudi() }))),
      () => h('div', { class: 'cartoncino' }, ritratto.e,
        h('div', { class: 'dove' }, n ? h('strong', { class: 'cifra' }, String(n)) : h('strong', { class: 'cifra manca' }, 'vuoto'),
          casella != null ? h('p', {}, `riga ${riga(casella, scena.colonne)}`, h('br'), `colonna ${colonna(casella, scena.colonne)}`) : h('p', {}, 'senza posto'))),
      () => (pensa ? h('p', { class: 'nota' }, icona('riprova'), h('span', {}, `Tolgo il ${n} e cerco chi va al suo posto. Qualche secondo.`)) : giudizio(c, n, messo)),
      !pensa && novita && (() => h('p', { class: 'minuto piano' }, cheCambia(n))),
      n && casella != null && !messo && (() => h('div', { class: 'fila' },
        bottone(pensa ? 'Ricalcolo' : 'Non è lui', { icona: 'vietato', disabled: pensa, title: 'Toglie questo pezzo da qui e cerca quello giusto', 'data-fuoco': 'non', su: () => nonELui(casella) }),
        claudePronto() && bottone('Chiedi a Claude', { icona: 'claude', disabled: pensa || p.claude.stato !== 'fermo', su: () => ctx.chiedi(`Guarda il pezzo ${n}, ${posto(casella, scena.colonne)}: è davvero il suo posto?`) }))),
      n && casella == null && (() => h('div', { class: 'fila' }, bottone('Chiedi a Claude dove va', { icona: 'claude', su: () => ctx.chiedi(`Il pezzo ${n} è avanzato: riesci a trovargli un posto?`) }))),
      n && tavolo && (() => sulTavolo(n, c)),
      () => h('footer', {}, bottone(p.montaggio.fatti ? 'Continua a montare' : 'Comincia a montare', { icona: 'indica', forte: true, grande: true, su: () => ctx.vai('montaggio') })));
    const chi = n ? `${n}|${c?.g}` : `vuota ${casella}|${versione}`;
    if (ultimoRitratto === chi) return;
    ultimoRitratto = chi;
    if (n) ritratto.mostra(ctx.pezzo(n), c?.g ?? 0);
    else ritagliaStrato(scena, ctx.strato('figura', scena).url, c.p).then((u) => ultimoRitratto === chi && ritratto.mostra(u, 0, { fermo: true })).catch(() => {});
  }

  function cheCambia(n) {
    const { prima, altre } = novita;
    const primo = n === prima ? `Ho rifatto i conti: per me il ${prima} resta il migliore.` : n ? `Prima qui c’era il ${prima}.` : `Il ${prima} non è più qui, e un altro che ci stia bene non lo trovo.`;
    const qui = [...altre].map((k) => scena.caselle[k].n).filter(Boolean);
    return [primo, qui.length === 1 ? ' È cambiato anche un altro posto, dove ora va il ' : qui.length > 1 && ` Sono cambiati anche altri ${qui.length} posti, dove ora vanno `,
      qui.slice(0, 6).map((k) => [numeroPezzo(k, () => apri({ casella: scena.caselle.findIndex((c) => c.n === k) }, { porta: true })), ' ']), qui.length > 6 && `e altri ${qui.length - 6}`];
  }

  const claudePronto = () => ctx.stato?.claude?.trovato && ctx.stato.claude.accesso;

  function giudizio(c, n, messo) {
    if (!n) return h('p', { class: 'nota' }, icona('cerca'), h('span', {}, 'Il pezzo che va qui non è fra quelli fotografati. Dalla figura è fatto così: cercalo, poi aggiungi una foto e risolvi di nuovo.'));
    if (!c) return h('p', { class: 'nota' }, icona('domanda'), h('span', {}, 'Non gli trovo un posto. Può essere di un altro puzzle, oppure nella foto è venuto male.'));
    if (messo) return h('p', { class: 'nota bene' }, icona('fatto-cerchio'), h('span', {}, 'L’hai già messo: il suo posto è questo.'));
    const [tono, parola, testo] = FIDUCIA[c.s] || FIDUCIA[1];
    return h('p', { class: `nota ${tono}` }, icona(tono === 'bene' ? 'fatto-cerchio' : 'domanda'), h('span', {}, h('strong', {}, `${parola}. `), testo));
  }

  function sulTavolo(n, c) {
    tavoletta ??= new Tavoletta(tavolo, ctx.strato('tavolo', tavolo).url);
    const q = tavolo.pezzi[n - 1];
    tavoletta.segna(q.c);
    return h('div', { class: 'pila' }, h('p', {}, 'Sul tavolo è ', h('strong', {}, zona(q.c, tavolo)), c?.g != null ? `. ${comeGira(c.g)}.` : '.'), tavoletta.e);
  }

  const maiuscola = (t) => t[0].toUpperCase() + t.slice(1);

  // --- le fasi -----------------------------------------------------------------------------------

  function qualeFase(p) {
    const s = p.soluzione;
    if (s?.stato === 'pronta') return 'risolto';
    if (s?.stato === 'in corso' || p.lavoro?.tipo === 'soluzione') return 'lavoro';
    return 'prima';
  }

  function aggiorna(p) {
    const era = fase;
    fase = qualeFase(p);
    if (fase === 'lavoro') {
      scordaVolo(p);
      if (era !== 'lavoro') passi = [];
      if (era !== 'lavoro') segnaLavoro(p.lavoro);
    }
    messaggio.hidden = fase !== 'prima' || p.raccolta?.stato === 'pronta';
    if (fase === 'risolto') {
      if (!volando) mostra(strumenti);
      mostraPuzzle(p).then(() => {
        if (smontata) return;
        if (!voloVisto(p) || era === 'lavoro') vola();
        else if (!volando) togliPalco();
        ctx.scena('tavolo').then((t) => {
          tavolo = t;
          if (scelta) disegnaPannello(ctx.puzzle);
        }, () => {});
      }).catch(guaio);
      if (scena) disegnaPannello(p);
      else riempi('carico|', h('p', { class: 'piano' }, 'Un momento…'));
      return;
    }
    interrompi();
    chiudi(false);
    const pronta = p.raccolta?.stato === 'pronta';
    mostra(fase === 'lavoro' ? lavoro : pronta ? quieta : null);
    if (pronta) {
      scrivi(quieta.lastChild, plurale(p.raccolta.pezzi, 'pezzo', 'pezzi'));
      if (mappa) {
        mappa.distruggi();
        quadro.querySelector('.mappa')?.remove();
        mappa = scena = versione = null;
      }
      preparaPalco().then(() => palco?.mostra(fase === 'lavoro' ? p.lavoro?.quota ?? 0 : null)).catch(guaio);
    } else {
      togliPalco();
      disegnaMessaggio(p);
    }
    disegnaPannello(p);
  }

  /** Al centro della scena, quando il tavolo ancora non c'è: una cosa da fare, la prossima. */
  function disegnaMessaggio(p) {
    const caso = !p.figura ? ['immagine', 'Manca la figura del puzzle', 'Basta una foto della scatola.', 'Aggiungi la figura', 'figura']
      : !p.foto.length ? ['fotocamera', 'Mancano le foto dei pezzi', 'Spargi i pezzi sul tavolo col disegno in su e fotografali dall’alto.', 'Fotografa i pezzi', 'foto']
        : p.raccolta?.stato === 'errore' ? ['attenzione', 'Le foto non si sono unite', 'Dalle foto capisco quali sono i pezzi e dove stanno: sistemale e il puzzle si potrà risolvere.', 'Vai alle foto', 'foto']
          : p.raccolta?.stato === 'fermato' ? ['immagini', 'Le foto sono ancora da unire', 'Mi ero fermato: si riprende dalla pagina delle foto.', 'Vai alle foto', 'foto']
            : ['immagini', 'Sto mettendo insieme le foto del tavolo', 'Il puzzle si potrà risolvere appena ho finito.'];
    const [segno, titolo, testo, azione, fase_] = caso;
    cambia(messaggio, icona(segno), h('h2', {}, titolo), h('p', {}, testo),
      azione && bottone(azione, { forte: true, grande: true, icona: fase_ === 'foto' ? 'fotocamera' : 'immagine', su: () => ctx.vai(fase_) }));
  }

  function segnaLavoro(l) {
    if (!l || l.tipo !== 'soluzione') return;
    scrivi(passo, l.testo);
    barra.quota(l.quota);
    scrivi(percento, `${Math.round(l.quota * 100)}%`);
    if (fase !== 'lavoro') return;
    if (passi.at(-1) !== l.testo) {
      passi.push(l.testo);
      disegnaLavoro();
    }
    palco?.mostra(l.quota);
  }

  ctx.su('lavoro', (e) => segnaLavoro(e.lavoro));
  ctx.su('claude', (e) => {
    if (e.evento === 'azione' && e.testo) scrivi(vivo, e.testo);
  });
  ctx.su('evidenzia', async (e) => {
    if (fase !== 'risolto' || !scena) return;
    const voci = e.pezzi.map((n) => {
      const casella = scena.caselle.findIndex((c) => c.n === n);
      return casella >= 0 ? { casella } : { n };
    }).filter((v) => v.casella != null || tavolo?.pezzi[v.n - 1]);
    if (!voci.length) return;
    giro = voci.length > 1 ? { nome: 'scelti', titolo: 'Pezzo', voci, i: 0 } : null;
    velo();
    apri(voci[0], { porta: true });
  });

  function tasto(e) {
    if (volando) {
      if (['Escape', 'Enter', ' '].includes(e.key)) {
        salta();
        e.preventDefault();
      }
      return;
    }
    if (e.target.closest?.('input, textarea, dialog, .mappa, .pannello-claude') || e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === 'Escape' && scelta) chiudi();
    else if (giro && e.key === 'ArrowRight') vaiA(1);
    else if (giro && e.key === 'ArrowLeft') vaiA(-1);
    else return;
    e.preventDefault();
  }
  addEventListener('keydown', tasto);
  sfuma(0);

  return {
    aggiorna,
    smonta() {
      smontata = true;
      volando = null;
      cancelAnimationFrame(giroBuio);
      removeEventListener('keydown', tasto);
      togliPalco();
      mappa?.distruggi();
    },
  };
}

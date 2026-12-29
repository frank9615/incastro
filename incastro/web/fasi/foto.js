// Le foto dei pezzi: come farle, che cosa ci ha trovato l'app e, alla fine, il tavolo intero coi numeri. A destra
// l'elenco, a sinistra quello che si è scelto; finché nessuno sceglie decide l'app: la foto appena letta, poi il tavolo.

import { avanzamento, avviso, bottone, cambia, conferma, conta, guaio, h, icona, plurale, scrivi } from '../nucleo.js';
import { immagini, scegli, zona } from '../file.js';
import { Mappa } from '../mappa.js';
import { aPenna } from '../sagome.js';
import { coda } from './arrivi.js';
import { consigli } from './consigli.js';
import { zona as parteDi } from './pezzo.js';

const PER_FOTO = 85;            // pezzi nuovi che porta una foto, con un terzo in comune con quella accanto
const RITMO = 2600;             // ms: ogni quanto cambia la foto mentre si aspetta
const STRETTA = matchMedia('(max-width: 860px)');
const CALMA = matchMedia('(prefers-reduced-motion: reduce)');

/** Che cosa dire dei pezzi venuti male, e che cosa farci. */
const RILIEVI = {
  tagliato: { uno: 'tagliato dal bordo', molti: 'tagliati dal bordo', fare: 'In nessuna foto si vede intero: scattane una con lui al centro.',
    farli: 'In nessuna foto si vedono interi: scattane una con loro al centro.' },
  attaccato: { uno: 'ne toccava un altro', molti: 'si toccavano', fare: 'L’ho staccato io: guarda se il contorno è giusto.',
    farli: 'Li ho staccati io: guarda se i contorni sono giusti.' },
  grande: { uno: 'troppo grande', molti: 'troppo grandi', fare: 'Forse sono due pezzi uniti: staccali e rifai la foto.',
    farli: 'Forse sono pezzi uniti a due a due: staccali e rifai la foto.' },
  piccolo: { uno: 'troppo piccolo', molti: 'troppo piccoli', fare: 'Forse non è un pezzo, solo un’ombra o una briciola.',
    farli: 'Forse non sono pezzi, solo ombre o briciole.' },
};
const ORDINALI = ['primo', 'secondo', 'terzo', 'quarto', 'quinto', 'sesto', 'settimo', 'ottavo', 'nono', 'decimo'];

/** I gruppi di foto che non si toccano stanno uno accanto all'altro, coi numeri di seguito: si riconoscono dallo
 *  spazio che li separa, sempre uguale. Restituisce [{ da, a }] in numeri di pezzo. */
export function gruppi({ pezzi, casella }, quanti) {
  if (quanti < 2 || !pezzi.length) return [];
  const xs = pezzi.map(({ p }) => p.filter((_, i) => i % 2 === 0)), dopo = [];
  for (let i = pezzi.length - 1, m = Infinity; i >= 0; i--) dopo[i] = m = Math.min(m, ...xs[i]);
  const fuori = [];
  let prima = -Infinity, da = 0;
  xs.forEach((x, i) => {
    prima = Math.max(prima, ...x);
    const vuoto = i + 1 < xs.length ? (dopo[i + 1] - prima) / casella : 3.3;
    if (Math.abs(vuoto - 3.3) > 0.3) return;
    fuori.push({ da: pezzi[da].n, a: pezzi[i].n });
    da = i + 1;
  });
  return fuori.length > 1 ? fuori : [];
}

export function monta(radice, ctx) {
  const arrivi = coda(ctx.puzzle.id);
  let p = ctx.puzzle, foto = [];
  let scelta = null;            // 'tavolo' o l'id di una foto; null: decide l'app
  let seguita = null;           // la foto che si guarda da sola mentre si aspetta
  let aperta = null;            // quello che c'è in scena: { chiave, tela, mappa, dati, ... }
  let luce = null;              // i pezzi in evidenza sul tavolo: { ids, testo, i }
  let pezzo = null;             // il numero del pezzo aperto
  let divisi = { versione: 0, gruppi: [] };       // i gruppi separati di questo tavolo
  let meta = null;              // il gruppo da inquadrare appena il tavolo è aperto
  let smontata = false;
  const arrivate = new Map();   // foto appena salite che il puzzle non ha ancora
  const viste = new Set(), contorni = new Map();

  const eFoto = (id) => foto.some((f) => f.id === id);
  const tavolo = () => !!p.raccolta?.versione && foto.length > 0;
  const inAnalisi = (f) => f.stato === 'attesa' || f.stato === 'analisi';
  const numeroDi = (f) => foto.indexOf(f) + 1;

  // --- scena --------------------------------------------------------------------------------------

  const visore = h('div', { class: 'visore' });
  const prima = h('div', { class: 'prima', hidden: true });
  const barraArrivo = avanzamento();
  const arrivo = h('div', { class: 'al-centro', hidden: true }, h('h2', {}, 'Carico le foto'), barraArrivo,
    h('p', {}, 'Appena arriva la prima la guardo.'));
  const guida = h('div', { class: 'guida attrezzi scuro', role: 'status', hidden: true });
  const scheda = h('section', { class: 'scheda', 'aria-label': 'Il pezzo scelto', hidden: true });
  const cala = h('p', { class: 'cala', hidden: true }, 'Lasciale qui: le aggiungo alle altre');

  const cerca = h('input', { type: 'text', class: 'riga', inputmode: 'numeric', autocomplete: 'off', maxlength: '5',
    placeholder: 'numero', 'aria-label': 'Numero del pezzo da cercare' });
  const barraTavolo = h('div', { class: 'consolle' },
    h('form', { class: 'cerca', onsubmit: trova }, h('span', {}, 'Cerca un pezzo'), cerca,
      h('button', { type: 'submit', class: 'bottone tondo', 'aria-label': 'Cerca', title: 'Cerca' }, icona('cerca'))),
    h('div', { class: 'fila' }, zoom()));
  const scarica = h('a', { class: 'bottone', download: '', onclick: (e) => {
    if (p.raccolta.stato === 'pronta') avviso('Preparo l’immagine intera: la prima volta ci mette qualche secondo.');
    else {
      e.preventDefault();
      avviso('Sto rifacendo il tavolo: l’immagine si scarica appena ho finito.');
    }
  } }, icona('scarica'), h('span', {}));
  barraTavolo.lastChild.append(scarica);

  const quale = h('span', { class: 'quale cifre' });
  const verso = (di) => () => sceglie(foto[(foto.findIndex((f) => f.id === aperta?.foto) + di + foto.length) % foto.length].id);
  const cestino = bottone('Elimina', { icona: 'cestino', su: () => elimina(foto.find((f) => f.id === aperta?.foto)) });
  const altavolo = bottone('Tutto il tavolo', { icona: 'griglia', su: () => sceglie('tavolo') });
  const giri = h('div', { class: 'fila giri' }, bottone('Foto precedente', { icona: 'sinistra', solo: true, su: verso(-1) }), quale,
    bottone('Foto seguente', { icona: 'destra', solo: true, su: verso(1) }));
  const barraFoto = h('div', { class: 'consolle' }, giri, h('div', { class: 'fila' }, zoom(), cestino, altavolo));

  function zoom() {
    const m = (fattore) => () => aperta?.mappa?.avvicina(fattore);
    return h('div', { class: 'fila zoom' }, bottone('Allontana', { icona: 'meno', solo: true, su: m(1 / 1.6) }),
      bottone('Avvicina', { icona: 'piu', solo: true, su: m(1.6) }),
      bottone('Vedi tutto', { icona: 'tutto', solo: true, su: () => aperta?.mappa?.inquadra({ tutto: true }) }));
  }

  const scena = h('section', { class: 'scena scuro', 'aria-label': 'Le foto', onkeydown: (e) => e.key === 'Escape' && spegni() },
    h('div', { class: 'quadro' }, visore, prima, arrivo, guida, scheda, cala), barraTavolo, barraFoto);

  // --- pannello -----------------------------------------------------------------------------------

  const telefono = (altri) => bottone('Dal telefono', { icona: 'telefono', su: () => ctx.telefono(), ...altri });
  const computer = (altri) => bottone('Dal computer', { icona: 'immagini', su: scegliFoto, ...altri });

  const vuoto = h('section', { class: 'vuoto' }, h('h2', {}, 'Aggiungi le foto'),
    telefono({ forte: true, grande: true }),
    h('p', { class: 'piano' }, 'Il modo più comodo: inquadri un codice, scatti, e le foto arrivano qui da sole.'),
    computer({ grande: true }),
    h('p', { class: 'piano' }, 'Ne puoi scegliere anche trenta insieme, o trascinarle qui.'));

  const passo = h('b', { role: 'status' }), percento = h('span', { class: 'cifre piano' }), barra = avanzamento();
  const lavoro = h('section', { class: 'lavoro', hidden: true }, h('div', { class: 'fila larga' }, passo, percento), barra);
  const guasti = h('section', { class: 'pila guasti', role: 'status', hidden: true });

  const regola = h('section', { class: 'regola', hidden: true }, h('h2', {}, 'Da adesso non spostare i pezzi'),
    h('p', {}, 'Ognuno ha il suo numero, che vale finché resta dov’è. Si muove solo per andare nel puzzle.'),
    h('p', { class: 'minuto piano' }, 'Se qualcuno si sposta lo stesso, nel Montaggio lo fotografi e ti dico che pezzo è.'));
  const rilievi = h('section', { class: 'rilievi', hidden: true });
  const separati = h('section', { class: 'separati', hidden: true });

  const elenco = h('ul', { class: 'provini' });
  const lista = h('section', { class: 'lista', hidden: true },
    h('h2', { class: 'solo-voce' }, 'Le foto'), h('div', { class: 'campi' }, telefono(), computer()), elenco);

  const conto = h('p', { class: 'conto' }), dettaglio = h('p', { class: 'minuto' }), avanti = h('div', { class: 'pila' });
  const pannello = h('aside', { class: 'pannello', 'aria-label': 'Foto e pezzi' }, vuoto, lavoro, guasti, regola, separati, rilievi, lista,
    h('footer', {}, h('div', {}, conto, dettaglio), avanti));
  const banco = h('div', { class: 'banco' }, scena, pannello);
  radice.append(banco);

  // --- aggiungere e togliere ----------------------------------------------------------------------

  /** Che cosa si perde a cambiare le foto adesso; '' se niente. */
  function daCapo() {
    const n = p.montaggio.fatti;
    if (n) {
      return `Hai già messo ${plurale(n, 'pezzo', 'pezzi')}. Se cambi le foto i pezzi prendono numeri nuovi `
        + 'e il montaggio riparte da capo.';
    }
    return p.soluzione?.stato === 'pronta'
      ? 'Il puzzle è già risolto: con altre foto i pezzi prendono numeri nuovi e va risolto da capo.' : '';
  }

  const chiedi = (testo) => conferma({ titolo: 'Aggiungo queste foto?', si: 'Aggiungi e ricomincia', no: 'Lascia com’è', pericolo: true,
    testo: `${testo} Se qualche pezzo si è solo spostato non serve: nel Montaggio c’è «Che pezzo è?».` });

  async function aggiungi(file, quanti = file.length) {
    if (!file.length) {
      avviso(quanti ? 'Qui non ci sono foto. Vanno bene JPEG, PNG e HEIC.' : 'Non ho ricevuto nessun file.', { male: true });
      return;
    }
    const perdi = daCapo();
    if (perdi) {
      if (!await chiedi(perdi)) return;
      arrivi.conferma = true;
    }
    const saltate = arrivi.aggiungi(file, new Set(foto.map((f) => f.id))), altri = quanti - file.length;
    const frasi = [altri && `${plurale(altri, 'file non è una foto', 'file non sono foto')}`,
      saltate && `${plurale(saltate, 'foto c’era', 'foto c’erano')} già`].filter(Boolean);
    if (frasi.length) avviso(`${frasi.join(' e ')}: ${altri + saltate === 1 ? 'l’ho lasciata' : 'le ho lasciate'} fuori.`);
  }

  async function scegliFoto() {
    const file = await scegli({ tante: true });
    if (file.length) await aggiungi(file);
  }

  async function elimina(f) {
    if (!f) return;
    // a montaggio iniziato chiede il server, che sa che cosa si perde
    if (!p.montaggio.fatti && !await conferma({ titolo: 'Elimino questa foto?', si: 'Elimina', no: 'Tienila', pericolo: true,
      testo: daCapo() || 'I pezzi che si vedono solo qui spariscono, e gli altri cambiano numero.' })) return;
    try {
      await ctx.del(`foto/${f.id}`);
    } catch (e) {
      if (!e.conferma) throw e;
      if (!await conferma({ titolo: 'Elimino questa foto?', si: 'Elimina e ricomincia', no: 'Tienila', pericolo: true,
        testo: e.message })) return;
      await ctx.del(`foto/${f.id}?conferma=1`);
    }
    arrivate.delete(f.id);
    contorni.delete(f.id);
    if (scelta === f.id) scelta = null;
    disegna();
  }

  const togliZona = zona(banco, { su: aggiungi, sopra: (si) => { cala.hidden = !si; } });
  const incolla = (e) => {
    const file = immagini(e.clipboardData?.files || []);
    if (!file.length || document.querySelector('dialog[open]')) return;
    e.preventDefault();
    aggiungi(file);
  };
  addEventListener('paste', incolla);

  arrivi.chiedi = chiedi;
  arrivi.novita = (nuova) => {
    if (nuova) arrivate.set(nuova.id, nuova);
    disegna();
  };

  // --- che cosa guardare --------------------------------------------------------------------------

  function sceglie(quale) {
    scelta = quale;
    if (quale !== 'tavolo') spegni(false);
    disegna();
  }

  /** Mentre si aspetta: prima le foto appena lette, poi si ripassano tutte; se nessuna è pronta, quella in esame. */
  function segue() {
    const pronte = foto.filter((f) => f.stato === 'pronta'), nuova = pronte.find((f) => !viste.has(f.id));
    if (nuova) return nuova.id;
    if (!pronte.length) return foto.find((f) => f.stato === 'analisi')?.id ?? foto.find((f) => f.id === seguita)?.id ?? foto[0]?.id;
    if (CALMA.matches || !p.lavoro) return eFoto(seguita) ? seguita : pronte[0].id;
    return pronte[(pronte.findIndex((f) => f.id === seguita) + 1) % pronte.length].id;
  }

  const giro = setInterval(() => {
    if (document.hidden || !foto.length || scelta || tavolo() || aperta?.toccata) return;
    seguita = segue();
    disegna();
  }, RITMO);

  function chiInScena() {
    if (!foto.length) return arrivi.attive.length ? 'arrivo' : 'consigli';
    if (eFoto(scelta)) return scelta;
    if (tavolo()) return 'tavolo';
    if (!eFoto(seguita)) seguita = segue();
    return seguita;
  }

  function mostra() {
    const chi = chiInScena(), chiave = chi === 'tavolo' ? `tavolo ${p.raccolta.versione}` : chi;
    prima.hidden = chi !== 'consigli';
    arrivo.hidden = chi !== 'arrivo';
    barraArrivo.quota(arrivi.quota);
    barraTavolo.hidden = chi !== 'tavolo';
    barraFoto.hidden = !eFoto(chi);
    scrivi(quale, `Foto ${foto.findIndex((f) => f.id === chi) + 1} di ${foto.length}`);
    altavolo.hidden = !tavolo();
    giri.classList.toggle('sola', foto.length < 2);
    if (chi === 'consigli') preparaConsigli();
    if (chi === 'consigli' || chi === 'arrivo') {
      sgombra();
      aperta = null;
    } else if (aperta?.chiave !== chiave) {
      const questa = aperta = { chiave, foto: chi === 'tavolo' ? null : chi };
      pezzo = null;
      (chi === 'tavolo' ? apriTavolo(questa) : apriFoto(questa)).catch((e) => {
        if (smontata || aperta !== questa) return;
        aperta = null;          // si riprova al prossimo cambiamento
        if (e.stato) guaio(e);
      });
    } else if (aperta.foto && aperta.mappa) vesti(aperta);
    disegnaGuida();
    disegnaScheda();
  }

  function preparaConsigli() {
    const f = p.figura, chiave = f ? JSON.stringify([f.url, f.angoli]) : 'senza';
    if (prima.dataset.figura === chiave) return;
    prima.dataset.figura = chiave;
    const lato = (i) => Math.hypot(...[0, 1].map((k) => f.angoli[i][k] - f.angoli[(i + 1) % 4][k]));
    cambia(prima, consigli(f && { href: `${ctx.base}/anteprima.jpg?v=${p.aggiornato}`,
      larghezza: lato(0) + lato(2), altezza: lato(1) + lato(3) }));
  }

  function sgombra(tranne = null) {
    for (const t of [...visore.children]) {
      if (t === tranne || t.dataset.via) continue;
      t.dataset.via = 'si';
      t.classList.remove('viva');
      setTimeout(() => {
        t.mappa?.distruggi();
        t.remove();
      }, tranne && !CALMA.matches ? 320 : 0);
    }
  }

  /** Mette in scena una mappa nuova sopra a quella di prima, che sfuma via. */
  function inScena(questa, opzioni) {
    const tela = h('div', { class: 'tela' });
    visore.append(tela);
    const mappa = tela.mappa = new Mappa(tela, opzioni);
    Object.assign(questa, { tela, mappa });
    mappa.bordi(margini());
    requestAnimationFrame(() => requestAnimationFrame(() => {
      tela.classList.add('viva');
      if (aperta === questa) sgombra(tela);
    }));
    return mappa;
  }

  /** Quanto della scena è coperto: la scheda di un pezzo e, sopra, la frase. */
  function margini() {
    const m = 14, tutti = { sopra: m, destra: m, sotto: m, sinistra: m };
    if (scheda.hidden) return { ...tutti, sopra: guida.hidden ? m : 62 };
    return STRETTA.matches ? { ...tutti, sopra: scheda.offsetHeight + 20 } : { ...tutti, sinistra: 280 };
  }
  const riordina = () => aperta?.mappa?.bordi(margini());
  STRETTA.addEventListener('change', riordina);

  // --- una foto -----------------------------------------------------------------------------------

  async function apriFoto(questa) {
    const f = foto.find((x) => x.id === questa.foto), mini = new Image();
    mini.src = f.mini;
    await mini.decode().catch(() => {});
    if (smontata || aperta !== questa) return;
    const { larghezza, altezza } = f;
    const mappa = inScena(questa, { larghezza, altezza, massimo: 3,
      etichetta: `Foto ${numeroDi(f)}. Frecce per spostarsi, più e meno per ingrandire, zero per vederla tutta.`,
      strati: [{ id: 'foto', url: () => (questa.piena ? f.url : f.mini), livelli: 1, tessera: Math.max(larghezza, altezza) }] });
    questa.scansione = h('div', { class: 'scansione', hidden: true }, h('i'));
    questa.tela.append(questa.scansione);
    questa.larga = mappa.vista.scala;
    mappa.su('vista', () => {
      const [x0, y0] = mappa.schermo(0, 0), [x1, y1] = mappa.schermo(larghezza, altezza);
      Object.assign(questa.scansione.style, { left: `${x0}px`, top: `${y0}px`, width: `${x1 - x0}px`, height: `${y1 - y0}px` });
      // ingrandendo serve la foto vera
      if (mappa.vista.scala > 1.5 * Math.min(mappa.vista.larghezza / larghezza, mappa.vista.altezza / altezza)) intera(questa);
    });
    // chi la sposta o la ingrandisce la sta guardando: non gliela si cambia sotto
    for (const tipo of ['pointerdown', 'wheel', 'keydown']) {
      questa.tela.addEventListener(tipo, () => { questa.toccata = true; }, { passive: true });
    }
    if (scelta === f.id) setTimeout(intera, 400, questa);
    vesti(questa);
  }

  function intera(questa) {
    if (questa.piena || smontata || aperta !== questa) return;
    questa.piena = true;
    const f = foto.find((x) => x.id === questa.foto);
    if (f) questa.mappa.aggiorna({ id: 'foto', url: () => f.url });
  }

  /** I contorni trovati, appena ci sono; prima, la riga gialla che passa. */
  async function vesti(questa) {
    const f = foto.find((x) => x.id === questa.foto);
    if (!f) return;
    questa.scansione.hidden = !inAnalisi(f);
    if (scelta === f.id) intera(questa);
    if (f.stato !== 'pronta' || questa.vestita) return;
    questa.vestita = true;
    try {
      if (!contorni.has(f.id)) contorni.set(f.id, await ctx.get(`foto/${f.id}.json`));
    } catch {
      questa.vestita = false;
      return;
    }
    viste.add(f.id);
    if (smontata || aperta !== questa) return;
    const { pezzi } = contorni.get(f.id);
    questa.mappa.forme(pezzi.map((q, i) => ({ id: i, p: q.p, c: centro(q.p), testo: '', tagliato: q.tagliato, attaccato: q.attaccato })));
    questa.mappa.aspetto((q) => (q.tagliato ? { bordo: 'rgb(255 255 255 / 0.4)', spessore: 1, riempi: 'rgb(18 24 27 / 0.55)' }
      : q.attaccato ? { bordo: '#ff9d6b', spessore: 2.5, sopra: true } : { bordo: '#fff', spessore: 1.75 }));
    questa.conti = { presi: pezzi.filter((q) => !q.tagliato).length, tagliati: pezzi.filter((q) => q.tagliato).length,
      attaccati: pezzi.filter((q) => q.attaccato && !q.tagliato).length };
    disegnaGuida();
  }

  const centro = (q) => [0, 1].map((k) => {
    const v = q.filter((_, i) => i % 2 === k);
    return (Math.min(...v) + Math.max(...v)) / 2;
  });

  // --- il tavolo unito ----------------------------------------------------------------------------

  async function apriTavolo(questa) {
    const dati = await ctx.scena('tavolo');
    if (smontata || aperta !== questa) return;
    Object.assign(questa, { dati, perNumero: new Map(dati.pezzi.map((q) => [q.n, q])) });
    divisi = { versione: p.raccolta.versione, gruppi: gruppi(dati, p.raccolta.gruppi) };
    const mappa = inScena(questa, { larghezza: dati.larghezza, altezza: dati.altezza, strati: [ctx.strato('tavolo', dati)],
      etichetta: 'Il tavolo intero, coi numeri dei pezzi. Frecce per spostarsi, più e meno per ingrandire, zero per vederlo tutto, '
        + 'invio per aprire il pezzo al centro.' });
    mappa.forme(dati.pezzi.map(({ n, p: sagoma, c }) => ({ id: n, p: sagoma, c, testo: String(n) })));
    mappa.aspetto((q) => (q.id === pezzo ? { bordo: '#ffcf1a', spessore: 4, sopra: true }
      : luce?.insieme.has(q.id) ? { bordo: '#ffcf1a', spessore: 2.5, sopra: true } : { bordo: 'rgb(255 255 255 / 0.4)', spessore: 1 }));
    mappa.su('tocca', ({ id }) => (id == null ? spegni() : apriPezzo(id)));
    if (luce) illumina();
    else inquadraGruppo();
    disegna();
  }

  function inquadraGruppo() {
    if (!meta || !aperta?.dati) return;
    aperta.mappa.inquadra({ ids: Array.from({ length: meta.a - meta.da + 1 }, (_, i) => meta.da + i), margine: 0.4 });
    meta = null;
  }

  /** Accende questi pezzi sul tavolo e spegne gli altri. */
  function evidenzia(ids, testo) {
    if (!tavolo()) {
      avviso('I pezzi si vedono qui appena ho unito le foto.');
      return;
    }
    luce = { ids, insieme: new Set(ids), testo, i: -1 };
    pezzo = null;
    scelta = 'tavolo';
    disegna();
    if (aperta?.dati) illumina();
  }

  function illumina() {
    const ids = luce.ids.filter((n) => aperta.perNumero.has(n));
    if (!ids.length) {
      togliLuce();
      disegnaGuida();
      return;
    }
    aperta.mappa.velo(luce.insieme);
    disegnaGuida();
    if (ids.length === 1) apriPezzo(ids[0], true);
    else {
      riordina();
      aperta.mappa.inquadra({ ids, margine: 0.8 });
      aperta.mappa.ridisegna();
    }
  }

  function passaA(di) {
    luce.i = (luce.i + di + luce.ids.length) % luce.ids.length;
    apriPezzo(luce.ids[luce.i], true);
  }

  function apriPezzo(n, porta = false) {
    if (!aperta?.perNumero?.has(n)) return;
    pezzo = n;
    if (luce && !luce.insieme.has(n)) togliLuce();
    else if (luce) luce.i = luce.ids.indexOf(n);
    disegnaGuida();
    disegnaScheda();
    riordina();
    aperta.mappa.ridisegna();
    if (porta) aperta.mappa.inquadra({ ids: [n], margine: 2.4 });
  }

  function togliLuce() {
    luce = null;
    aperta?.mappa?.velo(null);
  }

  /** Chiude il pezzo aperto e spegne i pezzi in evidenza. */
  function spegni(ridisegna = true) {
    if (pezzo == null && !luce) return;
    pezzo = null;
    togliLuce();
    if (!ridisegna) return;
    disegnaGuida();
    disegnaScheda();
    riordina();
    disegnaRilievi();
    aperta?.mappa?.ridisegna();
  }

  function trova(e) {
    e.preventDefault();
    const n = Number(cerca.value.trim()), quanti = aperta?.dati?.pezzi.length;
    if (!cerca.value.trim() || !quanti) return;
    if (aperta.perNumero.has(n)) {
      togliLuce();
      apriPezzo(n, true);
      disegnaRilievi();
      cerca.select();
    } else avviso(`Il pezzo ${cerca.value.trim()} non c’è: i numeri vanno da 1 a ${quanti}.`, { male: true });
  }

  ctx.su('evidenzia', ({ pezzi }) => pezzi.length > 0 && evidenzia(pezzi, pezzi.length === 1 ? `Il pezzo ${pezzi[0]}`
    : pezzi.length < 5 ? `I pezzi ${pezzi.slice(0, -1).join(', ')} e ${pezzi.at(-1)}` : `${pezzi.length} pezzi`));

  // --- la frase in alto e la scheda del pezzo -----------------------------------------------------

  function disegnaGuida() {
    const f = aperta?.foto && foto.find((x) => x.id === aperta.foto), c = aperta?.conti;
    let chiave = '', figli = [];
    if (f && inAnalisi(f)) [chiave, figli] = ['cerco', [icona('cerca'), 'Cerco i pezzi in questa foto']];
    else if (f && c) {
      const voci = [['preso', c.presi, plurale(c.presi, 'pezzo trovato', 'pezzi trovati')],
        ['attaccato', c.attaccati, `${conta(c.attaccati)} ${c.attaccati === 1 ? 'ne tocca un altro' : 'si toccano'}`],
        ['tagliato', c.tagliati, `${conta(c.tagliati)} a metà sul bordo`]];
      chiave = JSON.stringify([f.id, c]);
      figli = voci.filter(([, n], i) => n || !i).map(([classe, , testo]) => h('span', { class: `leggenda ${classe}` }, h('i'), testo));
    } else if (!aperta?.foto && luce) {
      chiave = JSON.stringify([luce.testo, luce.ids]);
      figli = [h('span', {}, luce.testo), luce.ids.length > 1 && [
        bottone('Pezzo precedente', { icona: 'sinistra', solo: true, su: () => passaA(luce.i < 0 ? 0 : -1) }),
        bottone('Pezzo seguente', { icona: 'destra', solo: true, su: () => passaA(1) })],
      bottone('Togli l’evidenza', { icona: 'chiudi', solo: true, su: () => spegni() })];
    }
    const cera = guida.hidden;
    guida.hidden = !chiave;
    if (guida.dataset.chiave !== chiave) {
      guida.dataset.chiave = chiave;
      cambia(guida, figli);
    }
    if (cera !== guida.hidden) riordina();
  }

  /** «nel secondo gruppo, in alto a destra» */
  function dove(q) {
    const g = divisi.gruppi.findIndex((x) => q.n >= x.da && q.n <= x.a);
    if (g < 0) return parteDi(q.c, aperta.dati);
    const x = aperta.dati.pezzi.slice(divisi.gruppi[g].da - 1, divisi.gruppi[g].a).map((y) => y.c[0]);
    const [a, b] = [Math.min(...x), Math.max(...x)];
    return `nel ${ORDINALI[g] || `${g + 1}º`} gruppo, ${parteDi([q.c[0] - a, q.c[1]], { larghezza: b - a, altezza: aperta.dati.altezza })}`;
  }

  function disegnaScheda() {
    const q = pezzo != null && aperta?.perNumero?.get(pezzo);
    const cambiata = scheda.dataset.n !== (q ? aperta.chiave + pezzo : '');
    scheda.hidden = !q;
    if (!cambiata) return;
    scheda.dataset.n = q ? aperta.chiave + pezzo : '';
    if (!q) {
      scheda.replaceChildren();
      return;
    }
    const cifre = aPenna(pezzo, { alto: 40 }), r = q.avviso && RILIEVI[q.avviso.tipo], lungo = String(pezzo).length;
    const penna = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    penna.setAttribute('viewBox', `${-15 * lungo} -25 ${30 * lungo} 56`);
    penna.append(cifre);
    cambia(scheda,
      h('div', { class: 'ritaglio' }, h('img', { src: ctx.pezzo(pezzo, 460), alt: `Il pezzo ${pezzo}`, draggable: 'false',
        onerror: (e) => { e.target.hidden = true; } })),
      h('div', { class: 'detto' }, h('h2', { 'aria-label': `Pezzo ${pezzo}` }, penna),
        h('p', {}, `Sul tavolo è ${dove(q)}.`),
        r && h('p', { class: 'minuto' }, h('b', {}, `${r.uno[0].toUpperCase()}${r.uno.slice(1)}. `), r.fare)),
      bottone('Chiudi', { icona: 'chiudi', solo: true, quieto: true, su: () => spegni() }));
  }

  // --- pannello: avanzamento, guasti, che cosa guardare meglio --------------------------------------

  function disegnaLavoro() {
    const salgono = arrivi.attive.length, l = p.lavoro?.tipo !== 'soluzione' ? p.lavoro : null, guardo = foto.some(inAnalisi);
    const unisco = !l && !guardo && foto.some((f) => f.stato === 'pronta' && f.pezzi) && (!p.raccolta || p.raccolta.stato === 'in corso');
    let testo = '', q = 0;
    if (salgono) [testo, q] = [arrivi.totale === 1 ? 'Carico la foto' : `Carico le foto, ${arrivi.fatte} di ${arrivi.totale}`, arrivi.quota];
    else if (l) [testo, q] = [l.testo, l.quota];
    else if (guardo) testo = 'Guardo le foto';
    else if (unisco) testo = 'Fra un momento unisco le foto';
    lavoro.hidden = !testo;
    scrivi(passo, testo);
    scrivi(percento, testo && (salgono || l) ? `${Math.round(q * 100)}%` : '');
    barra.quota(q);
  }

  function disegnaGuasti() {
    const note = [], r = p.raccolta;
    // quelle non arrivate si raccontano per motivo: se si spegne il server non si ripete dodici volte la stessa frase
    const motivi = new Map();
    for (const v of arrivi.ferme) motivi.set(v.errore, [...(motivi.get(v.errore) || []), v]);
    for (const [motivo, voci] of motivi) {
      const nomi = voci.slice(0, 2).map((v) => v.nome).join(', ') + (voci.length > 2 ? ` e altre ${voci.length - 2}` : '');
      const definitivo = voci.every((v) => v.codice === 415 || v.codice === 413);
      note.push({ chiave: motivo + nomi, testo: motivo, nomi,
        titolo: voci.length === 1 ? 'Una foto non è arrivata' : `${voci.length} foto non sono arrivate`,
        azioni: [!definitivo && bottone('Riprova', { icona: 'riprova', su: () => arrivi.riprova(voci) }),
          bottone(definitivo ? 'Ho capito' : 'Lascia stare', { quieto: true, su: () => arrivi.togli(voci) })] });
    }
    if (r?.stato === 'errore' && r.errore) {
      note.push({ chiave: r.errore, titolo: 'Non sono riuscito a unire le foto', testo: r.errore, azioni: [] });
    } else if (r?.stato === 'fermato') {
      note.push({ chiave: 'fermato', titolo: 'Il lavoro sulle foto è stato fermato', azioni: [],
        testo: 'Riprende quando risolvi il puzzle, o se aggiungi una foto.' });
    }
    const chiave = note.map((n) => n.chiave).join('|');
    guasti.hidden = !note.length;
    if (guasti.dataset.chiave === chiave) return;
    guasti.dataset.chiave = chiave;
    cambia(guasti, note.map((n) => h('div', { class: 'nota male' }, icona('attenzione'), h('div', { class: 'pila' },
      h('b', {}, n.titolo), h('p', {}, n.testo), n.nomi && h('p', { class: 'minuto nomi' }, n.nomi),
      n.azioni.some(Boolean) && h('div', { class: 'fila' }, n.azioni)))));
  }

  async function mostraTipo(tipo) {
    const dati = await ctx.scena('tavolo'), ids = dati.pezzi.filter((q) => q.avviso?.tipo === tipo).map((q) => q.n);
    if (luce?.tipo === tipo) spegni();
    else {
      evidenzia(ids, `${conta(ids.length)} ${ids.length === 1 ? RILIEVI[tipo].uno : RILIEVI[tipo].molti}`);
      if (luce) luce.tipo = tipo;
    }
    disegnaRilievi();
  }

  function disegnaRilievi() {
    const conti = (tavolo() && p.raccolta.avvisi) || {}, tipi = Object.keys(RILIEVI).filter((t) => conti[t]);
    rilievi.hidden = !tipi.length;
    const chiave = JSON.stringify([conti, luce?.tipo]);
    if (rilievi.dataset.chiave === chiave) return;
    rilievi.dataset.chiave = chiave;
    cambia(rilievi, tipi.map((t) => {
      const n = conti[t], r = RILIEVI[t], acceso = luce?.tipo === t;
      return h('div', {}, h('button', { type: 'button', class: 'rilievo', 'aria-pressed': String(acceso),
        onclick: () => mostraTipo(t).catch(guaio) },
      h('b', { class: 'cifre' }, conta(n)), h('span', {}, n === 1 ? r.uno : r.molti), icona(acceso ? 'chiudi' : 'destra')),
      acceso && h('p', { class: 'minuto piano' }, n === 1 ? r.fare : r.farli));
    }));
  }

  // --- pannello: gruppi separati --------------------------------------------------------------------

  const ricordo = `gruppi/${ctx.puzzle.id}`;
  let unTavolo = false;         // ha detto che il tavolo è uno solo: gli si spiega che cosa manca

  function disegnaGruppi() {
    const n = tavolo() ? p.raccolta.gruppi : 1, voluti = localStorage.getItem(ricordo) === String(n);
    const g = divisi.versione === p.raccolta?.versione ? divisi.gruppi : [], chiave = JSON.stringify([n, voluti, unTavolo, g]);
    separati.hidden = n < 2;
    if (separati.dataset.chiave === chiave) return;
    separati.dataset.chiave = chiave;
    if (n < 2) return;
    const guarda = (x) => () => {
      meta = x;
      spegni();
      sceglie('tavolo');
      inquadraGruppo();
    };
    const righe = g.length > 0 && h('ul', { class: 'gruppi' }, g.map((x, i) => h('li', {},
      h('button', { type: 'button', onclick: guarda(x) },
        h('span', {}, `${(ORDINALI[i] || `${i + 1}º`).replace(/^./, (c) => c.toUpperCase())} gruppo`),
        h('span', { class: 'cifre' }, `da ${x.da} a ${x.a}`)))));
    const domanda = !voluti && !unTavolo && [h('p', {}, 'Le foto formano gruppi che non si toccano. Hai lavorato a vassoi, o su più tavoli?'),
      h('div', { class: 'fila' }, bottone('Sì, è voluto', { su: () => {
        localStorage.setItem(ricordo, String(n));
        disegnaGruppi();
      } }), bottone('No, il tavolo è uno', { su: () => {
        unTavolo = true;
        disegnaGruppi();
      } }))];
    const rimedio = !voluti && unTavolo && [h('p', {}, 'Allora manca una foto che li unisca: scattane una a metà, '
      + 'con dentro i pezzi sul bordo di tutti e due.'),
      h('div', { class: 'fila' }, bottone('Va bene così', { su: () => {
        localStorage.setItem(ricordo, String(n));
        disegnaGruppi();
      } }))];
    cambia(separati, h('h3', {}, `${conta(n)} gruppi di pezzi separati`), domanda, rimedio, righe,
      voluti && h('p', { class: 'minuto piano' }, 'Lascia ogni gruppo com’è nelle foto. I numeri vanno di seguito da uno all’altro.'));
  }

  // --- pannello: le foto ----------------------------------------------------------------------------

  const provini = new Map();

  function disegnaElenco() {
    const voci = [tavolo() && { chiave: 'tavolo' }, ...foto.map((f, i) => ({ chiave: f.id, f, i })),
      ...arrivi.attive.map((v) => ({ chiave: v, v }))].filter(Boolean);
    lista.hidden = !voci.length;
    elenco.classList.toggle('poche', foto.length + arrivi.attive.length <= 4);
    const vive = new Set(voci.map((x) => x.chiave)), inScena_ = aperta?.foto ?? (aperta ? 'tavolo' : null);
    for (const [k, e] of provini) {
      if (vive.has(k)) continue;
      e.remove();
      provini.delete(k);
    }
    voci.forEach((x, i) => {
      if (!provini.has(x.chiave)) provini.set(x.chiave, provino(x));
      const e = provini.get(x.chiave);
      e.rinfresca(x, x.chiave === inScena_);
      if (elenco.children[i] !== e) elenco.insertBefore(e, elenco.children[i] || null);
    });
  }

  function provino({ chiave, f, v }) {
    const im = h('img', { alt: '', draggable: 'false' }), testo = h('span', { class: 'cifre' }), quota = avanzamento();
    const nota = h('div', { class: 'detto' });
    const tasto = h('button', { type: 'button', class: 'provino', onclick: () => sceglie(chiave) }, v ? icona('immagine') : im);
    const via = f && bottone('Elimina questa foto', { icona: 'cestino', solo: true, su: () => elimina(foto.find((x) => x.id === chiave)) });
    const e = h('li', {}, h('div', { class: 'cornice' }, tasto, v && quota, via), v ? h('span', { class: 'nome' }, v.nome) : testo, nota);
    if (v) {
      tasto.disabled = true;
      tasto.title = v.nome;
      e.className = 'sale';
      e.rinfresca = ({ v: ora }) => quota.quota(ora.quota);
      return e;
    }
    if (chiave === 'tavolo') {
      e.className = 'larga tavolo';
      testo.remove();
      e.rinfresca = (_, scelto) => {
        const { larghezza, altezza, versione, pezzi } = p.raccolta, liv = Math.max(0, Math.ceil(Math.log2(Math.max(larghezza, altezza) / 512)));
        const src = `${ctx.base}/tavolo/${liv}/0_0.jpg?v=${versione}`;
        if (im.getAttribute('src') !== src) im.src = src;
        tasto.setAttribute('aria-pressed', String(scelto));
        tasto.setAttribute('aria-label', `Tutto il tavolo, ${plurale(pezzi, 'pezzo', 'pezzi')}`);
        const dice = foto.length === 1 ? 'La foto raddrizzata' : `Le ${foto.length} foto in una`;
        if (nota.dataset.dice !== dice) {
          nota.dataset.dice = dice;
          cambia(nota, h('b', {}, 'Tutto il tavolo'), h('p', { class: 'minuto piano' }, dice));
        }
      };
      return e;
    }
    e.rinfresca = ({ f: ora, i }, scelto) => {
      if (im.getAttribute('src') !== ora.mini) im.src = ora.mini;
      const guardo = inAnalisi(ora), male = ora.stato === 'errore';
      const dice = !guardo ? plurale(ora.pezzi, 'pezzo', 'pezzi') : ora.stato === 'analisi' ? 'la guardo' : 'in coda';
      e.className = [guardo && 'guardo', ora.avviso && 'larga', male ? 'male' : ora.avviso && 'forse'].filter(Boolean).join(' ');
      tasto.setAttribute('aria-pressed', String(scelto));
      tasto.setAttribute('aria-label', `Foto ${i + 1}, ${ora.avviso || dice}`);
      tasto.title = ora.nome;
      scrivi(testo, ora.avviso ? '' : dice);
      if (nota.dataset.dice === (ora.avviso || '')) return;
      nota.dataset.dice = ora.avviso || '';
      cambia(nota, ora.avviso && [h('p', {}, ora.avviso),
        h('div', { class: 'fila' }, bottone('Elimina', { icona: 'cestino', su: () => elimina(ora) }))]);
    };
    return e;
  }

  // --- pannello: il conto e «Risolvi» -----------------------------------------------------------------

  function disegnaConto() {
    const n = foto.length, r = tavolo() ? p.raccolta : null, detti = p.figura?.dichiarati, s_ = p.soluzione?.stato;
    vuoto.hidden = n > 0 || arrivi.attive.length > 0;
    const pronta = r && r.stato !== 'errore';
    cambia(conto, pronta ? [h('b', { class: 'cifre' }, conta(r.pezzi)), ` ${r.pezzi === 1 ? 'pezzo' : 'pezzi'} in ${plurale(n, 'foto', 'foto')}`]
      : n ? [h('b', { class: 'cifre' }, conta(n)), ' foto'] : 'Ancora nessuna foto');
    const mancano = pronta && detti && r.pezzi < 0.95 * detti ? detti - r.pezzi : 0;
    const troppi = pronta && detti && r.pezzi > 1.06 * detti ? r.pezzi - detti : 0;
    scrivi(dettaglio, mancano ? `Sulla scatola ce ne sono ${conta(detti)}: ne mancano circa ${conta(mancano)}. Fotografa anche quelli.`
      : troppi ? `Sulla scatola ce ne sono ${conta(detti)}: qualcuno forse è contato due volte.`
        : !n ? (detti ? `Per ${conta(detti)} pezzi ne bastano circa ${Math.max(1, Math.ceil(detti / PER_FOTO))}.`
          : 'Per mille pezzi ne basta una dozzina.')
          : !p.figura ? 'Per risolverlo manca la figura della scatola.' : !pronta ? 'I pezzi li conto quando le unisco.' : '');
    dettaglio.hidden = !dettaglio.textContent;
    dettaglio.className = mancano || troppi || (n && !p.figura) ? 'minuto da-vedere' : 'minuto piano';

    const buone = foto.some((f) => f.stato !== 'errore');
    const ora = !p.figura && n ? 'figura' : s_ === 'in corso' ? 'in corso' : s_ === 'pronta' ? 'pronta' : 'risolvi';
    if (avanti.dataset.ora !== ora) {
      avanti.dataset.ora = ora;
      const forte = { forte: true, grande: true };
      cambia(avanti, {
        figura: () => bottone('Aggiungi la figura', { icona: 'immagine', ...forte, su: () => ctx.vai('figura') }),
        'in corso': () => bottone('Guarda a che punto è', { icona: 'pezzo', ...forte, su: () => ctx.vai('soluzione') }),
        pronta: () => bottone('Vai alla soluzione', { icona: 'avanti', ...forte, su: () => ctx.vai('soluzione') }),
        risolvi: () => bottone('Risolvi il puzzle', { icona: 'pezzo', ...forte, su: async () => {
          await ctx.post('risolvi');
          ctx.vai('soluzione');
        } }),
      }[ora]());
    }
    if (ora === 'risolvi') {
      const b = avanti.firstChild;
      if (!b.getAttribute('aria-busy')) b.disabled = !buone;
    }
  }

  // ------------------------------------------------------------------------------------------------

  function disegna() {
    if (smontata) return;
    foto = [...p.foto, ...[...arrivate.values()].filter((f) => !p.foto.some((x) => x.id === f.id))];
    mostra();
    disegnaLavoro();
    disegnaGuasti();
    regola.hidden = !tavolo() || p.raccolta.stato === 'errore';
    disegnaGruppi();
    disegnaRilievi();
    disegnaElenco();
    disegnaConto();
    if (tavolo()) {
      const { larghezza, altezza } = p.raccolta, mega = conta(Math.max(1, Math.round((larghezza * altezza) / 1e6)));
      scarica.href = `${ctx.base}/tavolo.jpg`;
      scarica.title = `Scarica l’immagine del tavolo intero: ${conta(larghezza)} per ${conta(altezza)} punti`;
      scrivi(scarica.lastChild, `Scarica, ${mega} megapixel`);
    }
  }

  ctx.su('lavoro', (e) => {
    p.lavoro = e.lavoro;
    disegnaLavoro();
  });

  return {
    aggiorna(nuovo) {
      p = nuovo;
      for (const f of p.foto) arrivate.delete(f.id);
      disegna();
    },
    smonta() {
      smontata = true;
      clearInterval(giro);
      arrivi.novita = null;
      removeEventListener('paste', incolla);
      STRETTA.removeEventListener('change', riordina);
      togliZona();
      for (const t of visore.children) t.mappa?.distruggi();
    },
  };
}

// Il montaggio, un pezzo alla volta: qual è, dove sta sul tavolo, dove va, come va girato. Si usa per ore,
// guardando ora lo schermo ora il tavolo: le quattro risposte si devono leggere da un metro.

import { avanzamento, avviso, bottone, cambia, conta, guaio, h, icona, numeroPezzo, posto, scrivi } from '../nucleo.js';
import { zona as zonaDiRilascio } from '../file.js';
import { Mappa } from '../mappa.js';
import { Finale, Orologio } from './finale.js';
import { Gruppo } from './gruppo.js';
import { Mano } from './mano.js';
import { Insieme, Ritratto, Tavoletta, comeGira, ritagliaStrato, zona } from './pezzo.js';
import { senzaMoto } from './volo.js';

const GIALLO = '#ffcf1a';
const POI = 4;                  // quanti dei prossimi si vedono in piccolo
const CASELLA_COMODA = 42;      // punti: da vicino una casella non si vede più piccola di così
const LAMPO = 520;              // ms di luce sul pezzo appena messo

/** Una preferenza di chi monta, tenuta su questo computer. */
const ricorda = (chiave, base) => localStorage.getItem(chiave) ?? base;

export function monta(radice, ctx) {
  let smontata = false;
  let tavolo = null, montato = null, casellaDi = new Map(), mappaT = null, mappaP = null, miniT = null, miniP = null;
  let coda = [], svuota = false;          // quello che ho già fatto e il server ancora non sa
  let storia = [];                        // quello che ho fatto io, per tornare indietro
  let scelta = null;                      // null: il prossimo; altrimenti { casella }, { n } senza posto, { foto: i }
  let pensa = null;                       // { n } mentre si rifanno i conti dopo un «Non entra»
  let detto = null;                       // una frase sotto al numero: { testo, tono }
  let accanto = { caselle: new Set(), numeri: new Set() };    // altri pezzi da far notare, col contorno bianco
  let mano = null, gruppo = null, finale = null;
  let a = null, c = null;                 // il pezzo che si vede adesso e a che punto siamo
  let perno = null, sotto = {}, lampi = new Map(), festa = null, daTastiera = false;
  const vicino = { tavolo: ricorda('montaggio-tavolo', 'vicino') === 'vicino', puzzle: ricorda('montaggio-puzzle', 'vicino') === 'vicino' };
  const orologio = new Orologio(ctx.puzzle.id);

  // --- le due viste ------------------------------------------------------------------------------

  function vista(nome, etichetta) {
    const mini = h('div', { class: 'mini' }), verbo = h('span', {}), parole = h('strong', {});
    const modo = (quale) => () => {
      vicino[nome] = quale;
      localStorage.setItem(`montaggio-${nome}`, quale ? 'vicino' : 'tutto');
      perno = null;
      modi();
      inquadra();
    };
    const da = bottone('Vicino', { su: modo(true) }), tutto = bottone('Tutto', { su: modo(false) });
    const modi = () => {
      da.setAttribute('aria-pressed', String(vicino[nome]));
      tutto.setAttribute('aria-pressed', String(!vicino[nome]));
    };
    modi();
    const attrezzi = h('div', { class: 'scelta', role: 'group', 'aria-label': 'Quanto da vicino' }, da, tutto);
    const quadro = h('div', { class: 'quadro' });
    const e = h('section', { class: `vista ${nome}`, 'aria-label': etichetta },
      h('header', { class: 'cartiglio' }, mini, h('p', {}, verbo, parole), attrezzi), quadro);
    return { e, mini, verbo, parole, quadro, attrezzi };
  }
  const T = vista('tavolo', 'Il tavolo'), P = vista('puzzle', 'Il puzzle');
  const tornaAlTavolo = bottone('Torna al tavolo', { icona: 'indietro', su: () => mano?.torna() });
  T.attrezzi.after(tornaAlTavolo);

  // --- a che punto siamo -------------------------------------------------------------------------

  const fatti = h('strong', { class: 'cifre' }), diQuanti = h('span', {});
  const barra = avanzamento(), meta = h('p', { class: 'meta' });
  const tasti = { bordo: bottone('Prima il bordo', { su: () => ordina('bordo') }), righe: bottone('Riga per riga', { su: () => ordina('righe') }) };
  const progresso = h('div', { class: 'progresso' }, h('p', { class: 'quanti' }, fatti, diQuanti), barra, meta,
    bottone('Segna più pezzi', { icona: 'tutto', quieto: true, title: 'Per chi ha già un pezzo di puzzle montato', su: () => scegliTanti() }),
    h('div', { class: 'scelta', role: 'group', 'aria-label': 'In che ordine montare' }, tasti.bordo, tasti.righe));

  // --- il protagonista ---------------------------------------------------------------------------

  const ritratto = new Ritratto({ lato: 0.46 });
  const cifra = h('strong', { class: 'cifra' }), verso = h('p', { class: 'verso' }), segni = h('div', { class: 'segni' });
  const chi = h('div', { class: 'chi', 'aria-live': 'polite' }, cifra, verso, segni);
  const corre = h('i', { class: 'corre' }), staFacendo = h('p', { class: 'detto', 'aria-live': 'off' });
  const messo = h('button', { type: 'button', class: 'bottone forte messo', onclick: () => fatto() }, icona('fatto'), h('span', {}, 'Messo'), h('small', {}, 'Invio'));
  const nonEntra_ = bottone('Non entra', { icona: 'vietato', title: 'Non è il suo posto: rifaccio i conti e ti dico chi va lì', su: () => nonEntra() });
  const salta_ = bottone('Non lo trovo', { icona: 'salta', title: 'Lo lasciamo per dopo', su: () => salta() });
  const altra = bottone('', { su: () => altraAzione?.() });
  const annulla_ = bottone('Annulla l’ultimo', { icona: 'torna', quieto: true, title: 'Ctrl+Z', su: () => annulla() });
  let altraAzione = null;
  const risposte = h('div', { class: 'risposte' }, messo, altra, h('div', { class: 'due' }, nonEntra_, salta_), annulla_);
  const banda = h('section', { class: 'adesso', 'aria-label': 'Il pezzo di adesso' }, ritratto.e, chi, risposte);

  // --- i prossimi, e il pezzo che si ha in mano --------------------------------------------------

  const poi = Array.from({ length: POI }, () => {
    const r = new Ritratto({ lato: 0.52, freccia: false, muto: true }), n = h('span', { class: 'numero' });
    const e = h('button', { type: 'button', class: 'piccolo', onclick: () => e.casella != null && guarda({ casella: e.casella }) }, r.e, n);
    return Object.assign(e, { r, n });
  });
  const prima_ = bottone('Il pezzo prima', { solo: true, icona: 'sinistra', su: () => scorri(-1) });
  const dopo_ = bottone('Il pezzo dopo', { solo: true, icona: 'destra', su: () => scorri(1) });
  const piano = h('span', { class: 'piano' }, 'Poi');
  const cerca = h('input', { class: 'riga cifre', inputmode: 'numeric', autocomplete: 'off', maxlength: '5', placeholder: 'numero', 'aria-label': 'Numero del pezzo che hai in mano' });
  // un bottone solo per tutta la faccenda della foto: la chiede, la cambia, ci torna
  const conFoto = h('button', { type: 'button', class: 'bottone', title: 'Fotografa uno o più pezzi e ti dico quali sono',
    onclick: () => !mano ? apriMano() : mano.stato !== 'pronto' ? mano.torna() : fotoInVista() ? mano.scegli() : guarda({ foto: mano.dopo(c.messi) ?? 0 }) });
  const striscia = h('footer', { class: 'poi' },
    h('div', { class: 'fila' }, prima_, piano, poi, dopo_),
    h('form', { class: 'fila inmano', onsubmit: (e) => { e.preventDefault(); trova(); } }, h('label', {}, h('span', {}, 'Hai un pezzo in mano?'), cerca), conFoto));

  const officina = h('div', { class: 'officina' }, h('div', { class: 'viste scuro' }, T.e, P.e), progresso, banda, striscia);
  const manca = h('div', { class: 'manca scuro' });
  radice.append(officina, manca);

  // --- conti: quello che dice il server più quello che ho appena fatto ---------------------------

  function conti() {
    const m = ctx.puzzle.montaggio, messi = new Set(m.messi), saltati = new Set(m.saltati);
    let fila = [m.prossima, ...m.seguenti].filter((k) => k != null);
    for (const { azione, caselle } of coda) {
      for (const k of caselle) {
        if (azione === 'messo') {
          messi.add(k);
          saltati.delete(k);
          continue;
        }
        messi.delete(k);
        fila = fila.filter((x) => x !== k);
        if (azione === 'salta') {
          saltati.add(k);
          fila.push(k);
        } else {
          saltati.delete(k);
          fila.unshift(k);
        }
      }
    }
    fila = fila.filter((k) => !messi.has(k));
    return { messi, saltati, fila, prossima: fila[0] ?? null, fatti: messi.size, totale: m.totale, finito: !fila.length && !coda.length };
  }

  /** La foto sta al posto del tavolo finché si parla dei suoi pezzi; poi resta lì, e ci si può tornare. */
  const fotoInVista = () => !!mano && (mano.stato !== 'pronto' || a?.foto != null);

  /** Il pezzo che si guarda, da qualunque parte arrivi. */
  function attuale() {
    const da = (casella) => {
      const q = montato.caselle[casella];
      return { casella, n: q.n ?? null, g: q.g ?? 0, s: q.s, messo: c.messi.has(casella), vuota: !q.n };
    };
    if (scelta?.foto != null) {
      const q = mano.pezzi[scelta.foto], casella = q.n ? casellaDi.get(q.n) ?? null : null;
      return { foto: scelta.foto, casella, n: q.n, g: q.g ?? 0, s: casella == null ? 0 : montato.caselle[casella].s, forse: q.s < 3, messo: casella != null && c.messi.has(casella) };
    }
    if (scelta?.casella != null) return da(scelta.casella);
    if (scelta?.n) return { casella: null, n: scelta.n, g: 0, s: 0, messo: false };
    return c.prossima == null ? null : da(c.prossima);
  }

  // --- quello che si può fare --------------------------------------------------------------------

  function invia(azione, caselle) {
    coda.push({ azione, caselle });
    dipingi();
    consegna();
  }

  /** Le azioni partono in fila, una alla volta; la pagina intanto è già andata avanti. */
  async function consegna() {
    if (svuota) return;
    svuota = true;
    try {
      while (coda.length) {
        await ctx.post('montaggio', { azione: coda[0].azione, caselle: coda[0].caselle });
        coda.shift();
      }
    } catch (e) {
      coda = [];
      storia = [];
      guaio(e);
    } finally {
      svuota = false;
      if (!smontata) dipingi();
    }
  }

  function daCapo() {
    scelta = detto = null;
    accanto = { caselle: new Set(), numeri: new Set() };
    if (document.activeElement !== cerca) cerca.value = '';
  }

  function fatto() {
    if (pensa || !a || a.messo || a.casella == null || !a.n) return;
    const { casella, foto } = a;
    storia.push({ azione: 'messo', caselle: [casella] });
    lampo(casella);
    orologio.segna(1);
    daCapo();
    if (foto != null) {
      const messi = new Set(c.messi).add(casella), i = mano.dopo(messi, foto), no = mano.pezzi.filter((q) => !q.n).length;
      if (i != null) scelta = { foto: i };
      else {
        mano.torna();
        detto = { testo: `Quelli della foto sono a posto${!no ? '' : no === 1 ? ', tranne uno che non riconosco' : `, tranne ${no} che non riconosco`}.` };
      }
    }
    invia('messo', [casella]);
  }

  function salta() {
    if (pensa || !a || a.messo || a.casella == null) return;
    const { casella, n } = a;
    storia.push({ azione: 'salta', caselle: [casella] });
    daCapo();
    detto = { testo: `Il ${n} torna alla fine.` };
    invia('salta', [casella]);
  }

  function togli() {
    if (pensa || !a?.messo) return;
    storia.push({ azione: 'tolto', caselle: [a.casella] });
    invia('tolto', [a.casella]);
  }

  function annulla() {
    if (pensa) return;
    const u = storia.pop() || (c.messi.size ? { azione: 'messo', caselle: [[...c.messi].at(-1)] } : null);
    if (!u) return;
    daCapo();
    const nellaFoto = mano ? mano.pezzi.findIndex((q) => q.casella === u.caselle[0]) : -1;
    if (u.caselle.length === 1) scelta = nellaFoto >= 0 ? { foto: nellaFoto } : { casella: u.caselle[0] };
    invia(u.azione === 'tolto' ? 'messo' : 'tolto', u.caselle);
  }

  async function nonEntra() {
    if (pensa || !a || a.messo || a.casella == null) return;
    const { n, casella } = a;
    if (a.forse) {                // non è il posto a essere in dubbio: è il pezzo della foto che non è quello
      mano.scarta(a.foto);
      dipingi();
      return;
    }
    mano?.torna();
    daCapo();
    pensa = { n };
    scelta = { casella };
    aChePunto(null);
    dipingi();
    try {
      while (coda.length) await new Promise((r) => setTimeout(r, 40));
      const r = await ctx.post('montaggio', { azione: 'non_entra', casella });
      await apri(r.puzzle);
      if (smontata) return;
      const ora = montato.caselle[casella].n, altre = r.cambiate.filter((k) => k !== casella && montato.caselle[k].n);
      accanto = { caselle: new Set(altre), numeri: new Set() };
      const inPiu = !altre.length ? '' : altre.length === 1 ? ' È cambiato anche un altro posto, dove ora va il ' : ` Sono cambiati anche altri ${altre.length} posti, dove ora vanno `;
      if (!ora) scelta = null;
      detto = ora === n ? { testo: 'Ho rifatto i conti, ma per me è ancora lui. Prova a girarlo.' }
        : { testo: ora ? `Rimetti il ${n} dov’era e prova questo.${inPiu}` : `Rimetti il ${n} dov’era. Per quel posto non ho altri pezzi: andiamo avanti.${inPiu}`,
          numeri: altre.map((k) => montato.caselle[k].n), quanti: 4 };
    } catch (e) {
      scelta = null;
      guaio(e);
    } finally {
      pensa = null;
      if (!smontata) dipingi();
    }
  }

  /** Mentre si rifanno i conti: un filo che corre, poi quanto manca davvero appena il server lo dice. */
  function aChePunto(lavoro) {
    corre.classList.toggle('vero', !!lavoro?.quota);
    corre.style.setProperty('--quota', lavoro?.quota || 0);
    scrivi(staFacendo, lavoro?.testo ? `${lavoro.testo}…` : '');
  }

  async function ordina(modo) {
    if (ctx.puzzle.montaggio.ordine === modo) return;
    await ctx.post('montaggio', { azione: 'ordine', modo });
    daCapo();
    dipingi();
  }

  /** Guarda un pezzo preciso senza segnare niente. */
  function guarda(quale) {
    if (pensa) return;
    if (quale.n && casellaDi.has(quale.n)) quale = { casella: casellaDi.get(quale.n) };
    daCapo();
    scelta = quale.casella != null && quale.casella === c.prossima ? null : quale;
    dipingi();
  }

  /** Avanti e indietro fra i prossimi; indietro dal primo si rivedono gli ultimi messi. */
  function scorri(di) {
    if (pensa || !a) return;
    if (scelta?.foto != null) {
      guarda({ foto: (scelta.foto + di + mano.pezzi.length) % mano.pezzi.length });
      return;
    }
    const indietro = [...c.messi].slice(-12), giro = [...indietro, ...c.fila], i = giro.indexOf(a.casella);
    const k = giro[i < 0 ? indietro.length : i + di];
    if (k != null) guarda({ casella: k });
  }

  function trova() {
    const n = Number(cerca.value), quanti = tavolo?.pezzi.length || 0;
    if (!cerca.value.trim()) return;
    if (!Number.isInteger(n) || n < 1 || n > quanti) {
      avviso(`I pezzi vanno da 1 a ${conta(quanti)}.`, { male: true, dura: 4000 });
      cerca.select();
    } else if (scelta && a?.n === n) {
      fatto();                    // Invio lo trova, un altro Invio lo segna
      cerca.value = '';
      cerca.blur();
    } else {
      guarda({ n });
      cerca.select();
    }
  }

  // --- «Che pezzo è?» e più pezzi insieme --------------------------------------------------------

  function apriMano(file) {
    if (gruppo) gruppo.chiudi();
    if (!mano) {
      daCapo();
      mano = new Mano(ctx, {
        cambiata() {
          if (mano.stato === 'pronto') {
            const suo = mano.pezzi.findIndex((q) => q.casella != null && q.casella === c.prossima);
            scelta = { foto: suo >= 0 ? suo : mano.dopo(c.messi) ?? 0 };
          } else if (scelta?.foto != null) scelta = null;
          dipingi();
        },
        scelto: (i) => guarda({ foto: i }),
        chiusa() {
          mano = null;
          daCapo();
          perno = null;
          dipingi();
        },
      });
      T.quadro.append(mano.e);
      T.e.classList.add('foto');
    }
    if (file) mano.guarda(file);
    dipingi();
  }

  function scegliTanti() {
    if (gruppo || pensa || !mappaP) return;
    mano?.torna();
    daCapo();
    gruppo = new Gruppo({ mappa: mappaP, quadro: P.quadro, montato, messi: () => c.messi,
      cambiato: () => mappaP.ridisegna(),
      fatto(azione, caselle) {
        storia.push({ azione, caselle });
        invia(azione, caselle);
      },
      chiuso() {
        gruppo.e.remove();
        gruppo = null;
        officina.classList.remove('sceglie');
        perno = null;
        dipingi();
      } });
    officina.classList.add('sceglie');
    banda.before(gruppo.e);
    mappaP.inquadra({ tutto: true });
    dipingi();
  }

  // --- mappe -------------------------------------------------------------------------------------

  const piccola = (quadro) => Math.min(quadro.clientWidth, quadro.clientHeight);
  /** Quanti punti è larga, da vicino, una casella: di più su uno schermo grande, che si guarda dal tavolo. */
  const comoda = () => Math.max(CASELLA_COMODA, piccola(P.quadro) / 9);

  /** Il contorno giallo: spesso, ma non tanto da coprire un pezzo che sullo schermo è largo `lato` punti. */
  const spesso = (lato) => Math.max(3, Math.min(7, lato / 10.5));

  function aspettoTavolo(f) {
    if (f.id === a?.n && a.foto == null) return { bordo: GIALLO, spessore: spesso(vicino.tavolo && !accanto.numeri.size ? piccola(T.quadro) / 6.2 : 0), testo: '', sopra: true };
    if (f.id === sotto.tavolo) return { bordo: '#fff', spessore: 2.5, testo: f.testo, sopra: true };
    if (accanto.numeri.has(f.id)) return { bordo: '#fff', spessore: 2.5, testo: f.testo, sopra: true };
    // chi è già nel puzzle dal tavolo è sparito
    return c?.messi.has(casellaDi.get(f.id)) ? { bordo: 'transparent', spessore: 0, riempi: 'rgb(18 23 26 / 0.86)', testo: '' } : null;
  }

  function aspettoPuzzle(f) {
    const q = montato.caselle[f.id], luce = lampi.get(f.id), riempi = luce ? `rgb(255 255 255 / ${luce.toFixed(2)})` : null;
    if (gruppo) return gruppo.aspetto(f.id, q);
    if (f.id === a?.casella) return { bordo: GIALLO, spessore: spesso(vicino.puzzle ? comoda() : 0), riempi, testo: '', sopra: true };
    if (f.id === sotto.puzzle) return { bordo: '#fff', spessore: 2.5, testo: q.n ? String(q.n) : '', sopra: true };
    if (accanto.caselle.has(f.id)) return { bordo: '#fff', spessore: 3, riempi, testo: q.n ? String(q.n) : '', sopra: true };
    if (c?.messi.has(f.id)) return { bordo: 'rgb(16 22 25 / 0.3)', spessore: 1, riempi, testo: '' };
    return { bordo: q.n ? 'rgb(255 255 255 / 0.14)' : 'rgb(255 255 255 / 0.5)', spessore: 1, riempi, testo: '' };
  }

  /** Un lampo chiaro sulla casella appena riempita. */
  function lampo(casella) {
    if (senzaMoto()) return;
    const inizio = performance.now(), passo = (ora) => {
      const q = 1 - (ora - inizio) / LAMPO;
      if (q > 0 && !smontata) {
        lampi.set(casella, 0.8 * q * q);
        requestAnimationFrame(passo);
      } else lampi.delete(casella);
      mappaP?.ridisegna();
    };
    requestAnimationFrame(passo);
  }

  function inquadra() {
    if (!a || gruppo || finale || !mappaP) return;
    const q = a.n && tavolo.pezzi[a.n - 1];
    if (q && a.foto == null) mappaT.inquadra(vicino.tavolo ? { ids: [a.n], margine: 2.6 } : { tutto: true });
    if (!vicino.puzzle || a.casella == null) {
      if (perno !== 'tutto') mappaP.inquadra({ tutto: true });
      perno = 'tutto';
      return;
    }
    // una finestra di caselle comode da guardare, sempre dentro al puzzle; finché quella di adesso non è vicina
    // al bordo della finestra la vista sta ferma: meno cose che si muovono
    const { righe: R, colonne: C } = montato, { clientWidth: l, clientHeight: hh } = P.quadro;
    const lato = comoda(), w = Math.min(C, Math.max(5, Math.floor(l / lato))), alta = Math.min(R, Math.max(5, Math.floor(hh / lato)));
    const r = Math.floor(a.casella / C), k = a.casella % C, dentro = (v, da, n, tutte) => (v - da >= 2 || da === 0) && (da + n - 1 - v >= 2 || da + n === tutte);
    if (perno?.w === w && perno.alta === alta && r >= perno.r && r < perno.r + alta && k >= perno.k && k < perno.k + w
      && dentro(r, perno.r, alta, R) && dentro(k, perno.k, w, C)) return;
    const inizio = (v, n, tutte) => Math.max(0, Math.min(tutte - n, v - (n >> 1)));
    perno = { w, alta, r: inizio(r, alta, R), k: inizio(k, w, C) };
    mappaP.inquadra({ ids: [perno.r * C + perno.k, (perno.r + alta - 1) * C + perno.k + w - 1], margine: 0.12 });
  }

  async function apri(p) {
    const [t, m] = await Promise.all([ctx.scena('tavolo'), ctx.scena('montato')]);
    if (smontata || p.soluzione?.stato !== 'pronta') return;
    if (tavolo !== t) {
      mappaT?.distruggi();
      T.quadro.querySelector('.mappa')?.remove();
      tavolo = t;
      const e = h('div', { class: 'mappa' }), strato = ctx.strato('tavolo', t);
      T.quadro.prepend(e);
      mappaT = new Mappa(e, { larghezza: t.larghezza, altezza: t.altezza, strati: [strato], etichetta: 'Il tavolo con i pezzi. Tocca un pezzo per sapere dove va.' });
      mappaT.aspetto(aspettoTavolo);
      mappaT.forme(t.pezzi.map((q) => ({ id: q.n, p: q.p, c: q.c, testo: String(q.n) })));
      mappaT.su('tocca', ({ id }) => id != null && guarda({ n: id }));
      mappaT.su('sopra', ({ id }) => {
        sotto.tavolo = id;
        mappaT.ridisegna();
      });
      cambia(T.mini, (miniT = new Tavoletta(t, strato.url, { larga: 150 })).e);
    }
    if (montato !== m) {
      const stessa = montato && mappaP && montato.larghezza === m.larghezza && montato.altezza === m.altezza && montato.colonne === m.colonne;
      const era = montato;
      montato = m;
      casellaDi = new Map(m.caselle.flatMap((q, k) => (q.n ? [[q.n, k]] : [])));
      for (const q of mano?.pezzi || []) {      // chi ha cambiato posto cambia anche verso
        const k = casellaDi.get(q.n) ?? null;
        if (k === q.casella) continue;
        if (k != null && q.casella != null) q.g += m.caselle[k].g - era.caselle[q.casella].g;
        q.casella = k;
      }
      const strati = [ctx.strato('figura', m, { opacita: 0.32 }), ctx.strato('montato', m)];
      if (stessa) for (const s of strati) mappaP.aggiorna(s);
      else {
        gruppo?.chiudi();
        mappaP?.distruggi();
        P.quadro.querySelector('.mappa')?.remove();
        const e = h('div', { class: 'mappa' });
        P.quadro.prepend(e);
        mappaP = new Mappa(e, { larghezza: m.larghezza, altezza: m.altezza, strati, etichetta: 'Il puzzle che si riempie. Tocca un posto per sapere che pezzo ci va.' });
        mappaP.aspetto(aspettoPuzzle);
        mappaP.su('tocca', ({ id }) => id != null && !gruppo && guarda({ casella: id }));
        mappaP.su('sopra', ({ id }) => {
          sotto.puzzle = id;
          mappaP.ridisegna();
        });
        perno = null;
      }
      mappaP.forme(m.caselle.map((q, k) => ({ id: k, p: q.p, c: q.c, testo: q.n ? String(q.n) : '' })));
      mappaP.maschera('figura', new Set(m.caselle.keys()));
      cambia(P.mini, (miniP = new Insieme(m, strati[0].url, strati[1].url, { larga: 150 })).e);
    }
    dipingi();
  }

  // --- si dipinge --------------------------------------------------------------------------------

  let visto = '';
  function dipingi() {
    if (smontata || !montato || !tavolo || ctx.puzzle.soluzione?.stato !== 'pronta') return;
    c = conti();
    // finché il server non ha risposto l'ordine è una mia ipotesi: quello che si guarda non si lascia
    if (scelta?.casella != null && scelta.casella === c.prossima && !detto && !coda.length) scelta = null;
    a = attuale();
    if (!a && !c.finito) return;            // si aspetta che il server dica chi viene dopo
    progressi();
    if (!a && !gruppo) {
      fine();
      return;
    }
    if (finale) {
      finale.togli();
      finale = perno = null;
      visto = '';
      mappaP.opacita('figura', 0.32);
    }
    if (a) {
      viste();
      protagonista();
      prossimi();
    }
    const messi = new Set(c.messi);
    miniP.riempi(c.messi);
    if (a?.casella != null) messi.add(a.casella);
    mappaP.maschera('montato', gruppo ? new Set([...c.messi, ...gruppo.dentro]) : messi);
    mappaT.ridisegna();
    mappaP.ridisegna();
    const chiave = `${a?.casella}|${a?.n}|${a?.foto}|${!!mano}|${!!gruppo}`;
    if (chiave !== visto) inquadra();
    visto = chiave;
    annulla_.disabled = !!pensa || !(storia.length || c.messi.size);
  }

  function viste() {
    const q = a.n && tavolo.pezzi[a.n - 1], dove = a.casella != null && posto(a.casella, montato.colonne);
    const foto = fotoInVista();
    if (mano) {
      mano.e.hidden = !foto;
      mano.dipingi({ i: a.foto ?? null, messi: c.messi, posto: (k) => posto(k, montato.colonne) });
    }
    if (foto) {
      const [verbo, parole] = mano.titolo;
      scrivi(T.verbo, verbo);
      scrivi(T.parole, parole);
    } else {
      scrivi(T.verbo, !q ? 'Nelle foto' : a.messo ? 'Era' : a.casella == null ? 'Sta' : 'Prendilo');
      scrivi(T.parole, q ? zona(q.c, tavolo) : 'non c’è');
      mappaT.velo(q ? new Set([a.n, ...accanto.numeri]) : new Set(), 0.62);
    }
    T.e.classList.toggle('foto', foto);
    T.attrezzi.hidden = T.mini.hidden = foto;
    tornaAlTavolo.hidden = !foto;
    const etichetta = !mano || !foto && mano.stato !== 'pronto' ? 'Che pezzo è?' : mano.stato !== 'pronto' ? 'Lascia stare' : foto ? 'Un’altra foto' : 'Torna alla foto';
    if (conFoto.textContent !== etichetta) cambia(conFoto, icona(etichetta === 'Lascia stare' ? 'chiudi' : 'fotocamera'), etichetta);
    miniT.segna(q ? q.c : null);
    scrivi(P.verbo, dove ? (a.messo ? 'È in' : a.vuota ? 'Il posto vuoto' : 'Mettilo in') : 'Nel puzzle');
    scrivi(P.parole, dove || (a.n ? 'non ha un posto' : 'non so dove va'));
    miniP.segna(a.casella != null ? montato.caselle[a.casella].c : null);
  }

  /** Il pezzo di adesso: il ritratto girato com'è da mettere, il numero, il verso, le risposte. */
  let vistoRitratto = '', vistoSegni = '';
  function protagonista() {
    const chiave = `${a.casella}|${a.n}|${a.g}|${a.foto}`;
    if (chiave !== vistoRitratto) {
      vistoRitratto = chiave;
      if (a.foto != null) ritratto.mostra(mano.ritaglio(a.foto), a.n ? a.g : 0);
      else if (a.n) ritratto.mostra(ctx.pezzo(a.n), a.g);
      else {
        ritagliaStrato(montato, ctx.strato('figura', montato).url, montato.caselle[a.casella].p)
          .then((u) => vistoRitratto === chiave && ritratto.mostra(u, 0, { fermo: true })).catch(() => {});
      }
      scrivi(cifra, a.n || (a.foto != null ? '?' : 'vuoto'));
      cifra.classList.toggle('parola', !a.n && a.foto == null);
      if (!senzaMoto()) cifra.animate([{ opacity: 0, transform: 'translateY(8px)' }, { opacity: 1, transform: 'none' }], { duration: 220, easing: 'ease-out' });
    }
    banda.classList.toggle('pensa', !!pensa);
    scrivi(verso, pensa ? `Tolgo il ${pensa.n} e rifaccio i conti…` : a.n && a.casella != null ? `${comeGira(a.g)}` : '');

    const mettibile = !a.messo && a.n && a.casella != null;
    const guardo = scelta && !pensa && a.foto == null && c.prossima != null && a.casella !== c.prossima && !a.messo;
    const tono = pensa ? null : a.foto != null && !a.n ? ['forse', 'Non lo riconosco: prova a fotografarlo da solo, più da vicino']
      : !a.n ? ['forse', montato.avanzati?.length ? 'Non so che pezzo va qui: prova con gli avanzati' : 'Il pezzo che va qui non è nelle foto'] : a.casella == null ? ['forse', 'È avanzato: non gli trovo un posto']
        : a.messo ? ['bene', 'Già messo'] : a.forse ? ['forse', `Forse è il ${a.n}: guarda bene il disegno`]
          : a.s === 1 ? ['forse', 'Non sono sicuro: provalo'] : null;
    const nuovi = `${tono}|${detto?.testo}${detto?.numeri || ''}|${guardo && c.prossima}|${!!pensa}|${a.foto != null && !!a.n}`;
    if (nuovi !== vistoSegni) {
      vistoSegni = nuovi;
      const n = guardo && montato.caselle[c.prossima].n;
      const quanti = detto?.quanti ?? 10, altri = (detto?.numeri?.length || 0) - quanti;
      cambia(segni,
        tono && h('span', { class: `stato ${tono[0]}` }, tono[1]),
        a.foto != null && mettibile && h('p', { class: 'detto' }, 'Il verso è rispetto alla foto.'),
        detto && !pensa && h('p', { class: 'detto' }, detto.testo,
          detto.numeri?.slice(0, quanti).map((k) => [numeroPezzo(k, (x) => guarda({ n: x })), ' ']),
          altri > 0 && `e altri ${altri}`),
        pensa && [corre, staFacendo],
        guardo && h('button', { type: 'button', class: 'rimando', onclick: () => guarda({ casella: c.prossima }) }, `Torna al ${n}, che viene prima`));
    }

    // le risposte: quelle che hanno senso per questo pezzo
    messo.hidden = !mettibile;
    messo.disabled = nonEntra_.disabled = salta_.disabled = !!pensa;
    nonEntra_.parentNode.hidden = !mettibile;
    nonEntra_.lastChild.textContent = a.forse ? 'Non è lui' : 'Non entra';
    salta_.hidden = a.foto != null;             // se l'ho fotografato, l'ho trovato
    altraAzione = mettibile ? null
      : a.messo ? togli
        : a.foto != null ? () => mano.scegli()
          : a.n && a.casella == null ? () => ctx.chiedi(`Il pezzo ${a.n} è avanzato: riesci a trovargli un posto?`) : null;
    altra.hidden = !altraAzione;
    if (altraAzione) cambia(altra, icona(a.messo ? 'torna' : a.foto != null ? 'fotocamera' : 'claude'), a.messo ? 'Toglilo' : a.foto != null ? 'Un’altra foto' : 'Chiedi a Claude dove va');

    // quando c'è molto da dire il numero si stringe, invece di tagliare le parole
    banda.classList.remove('fitto');
    banda.classList.toggle('fitto', chi.offsetHeight > banda.clientHeight - 16);
  }

  function prossimi() {
    const i = a.casella != null ? c.fila.indexOf(a.casella) : -1, dopo = c.fila.slice(i + 1, i + 1 + POI);
    poi.forEach((e, j) => {
      const k = dopo[j], q = k != null && montato.caselle[k];
      e.casella = k ?? null;
      e.style.visibility = q ? '' : 'hidden';
      if (!q || e.chiave === `${q.n}|${q.g}`) return;
      e.chiave = `${q.n}|${q.g}`;
      e.r.mostra(ctx.pezzo(q.n), q.g, { fermo: true });
      scrivi(e.n, q.n);
      e.title = `Guarda il ${q.n}: ${posto(k, montato.colonne)}`;
    });
    piano.style.visibility = dopo.length ? '' : 'hidden';
    dopo_.disabled = !!pensa || (a.foto == null && !dopo.length);
    prima_.disabled = !!pensa || (a.foto == null && i === 0 && !c.messi.size);
  }

  // --- quanto manca ------------------------------------------------------------------------------

  let prima = null;
  function progressi() {
    const { righe: R, colonne: C, caselle } = montato, { messi, fatti: quanti, totale } = c, ordine = ctx.puzzle.montaggio.ordine;
    const mancano = (ks) => ks.reduce((t, k) => t + (caselle[k].n && !messi.has(k) ? 1 : 0), 0);
    const tutte = [...caselle.keys()], bordo = tutte.filter((k) => k < C || k >= C * (R - 1) || k % C === 0 || k % C === C - 1);
    const manca_ = { bordo: mancano(bordo), righe: Array.from({ length: R }, (_, r) => mancano(tutte.slice(r * C, (r + 1) * C))) };
    scrivi(fatti, conta(quanti));
    scrivi(diQuanti, ` di ${conta(totale)}`);
    barra.quota(totale ? quanti / totale : 0);
    for (const [k, t] of Object.entries(tasti)) t.setAttribute('aria-pressed', String(k === ordine));

    // un traguardo appena raggiunto resta scritto per qualche secondo; negli ultimi pezzi conta solo quanti ne mancano
    const resto = totale - quanti;
    if (prima && quanti > prima.fatti && resto > 24) {
      const riga_ = manca_.righe.findIndex((n, r) => !n && prima.manca.righe[r]), parte = [0.75, 0.5, 0.25].find((q) => prima.fatti < q * totale && quanti >= q * totale);
      const nuova = !manca_.bordo && prima.manca.bordo ? 'Il bordo è finito' : parte ? { 0.25: 'Un quarto è fatto', 0.5: 'Sei a metà', 0.75: 'Tre quarti fatti: il più è dietro' }[parte]
        : riga_ >= 0 ? `La riga ${riga_ + 1} è finita` : null;
      if (nuova) {
        clearTimeout(festa?.via);
        festa = { testo: nuova, via: setTimeout(() => { festa = null; if (!smontata) progressi(); }, 6000) };
      }
    }
    prima = { fatti: quanti, manca: manca_ };
    const r = c.prossima == null ? 0 : Math.floor(c.prossima / C), n = manca_.righe[r];
    meta.classList.toggle('festa', !!festa);
    const testo = festa ? festa.testo : !resto ? '' : resto <= 24 ? (resto === 1 ? 'Ne manca uno' : `Ne mancano ${resto}`)
      : ordine === 'bordo' && manca_.bordo ? `Ancora ${manca_.bordo} per finire il bordo` : `Ancora ${n} per finire la riga ${r + 1}`;
    if (meta.textContent !== testo) cambia(meta, festa && icona('fatto-cerchio'), testo);
  }

  function fine() {
    if (finale) return;
    mano?.torna();
    finale = new Finale({ radice: officina, mappa: mappaP, puzzle: ctx.puzzle, montato, orologio,
      annulla: () => annulla(), vuote: ctx.puzzle.soluzione.vuote });
    mappaP.maschera('montato', new Set(montato.caselle.keys()));
    mappaP.ridisegna();
  }

  // --- quando non c'è ancora niente da montare ---------------------------------------------------

  function mostraManca(p) {
    const s = p.soluzione, l = p.lavoro, in_corso = s?.stato === 'in corso' || l?.tipo === 'soluzione';
    const barra_ = avanzamento(l?.quota), testo = h('p', {}, l?.testo || '');
    mostraManca.lavoro = in_corso && ((x) => {
      barra_.quota(x?.quota);
      if (x?.testo) scrivi(testo, x.testo);
    });
    cambia(manca, h('div', { class: 'al-centro' }, icona('pezzo'),
      h('h2', {}, in_corso ? 'Sto ancora cercando il posto di ogni pezzo' : 'Prima va risolto il puzzle'),
      in_corso ? [barra_, testo] : h('p', {}, !p.figura ? 'Comincia dalla figura della scatola.' : !p.foto.length ? 'Mi servono ancora le foto dei pezzi.' : 'Poi ti dico un pezzo alla volta quale prendere e dove metterlo.'),
      bottone(in_corso ? 'Guarda come va' : !p.figura ? 'Vai alla figura' : !p.foto.length ? 'Vai alle foto' : 'Vai alla soluzione',
        { forte: true, grande: true, su: () => ctx.vai(in_corso ? 'soluzione' : !p.figura ? 'figura' : !p.foto.length ? 'foto' : 'soluzione') })));
  }

  function aggiorna(p) {
    const pronta = p.soluzione?.stato === 'pronta' && p.raccolta?.stato === 'pronta';
    officina.hidden = !pronta;
    manca.hidden = pronta;
    if (!pronta) mostraManca(p);
    else apri(p).catch(guaio);
  }

  // --- tastiera, telefono, Claude ----------------------------------------------------------------

  /** Invio e spazio segnano «Messo» ovunque sia il fuoco, salvo in un campo o su un bottone raggiunto con Tab. */
  function tasto(e) {
    if (e.key === 'Tab') daTastiera = true;
    const dove = e.target instanceof Element ? e.target : document.body;
    if (officina.hidden || dove.closest('input, textarea, select, dialog, .pannello-claude') || document.querySelector('dialog[open]')) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') annulla();
    else if (e.ctrlKey || e.metaKey || e.altKey) return;
    else if (e.key === 'Enter' || e.key === ' ') {
      if (daTastiera && dove.closest('button, a, canvas')) return;
      if (e.repeat) return e.preventDefault();      // tenuto premuto non deve segnare mezzo puzzle
      if (gruppo) gruppo.conferma();
      else if (!finale) fatto();
    } else if (e.key === 'Escape') {
      if (gruppo) gruppo.chiudi();
      else if (scelta || detto) {
        daCapo();
        dipingi();
      } else if (mano) mano.torna();
    } else if (gruppo || finale || (daTastiera && dove.closest('canvas'))) return;
    else if (e.key === 'ArrowRight') scorri(1);
    else if (e.key === 'ArrowLeft') scorri(-1);
    else if (e.key === 'Backspace') annulla();
    else if (/^\d$/.test(e.key)) {
      cerca.value = e.key;
      cerca.focus();
    } else return;
    e.preventDefault();
    e.stopPropagation();
  }
  const mouse = () => {
    daTastiera = false;
  };
  addEventListener('keydown', tasto, true);
  addEventListener('pointerdown', mouse, true);
  cerca.addEventListener('input', () => {
    cerca.value = cerca.value.replace(/\D/g, '');
  });
  cerca.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    cerca.value = '';
    cerca.blur();
    daCapo();
    dipingi();
  });
  for (const v of [T, P]) for (const t of ['wheel', 'pointerdown']) v.quadro.addEventListener(t, () => { perno = null; }, { passive: true });
  // cambiata la misura (si è aperto il pannello di Claude) la finestra di caselle si rifà, se non l'ha spostata chi guarda
  const misura = new ResizeObserver(() => {
    if (!perno || !a || gruppo || finale) return;
    perno = null;
    inquadra();
  });
  misura.observe(P.quadro);
  const cade = zonaDiRilascio(radice, { su: ([file]) => file && !officina.hidden && apriMano(file), sopra: (si) => T.e.classList.toggle('riceve', si && !officina.hidden) });

  ctx.su('lavoro', (e) => {
    if (mostraManca.lavoro && !manca.hidden) mostraManca.lavoro(e.lavoro);
    if (pensa && e.lavoro) aChePunto(e.lavoro);
  });
  ctx.su('evidenzia', (e) => {
    if (!montato || officina.hidden || finale) return;
    const validi = e.pezzi.filter((n) => tavolo.pezzi[n - 1]);
    if (validi.length === 1) guarda({ n: validi[0] });
    if (validi.length < 2) return;
    const caselle = validi.map((n) => casellaDi.get(n)).filter((k) => k != null);
    daCapo();
    accanto = { caselle: new Set(caselle), numeri: new Set(validi) };
    detto = { testo: 'In bianco ti mostro ', numeri: validi };
    dipingi();
    mappaT.inquadra({ ids: validi, margine: 1 });
    if (caselle.length) mappaP.inquadra({ ids: caselle, margine: 1.5 });
    perno = null;
  });

  return {
    aggiorna,
    smonta() {
      smontata = true;
      removeEventListener('keydown', tasto, true);
      removeEventListener('pointerdown', mouse, true);
      cade();
      misura.disconnect();
      clearTimeout(festa?.via);
      mano?.distruggi();
      gruppo?.distruggi();
      finale?.togli();
      mappaT?.distruggi();
      mappaP?.distruggi();
    },
  };
}

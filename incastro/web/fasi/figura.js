// La figura del puzzle finito: la foto della scatola, coi quattro angoli del disegno da mettere al loro posto.

import { avanzamento, bottone, cambia, conferma, conta, guaio, h, icona, scrivi, avviso } from '../nucleo.js';
import { immagini, scegli, zona } from '../file.js';
import { Mappa } from '../mappa.js';
import { scatola } from './scatola.js';
import { dalQuadrato, inversa, matrix3d } from '../prospettiva.js';
import { s } from '../sagome.js';

const ANGOLI = ['in alto a sinistra', 'in alto a destra', 'in basso a destra', 'in basso a sinistra'];
const ANELLO = 12;      // raggio delle maniglie: dentro si vede la foto, e le linee si fermano lì
const FRECCE = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
const STRETTA = matchMedia('(max-width: 860px)');
const INCOLLA = /mac/i.test(navigator.platform) ? 'Cmd+V' : 'Ctrl+V';

const distanza = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
const uguali = (a, b) => a.every((p, i) => distanza(p, b[i]) < 0.6);
const tondi = (angoli) => angoli.map((p) => p.map((v) => Math.round(v * 10) / 10));

/** Quattro angoli buoni girano in senso orario senza rientranze: gli altri non si possono raddrizzare. */
function buoni(a) {
  return a.every((p, i) => {
    const q = a[(i + 1) % 4], r = a[(i + 2) % 4];
    return (q[0] - p[0]) * (r[1] - q[1]) - (q[1] - p[1]) * (r[0] - q[0]) > 400;
  });
}

export function monta(radice, ctx) {
  let f = null;                 // la figura come la conosce il server
  let angoli = null;            // quelli che si vedono: a volte più avanti di quelli del server
  let visti = '';               // gli ultimi angoli arrivati dal server
  let mappa = null, immagine = null;
  let presa = -1;               // l'angolo che si sta trascinando
  let miei = false;             // toccati mentre Claude leggeva: i suoi non li sostituiscono
  let leggeva = false, voce = '', animazione = 0, ritoccata = false;

  // --- la scena -----------------------------------------------------------------------------------

  const fuori = s('path', { class: 'fuori', 'fill-rule': 'evenodd' });
  const sotto = s('path', { class: 'sotto' }), linea = s('path', { class: 'linea' });
  const segni = s('svg', { class: 'segni', 'aria-hidden': 'true' }, fuori, sotto, linea);
  const lente = h('canvas', { class: 'lente', hidden: true });
  const maniglie = ANGOLI.map((dove, i) => h('button', { type: 'button', class: 'angolo',
    'aria-label': `Angolo ${dove}. Si sposta con le frecce, con Maiusc di dieci punti.`,
    onpointerdown: (e) => afferra(i, e), onkeydown: (e) => spingi(i, e), onblur: () => { lente.hidden = true; } }));
  const guida = h('div', { class: 'guida attrezzi scuro', role: 'status' });
  const zoom = h('div', { class: 'zoom attrezzi scuro' },
    bottone('Allontana', { icona: 'meno', solo: true, su: () => mappa?.avvicina(1 / 1.6) }),
    bottone('Avvicina', { icona: 'piu', solo: true, su: () => mappa?.avvicina(1.6) }),
    bottone('Vedi tutta la foto', { icona: 'tutto', solo: true, su: () => mappa?.inquadra({ tutto: true }) }));
  const tavolo = h('div', { class: 'tavolo', hidden: true }, segni, maniglie, lente, guida, zoom);

  // la rotella ingrandisce anche quando il puntatore sta su una maniglia
  tavolo.addEventListener('wheel', (e) => {
    if (!mappa || e.target === mappa.tela) return;
    e.preventDefault();
    mappa.tela.dispatchEvent(new WheelEvent('wheel', e));
  }, { passive: false });

  const barra = avanzamento();
  const arrivo = h('div', { class: 'al-centro arrivo', hidden: true }, h('h2', {}, 'Carico l’immagine'), barra);
  const cala = h('p', { class: 'cala', hidden: true });
  const invito = h('div', { class: 'invito', hidden: true },
    h('div', { class: 'parole' },
      h('h1', {}, 'Fammi vedere la scatola'),
      h('p', {}, 'Va bene una foto del coperchio, anche di sbieco, o un’immagine del puzzle finito trovata in rete. '
        + 'Basta che si vedano tutti e quattro gli angoli della figura.'),
      h('div', { class: 'fila' },
        bottone('Scegli l’immagine', { icona: 'immagine', forte: true, grande: true, su: scegliUna }),
        bottone('Scattala con il telefono', { icona: 'telefono', grande: true, su: () => ctx.telefono() })),
      h('p', { class: 'aiuto' }, `Puoi anche trascinarla qui, o incollarla con ${INCOLLA}.`)),
    scatola());
  const scena = h('section', { class: 'scena scuro', 'aria-label': 'La foto della scatola' }, tavolo, invito, arrivo, cala);

  // --- il pannello --------------------------------------------------------------------------------

  const foto = h('img', { alt: 'La figura raddrizzata', draggable: 'false' });
  const dritta = h('div', { class: 'dritta' }, foto);
  const titolo = h('h2', {}), marca = h('p', { class: 'piano' });
  const campo = (nome, vuoto) => h('input', { type: 'text', inputmode: 'numeric', autocomplete: 'off', maxlength: '6',
    placeholder: vuoto, name: nome });
  const campi = { dichiarati: campo('dichiarati', 'per esempio 1000'), righe: campo('righe', 'automatico'),
    colonne: campo('colonne', 'automatico') };
  const dubbio = h('p', { class: 'nota forse', role: 'status', hidden: true });
  const piccola = h('p', { class: 'nota forse', hidden: true }, icona('attenzione'), h('span'));
  const risolto = h('p', { class: 'nota', hidden: true }, icona('info'),
    h('span', {}, 'Il puzzle era già risolto: per tener conto di queste modifiche risolvilo di nuovo.'));
  const rileggi = bottone('Rileggi con Claude', { icona: 'claude', quieto: true, su: async () => {
    miei = false;
    await ctx.post('claude', { compito: 'scatola' });
  } });
  const salvato = h('p', { class: 'minuto piano salvato', role: 'status' });
  const gira = bottone('Gira la figura di un quarto', { icona: 'gira', solo: true,
    su: () => cambiaAngoli([3, 0, 1, 2].map((i) => angoli[i])) });
  const vetrina = h('div', { class: 'vetrina' }, dritta);
  const pannello = h('aside', { class: 'pannello' },
    h('section', { class: 'testa' }, vetrina, h('div', { class: 'letta' }, titolo, gira, marca, salvato)),
    h('section', { class: 'pila numeri' },
      h('label', { class: 'campo' }, h('span', {}, 'Pezzi, come c’è scritto sulla scatola'), campi.dichiarati),
      h('div', { class: 'campi' },
        h('label', { class: 'campo' }, h('span', {}, 'Righe'), campi.righe),
        h('label', { class: 'campo' }, h('span', {}, 'Colonne'), campi.colonne)),
      h('p', { class: 'minuto piano' }, 'Righe e colonne le trovo io. Scrivile solo se le hai contate.'), dubbio),
    piccola, risolto,
    h('section', { class: 'azioni' },
      bottone('Usa tutta l’immagine', { icona: 'tutto', quieto: true, su: () => {
        const { larghezza: L, altezza: A } = f;
        cambiaAngoli([[0, 0], [L, 0], [L, A], [0, A]]);
      } }),
      bottone('Cambia immagine', { icona: 'immagine', quieto: true, su: scegliUna }), rileggi),
    h('footer', {},
      bottone('Vai alle foto', { icona: 'fotocamera', forte: true, grande: true, su: () => ctx.vai('foto') })));

  const banco = h('div', { class: 'banco' }, scena, pannello);
  radice.append(banco);

  // --- un'immagine nuova --------------------------------------------------------------------------

  async function scegliUna() {
    const [file] = await scegli();
    if (file) await metti(file);
  }

  async function metti(file) {
    if (ctx.puzzle.soluzione && !await conferma({
      titolo: 'Cambio la figura?', si: 'Cambia la figura', no: 'Tieni questa', pericolo: true,
      testo: 'Il puzzle è già risolto con questa. Con un’altra immagine la soluzione si perde e va rifatta.' })) return;
    barra.quota(0);
    arrivo.hidden = false;
    try {
      await ctx.carica('figura', file, { avanza: (q) => barra.quota(q * 0.8) });
    } catch (e) {
      guaio(e);
    } finally {
      arrivo.hidden = true;
    }
  }

  function una(file, quanti) {
    if (file.length === 1) return metti(file[0]);
    avviso(file.length ? 'Qui serve una sola immagine: quella della scatola. Le foto dei pezzi si aggiungono dopo.'
      : quanti ? 'Questo file non è un’immagine. Prova con la foto della scatola.'
        : 'Non ho ricevuto nessun file.', { male: true });
    return null;
  }

  const togliZona = zona(scena, {
    su: una,
    sopra: (si) => {
      scrivi(cala, f ? 'Lasciala qui: prende il posto di questa' : 'Lasciala qui');
      cala.hidden = !si;
    },
  });
  const incolla = (e) => {
    const file = immagini(e.clipboardData?.files || []);
    if (!file.length || document.querySelector('dialog[open]')) return;
    e.preventDefault();
    metti(file[0]);
  };
  addEventListener('paste', incolla);

  function nuovaFigura(p) {
    mappa?.distruggi();
    cancelAnimationFrame(animazione);
    presa = -1;
    miei = false;
    lente.hidden = true;
    [angoli, visti] = [p.angoli.map((x) => [...x]), JSON.stringify(p.angoli)];
    immagine = new Image();
    immagine.src = foto.src = p.url;
    immagine.decode().catch(() => {});
    tavolo.classList.add('arriva');
    const { larghezza, altezza } = p;
    mappa = new Mappa(tavolo, { larghezza, altezza, massimo: 8,
      etichetta: 'La foto della scatola. Frecce per spostarsi, più e meno per ingrandire, zero per vederla tutta.',
      strati: [{ id: 'figura', url: () => p.url, livelli: 1, tessera: Math.max(larghezza, altezza), opacita: 1 }] });
    alta = larghezza < 1.2 * altezza;
    margini();
    mappa.su('vista', disponi);
    immagine.addEventListener('load', () => tavolo.classList.remove('arriva'));
  }

  let alta = false;             // la foto è più alta che larga, o quasi

  /** Quanto resta libero attorno alla foto: il posto per la guida, gli attrezzi e mezza maniglia. In una finestra
   *  stretta gli attrezzi stanno di lato se la foto è alta, sotto se è larga: mai sopra a una maniglia. */
  function margini() {
    const stretta = STRETTA.matches;
    zoom.classList.toggle('di-lato', stretta && alta);
    mappa?.bordi(!stretta ? { sopra: 66, destra: 34, sotto: 70, sinistra: 34 }
      : alta ? { sopra: 58, destra: 64, sotto: 22, sinistra: 22 } : { sopra: 58, destra: 22, sotto: 72, sinistra: 22 });
  }
  STRETTA.addEventListener('change', margini);

  // --- gli angoli ---------------------------------------------------------------------------------

  /** Mette linee e maniglie dove la mappa mostra gli angoli adesso. */
  function disponi() {
    const q = angoli.map((p) => mappa.schermo(...p));
    const [x0, y0] = mappa.schermo(0, 0), [x1, y1] = mappa.schermo(f.larghezza, f.altezza);
    maniglie.forEach((m, i) => { m.style.transform = `translate(${q[i][0]}px, ${q[i][1]}px)`; });
    fuori.setAttribute('d', `M${x0} ${y0}H${x1}V${y1}H${x0}ZM${q.map((p) => p.join(' ')).join('L')}Z`);
    const lati = lineeFra(q, ANELLO);
    sotto.setAttribute('d', lati);
    linea.setAttribute('d', lati);
    if (!lente.hidden) mostraLente(+lente.dataset.i, lente.dataset.dito === 'si');
  }

  /** I quattro lati, che si fermano a `vuoto` punti dagli angoli. */
  function lineeFra(q, vuoto) {
    return q.map((a, i) => {
      const b = q[(i + 1) % 4], d = distanza(a, b), [ux, uy] = [(b[0] - a[0]) / d, (b[1] - a[1]) / d];
      return d < 2 * vuoto ? '' : `M${a[0] + ux * vuoto} ${a[1] + uy * vuoto}L${b[0] - ux * vuoto} ${b[1] - uy * vuoto}`;
    }).join('');
  }

  function metteAngolo(i, x, y) {
    const nuovi = angoli.map((p) => [...p]);
    nuovi[i] = [Math.min(Math.max(x, 0), f.larghezza), Math.min(Math.max(y, 0), f.altezza)];
    if (!buoni(nuovi)) return;
    angoli = nuovi;
    disponi();
    raddrizza(false);
  }

  /** L'utente ha toccato gli angoli: da qui comandano i suoi. */
  function toccati() {
    cancelAnimationFrame(animazione);
    miei = leggeva;
    tavolo.classList.add('toccata');
  }

  function afferra(i, e) {
    if (e.button || presa >= 0) return;
    e.preventDefault();
    const m = maniglie[i], dito = e.pointerType === 'touch';
    let { clientX: x, clientY: y, timeStamp: t } = e;
    m.focus({ preventScroll: true, focusVisible: false });
    m.setPointerCapture(e.pointerId);
    toccati();
    presa = i;
    tavolo.classList.add('trascina');
    mostraLente(i, dito);
    const muovi = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      const dx = ev.clientX - x, dy = ev.clientY - y, dt = Math.max(1, ev.timeStamp - t), k = mappa.vista.scala;
      // piano piano l'angolo va più piano del dito: così si arriva al punto esatto anche su una foto enorme
      const freno = Math.min(1, 0.2 + Math.hypot(dx, dy) / dt / 0.4);
      [x, y, t] = [ev.clientX, ev.clientY, ev.timeStamp];
      metteAngolo(i, angoli[i][0] + (dx * freno) / k, angoli[i][1] + (dy * freno) / k);
    };
    const lascia = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      m.removeEventListener('pointermove', muovi);
      m.removeEventListener('lostpointercapture', lascia);
      presa = -1;
      lente.hidden = true;
      tavolo.classList.remove('trascina');
      raddrizza(true);
      salva({ angoli: tondi(angoli) });
    };
    m.addEventListener('pointermove', muovi);
    m.addEventListener('lostpointercapture', lascia);
  }

  function spingi(i, e) {
    if (e.key === 'Escape') maniglie[i].blur();
    const verso = FRECCE[e.key];
    if (!verso || e.ctrlKey || e.metaKey || e.altKey) return;
    e.preventDefault();
    const passo = e.shiftKey ? 10 : 1;
    toccati();
    metteAngolo(i, angoli[i][0] + verso[0] * passo, angoli[i][1] + verso[1] * passo);
    mostraLente(i, false);
    raddrizza(true);
    salva({ angoli: tondi(angoli) }, 700);
  }

  /** Porta gli angoli in un posto nuovo con un movimento breve. */
  function porta(meta) {
    cancelAnimationFrame(animazione);
    const da = angoli, inizio = performance.now(), dura = matchMedia('(prefers-reduced-motion: reduce)').matches ? 1 : 520;
    const passo = (ora) => {
      const t = Math.min(1, (ora - inizio) / dura), q = 1 - (1 - t) ** 3;
      angoli = meta.map((p, i) => p.map((v, k) => da[i][k] + (v - da[i][k]) * q));
      disponi();
      raddrizza(t === 1);
      if (t < 1) animazione = requestAnimationFrame(passo);
    };
    animazione = requestAnimationFrame(passo);
  }

  function cambiaAngoli(nuovi) {
    toccati();
    // girando la figura gli angoli restano dove sono: cambia solo qual è il primo
    if (nuovi.every((p) => angoli.some((q) => distanza(p, q) < 0.01))) {
      angoli = nuovi;
      disponi();
      raddrizza(true);
    } else porta(nuovi);
    salva({ angoli: tondi(nuovi) }, 0);
  }

  // --- la lente -----------------------------------------------------------------------------------

  function mostraLente(i, dito) {
    const D = Math.min(devicePixelRatio || 1, 3), R = STRETTA.matches ? 62 : 80, lato = 2 * R;
    if (lente.width !== lato * D) {
      lente.width = lente.height = lato * D;
      lente.style.width = lente.style.height = `${lato}px`;
    }
    Object.assign(lente.dataset, { i, dito: dito ? 'si' : 'no' });
    lente.hidden = false;
    const q = angoli.map((p) => mappa.schermo(...p)), [x, y] = q[i], { larghezza: L, altezza: A, scala } = mappa.vista;
    // verso il centro della figura, dove c'è posto; col dito sopra, perché sotto c'è la mano
    const [mx, my] = [0, 1].map((k) => q.reduce((t, p) => t + p[k], 0) / 4);
    const via = Math.hypot(mx - x, my - y) || 1, lontano = R + 34;
    let [cx, cy] = dito ? [x, y - lontano - 16] : [x + ((mx - x) / via) * lontano, y + ((my - y) / via) * lontano];
    if (dito && cy < R + 8) [cx, cy] = [x + (mx > x ? 1 : -1) * (lontano + 16), y];
    cx = Math.min(Math.max(cx, R + 8), L - R - 8);
    cy = Math.min(Math.max(cy, R + 8), A - R - 8);
    lente.style.transform = `translate(${cx - R}px, ${cy - R}px)`;

    const g = lente.getContext('2d'), k = Math.min(Math.max(3.4 * scala, 1.5), 8), [px, py] = angoli[i];
    const qui = ([a, b]) => [R + (a - px) * k, R + (b - py) * k], r = angoli.map(qui);
    g.setTransform(D, 0, 0, D, 0, 0);
    g.fillStyle = '#12181b';
    g.fillRect(0, 0, lato, lato);
    g.imageSmoothingEnabled = k < 3;
    if (immagine.complete) g.drawImage(immagine, ...qui([0, 0]), f.larghezza * k, f.altezza * k);
    const giro = new Path2D(`M${r.map((p) => p.join(' ')).join('L')}Z`), attorno = new Path2D(`M0 0H${lato}V${lato}H0Z`);
    attorno.addPath(giro);
    g.fillStyle = 'rgb(18 24 27 / 0.5)';
    g.fill(attorno, 'evenodd');
    const lati = new Path2D(lineeFra(r, 9));
    for (const [tinta, largo] of [['rgb(0 0 0 / 0.55)', 4], ['#ffcf1a', 1.75]]) {
      g.strokeStyle = tinta;
      g.lineWidth = largo;
      g.stroke(lati);
    }
    for (const [tinta, raggio] of [['rgb(0 0 0 / 0.6)', 2.6], ['#ffcf1a', 1.5]]) {
      g.fillStyle = tinta;
      g.beginPath();
      g.arc(R, R, raggio, 0, 7);
      g.fill();
    }
  }

  // --- la figura raddrizzata ----------------------------------------------------------------------

  let nitida = 1;       // quanto è ridotta la foto prima di essere raddrizzata: vicino alla misura finale resta nitida

  function raddrizza(ferma) {
    const lati = angoli.map((p, i) => distanza(p, angoli[(i + 1) % 4]));
    const l = (lati[0] + lati[2]) / 2, a = (lati[1] + lati[3]) / 2;
    // con la griglia si sa la forma giusta; senza, la media dei lati ci va vicino
    const { righe, colonne } = f.righe ? f : ctx.puzzle.soluzione || {}, forma = righe ? colonne / righe : l / a;
    const largo = vetrina.clientWidth;
    if (!largo) return;
    // il riquadro si adatta solo a figura ferma: mentre si trascina il pannello non balla
    if (ferma) vetrina.style.height = `${Math.min(largo / forma, innerHeight / 2 - 160, 290)}px`;
    const L = Math.min(largo, vetrina.clientHeight * forma), A = L / forma;
    Object.assign(dritta.style, { width: `${L}px`, height: `${A}px` });
    if (ferma) {
      nitida = Math.min(1, Math.max(L / l, A / a) * 1.15);
      Object.assign(foto.style, { width: `${f.larghezza * nitida}px`, height: `${f.altezza * nitida}px` });
    }
    const H = inversa(dalQuadrato(angoli.map((p) => p.map((v) => v * nitida))));
    foto.style.transform = matrix3d(H.map((v, i) => (i < 3 ? v * L : i < 6 ? v * A : v)));
    if (!ferma) return;
    const casella = Math.sqrt((l * a) / (f.dichiarati || 1000));
    piccola.hidden = casella >= 14;
    scrivi(piccola.lastChild, `Qui la figura è piccola: ${conta(Math.round(l))} per ${conta(Math.round(a))} punti. `
      + 'Con una foto più grande, o presa più da vicino, trovo meglio il posto dei pezzi.');
  }

  // --- numeri -------------------------------------------------------------------------------------

  const numero = (nome) => {
    const testo = campi[nome].value.replace(/[.\s]/g, '');
    return testo === '' ? null : /^\d+$/.test(testo) ? +testo : NaN;
  };

  /** Che cosa non torna nei numeri scritti; vuoto se va tutto bene. */
  function guasto(finito) {
    const [n, r, c] = ['dichiarati', 'righe', 'colonne'].map(numero);
    if (n !== null && !(n >= 4 && n <= 20000)) return 'Il numero di pezzi non torna: controlla sulla scatola.';
    if ([r, c].some((v) => v !== null && !(v >= 2 && v <= 200))) return 'Righe e colonne devono essere numeri fra 2 e 200.';
    if (finito && (r === null) !== (c === null)) return 'Scrivi sia le righe sia le colonne, oppure nessuna delle due.';
    if (n && r && c && Math.abs(r * c - n) > 0.1 * n) {
      return `${r} righe per ${c} colonne fanno ${conta(r * c)} pezzi, ma sulla scatola ne hai scritti ${conta(n)}.`;
    }
    return '';
  }

  function numeri(finito) {
    const male = guasto(finito), [n, r, c] = ['dichiarati', 'righe', 'colonne'].map(numero);
    dubbio.hidden = !male || !finito;
    cambia(dubbio, icona('attenzione'), h('span', {}, male));
    const cambi = {};
    if (!Number.isNaN(n) && (n === null || (n >= 4 && n <= 20000)) && n !== (f.dichiarati ?? null)) cambi.dichiarati = n;
    const valide = [r, c].every((v) => v === null || (v >= 2 && v <= 200)) && (r === null) === (c === null);
    if (valide && (r !== (f.righe ?? null) || c !== (f.colonne ?? null))) Object.assign(cambi, { righe: r, colonne: c });
    if (Object.keys(cambi).length) salva(cambi, finito ? 0 : 900);
  }

  for (const [nome, c] of Object.entries(campi)) {
    c.addEventListener('input', () => numeri(false));
    // passando dalle righe alle colonne non si è ancora finito di scrivere
    const compagna = { righe: campi.colonne, colonne: campi.righe }[nome];
    c.addEventListener('blur', (e) => numeri(!compagna || e.relatedTarget !== compagna));
    c.addEventListener('keydown', (e) => e.key === 'Enter' && numeri(true));
  }

  // --- salvataggio --------------------------------------------------------------------------------

  let daSalvare = {}, attesa = 0, inVolo = false;

  function salva(cambi, fra = 300) {
    ritoccata = true;
    Object.assign(daSalvare, cambi);
    clearTimeout(attesa);
    attesa = setTimeout(spedisci, fra);
  }

  async function spedisci() {
    clearTimeout(attesa);
    if (inVolo || !Object.keys(daSalvare).length) return;
    const cambi = daSalvare;
    daSalvare = {};
    inVolo = true;
    try {
      await ctx.put('figura', cambi);
      scrivi(salvato, Object.keys(daSalvare).length ? '' : 'Salvato');
    } catch (e) {
      if (e.stato) guaio(e);
      if (e.stato >= 400 && e.stato < 500) scrivi(salvato, '');
      else {
        // non è colpa di quello che c'è scritto: si riprova alla prossima modifica o quando il server torna
        daSalvare = { ...cambi, ...daSalvare };
        scrivi(salvato, 'Non ancora salvato');
        return;
      }
    } finally {
      inVolo = false;
    }
    if (Object.keys(daSalvare).length) spedisci();
  }

  // --- Claude -------------------------------------------------------------------------------------

  function disegnaGuida(p) {
    const legge = p.claude.stato === 'al lavoro' && p.claude.compito === 'scatola';
    if (legge && !leggeva) [miei, voce] = [false, ''];
    leggeva = legge;
    tavolo.classList.toggle('cerca', legge && f.da === 'prova');
    rileggi.hidden = !(ctx.stato?.claude?.trovato && ctx.stato.claude.accesso);
    rileggi.disabled = p.claude.stato === 'al lavoro';
    const testo = legge ? `Claude ${voce ? voce[0].toLowerCase() + voce.slice(1) : 'legge la scatola'}`
      : f.da === 'prova' ? 'Trascina i quattro angoli sugli angoli della figura'
        : f.da === 'claude' ? 'Gli angoli li ha messi Claude. Se uno è fuori posto, trascinalo.' : '';
    guida.hidden = !testo;
    if (guida.dataset.testo === testo) return;
    guida.dataset.testo = testo;
    cambia(guida, icona(legge || f.da === 'claude' ? 'claude' : 'angoli'), h('span', {}, testo),
      legge && bottone('Ferma', { su: () => ctx.post('claude/ferma') }));
  }

  ctx.su('claude', (e) => {
    if (!f) return;
    if (e.evento === 'azione' && e.testo) voce = e.testo;
    disegnaGuida(ctx.puzzle);
  });
  ctx.su('riaperto', spedisci);

  // ------------------------------------------------------------------------------------------------

  const guarda = new ResizeObserver(() => f && raddrizza(true));
  guarda.observe(pannello);

  return {
    aggiorna(p) {
      const prima = f;
      f = p.figura;
      banco.classList.toggle('senza', !f);
      invito.hidden = !!f;
      tavolo.hidden = pannello.hidden = !f;
      if (!f) return;
      if (f.url !== prima?.url) nuovaFigura(f);
      const suoi = JSON.stringify(f.angoli);
      if (suoi !== visti) {
        visti = suoi;
        const occupato = presa >= 0 || inVolo || daSalvare.angoli;
        if (f.da === 'claude' && (miei || presa >= 0)) salva({ angoli: tondi(angoli) });
        else if (!occupato && !uguali(f.angoli, angoli)) porta(f.angoli);
      }
      scrivi(titolo, f.titolo || 'La figura');
      scrivi(marca, f.marca || 'Qui la vedi dritta, come la userò.');
      for (const [nome, c] of Object.entries(campi)) {
        if (document.activeElement !== c && !(nome in daSalvare)) c.value = f[nome] ?? '';
      }
      risolto.hidden = !(ritoccata && p.soluzione?.stato === 'pronta');
      raddrizza(true);
      disegnaGuida(p);
    },
    smonta() {
      removeEventListener('paste', incolla);
      STRETTA.removeEventListener('change', margini);
      togliZona();
      guarda.disconnect();
      cancelAnimationFrame(animazione);
      spedisci();
      mappa?.distruggi();
    },
  };
}

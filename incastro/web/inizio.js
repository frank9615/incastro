// La prima pagina: l'invito a cominciare quando non c'è ancora niente, poi l'elenco dei puzzle.

import { avviso, bottone, cambia, conferma, conta, guaio, h, icona, plurale, quando, scrivi, vai } from './nucleo.js';
import { copertina } from './copertina.js';
import { zona } from './file.js';
import { aPenna, larghezzaPenna, s, taglia } from './sagome.js';

const PASSAGGI = [
  ['La scatola',
    'Fotografa la scatola, o scegli un’immagine del puzzle finito. Così so che figura deve venire.'],
  ['I pezzi',
    'Spargili sul tavolo a faccia in su e fotografali, anche in trenta foto. Le unisco e do un numero a ogni pezzo.'],
  ['Il posto di ognuno',
    'Ti mostro quale pezzo prendere, dove va e come girarlo. Se uno non entra me lo dici e rifaccio i conti.'],
];

// come si apre il terminale, sul computer da cui si guarda
const TERMINALE = /mac/i.test(navigator.platform)
  ? ['Apri il Terminale del Mac', '(tasto Comando e spazio, scrivi «terminale», Invio)']
  : ['Apri il terminale di Windows', '(tasto Windows, scrivi «terminale», Invio)'];

const nomeDi = (p) => p.nome?.trim() || 'Puzzle senza nome';

/** A che punto è, in parole. */
function punto(p) {
  const trovati = plurale(p.pezzi, 'pezzo trovato', 'pezzi trovati'), tutti = conta(p.totale);
  switch (p.fase) {
    case 'figura': return 'Manca la foto della scatola';
    case 'foto': return p.pezzi ? `${trovati} finora` : 'Mancano le foto dei pezzi';
    case 'soluzione': return `${trovati}, ancora da risolvere`;
    case 'finito': return `Finito: ${tutti} pezzi al loro posto`;
    default: return p.fatti ? `${conta(p.fatti)} di ${tutti} pezzi messi` : `Risolto: ${tutti} pezzi da montare`;
  }
}

const AVANTI = { figura: 'Metti la figura', foto: 'Continua con le foto', soluzione: 'Continua', finito: 'Guardalo finito' };
const avanti = (p) => AVANTI[p.fase] || (p.fatti ? 'Continua il montaggio' : 'Comincia il montaggio');

/** Il dorso di un puzzle, per quelli che non hanno ancora una figura. */
function dorso() {
  const t = taglia({ righe: 4, colonne: 6, passo: 50, seme: 21, dritti: ['su', 'giu', 'sinistra', 'destra'] });
  const pezzi = Array.from({ length: 24 }, (_, i) => [Math.floor(i / 6), i % 6]).map(([r, c]) => s('path', {
    d: t.sagoma(r, c), transform: `translate(${t.centro(r, c).join(' ')})` }));
  return s('svg', { class: 'dorso', viewBox: '0 0 300 200', 'aria-hidden': 'true' }, pezzi);
}

const penna = (n) => {
  const alto = 46, largo = alto * larghezzaPenna(n) + 8, viewBox = `${-largo / 2} ${-alto / 2 - 4} ${largo} ${alto + 8}`;
  return s('svg', { width: largo, height: alto + 8, viewBox, 'aria-hidden': 'true' }, aPenna(n, { alto }));
};

export function monta(radice, ctx) {
  const { api } = ctx;
  let modo = null, smetti = null, schede = new Map();
  const dentro = h('div', { class: 'dentro' });
  const qui = h('p', { class: 'cala', hidden: true },
    h('span', {}, icona('immagine'), 'Lascia qui la foto della scatola: comincio un puzzle nuovo'));
  radice.append(dentro, qui);

  // --- puzzle nuovo -----------------------------------------------------------------------------

  async function nuovo(file) {
    const p = await api.post('/api/puzzle', {});
    if (file) {
      try {
        await api.carica(`/api/puzzle/${p.id}/figura`, file);
      } catch (e) {
        await api.del(`/api/puzzle/${p.id}`).catch(() => {});
        throw e;
      }
    }
    vai(`#/p/${p.id}/figura`);
  }

  const togliZona = zona(radice, {
    sopra: (si) => { qui.hidden = !si; },
    async su(file, quanti) {
      if (file.length !== 1) {
        avviso(file.length ? 'Per cominciare serve una sola immagine: quella della scatola. Le foto dei pezzi vengono dopo.'
          : quanti ? 'Questo file non è un’immagine. Prova con la foto della scatola.'
            : 'Non ho ricevuto nessun file.', { male: true });
        return;
      }
      radice.classList.add('arriva');
      try {
        await nuovo(file[0]);
      } catch (e) {
        guaio(e);
      } finally {
        radice.classList.remove('arriva');
      }
    },
  });

  /** L'esempio arriva con le sue foto: a copiarle ci vuole qualche secondo, e il bottone lo dice. */
  function esempio(testo, aspetto) {
    const scritta = h('span', {}, testo);
    const b = bottone(scritta, { icona: 'pezzo', ...aspetto, su: async () => {
      b.style.minWidth = `${b.offsetWidth}px`;
      b.classList.add('prepara');
      scrivi(scritta, 'Preparo le foto…');
      try {
        const p = await api.post('/api/esempio');
        vai(`#/p/${p.id}/foto`);
      } finally {
        b.classList.remove('prepara');
        scrivi(scritta, testo);
      }
    } });
    return b;
  }

  // --- prima volta ------------------------------------------------------------------------------

  function invito({ esempio: conEsempio }) {
    const disegno = h('div', { class: 'disegno', 'aria-hidden': 'true' });
    cambia(dentro, uscita,
      h('section', { class: 'invito' }, disegno,
        h('div', { class: 'parole' },
          h('h1', {}, 'Fotografa i pezzi. ', h('br'), 'Ti dico dove vanno.'),
          h('p', {}, 'Incastro riconosce ogni pezzo sparso sul tavolo, trova il suo posto nella figura della scatola '
            + 'e ti guida, uno alla volta, fino all’ultimo.'),
          h('div', { class: 'fila' },
            bottone('Nuovo puzzle', { icona: 'piu', forte: true, grande: true, su: () => nuovo() }),
            conEsempio && esempio('Prova con un esempio', { grande: true })),
          h('p', { class: 'aiuto' }, h('span', {}, 'Per cominciare puoi anche trascinare qui la foto della scatola. '),
            conEsempio && 'L’esempio è un puzzle da 1000 pezzi già fotografato.'))),
      h('ol', { class: 'passaggi' }, PASSAGGI.map(([titolo, testo], i) => h('li', {}, penna(i + 1),
        h('div', {}, h('h2', {}, titolo), h('p', {}, testo))))),
      posto, piede);
    smetti = copertina(disegno);
  }

  // --- elenco -----------------------------------------------------------------------------------

  // il primo è quello a cui si stava lavorando: sta grande sul tavolo. Gli altri sotto, in file della stessa altezza.
  const tavolo = h('div', { class: 'disegno', 'aria-hidden': 'true' });
  const sulTavolo = h('div', { class: 'sul-tavolo' }), accanto = h('div', { class: 'accanto' });
  const altri = h('ul', { class: 'altri', 'aria-label': 'Altri puzzle' });
  const guardia = h('i', { class: 'guardia', 'aria-hidden': 'true' });
  const testa = h('header', { class: 'testa' }, h('h1', {}, 'I tuoi puzzle'),
    bottone('Nuovo puzzle', { icona: 'piu', forte: true, su: () => nuovo() }));

  const prova = h('p', { class: 'prova' }, 'Vuoi solo vedere come funziona?',
    esempio('Prova con un esempio da 1000 pezzi', { quieto: true }));

  function scheda() {
    const img = h('img', { alt: '', draggable: 'false' });
    const figura = h('a', { class: 'figura', tabindex: '-1', 'aria-hidden': 'true' }, dorso());
    const nome = h('a', {}), tasto = h('a', { class: 'bottone forte grande' });
    const stato = h('p', { class: 'punto' }), ora = h('p', { class: 'minuto piano' });
    const e = { figura, nome, stato, ora, tasto, forma: 1.5 };
    let fonte = '', suo = null;
    img.addEventListener('load', () => {
      e.forma = img.naturalWidth / img.naturalHeight;
      e.misura();
    });
    img.addEventListener('error', () => img.remove());
    e.via = bottone('Elimina', { icona: 'cestino', solo: true, quieto: true, su: () => elimina(suo) });
    e.misura = () => figura.parentElement?.style.setProperty('--forma', e.forma.toFixed(4));
    e.aggiorna = (p) => {
      suo = p;
      figura.href = nome.href = tasto.href = `#/p/${p.id}`;
      scrivi(nome, nomeDi(p));
      scrivi(stato, punto(p));
      scrivi(ora, quando(p.aggiornato).replace(/^./, (c) => c.toUpperCase()));
      scrivi(tasto, avanti(p));
      const nuova = p.figura || '';
      if (nuova === fonte) return;
      fonte = nuova;
      if (!nuova) img.remove();
      else {
        img.src = nuova;
        if (!img.isConnected) figura.append(img);
      }
    };
    return e;
  }

  async function elimina(p) {
    if (!await conferma({ titolo: `Elimino «${nomeDi(p)}»?`, si: 'Elimina', no: 'Tienilo', pericolo: true,
      testo: 'Si cancellano da questo computer le foto, i numeri dei pezzi e il montaggio fatto fin qui. '
        + 'Non si torna indietro.' })) return;
    await api.del(`/api/puzzle/${p.id}`);
    aggiorna({ ...ctx.stato, puzzle: ctx.stato.puzzle.filter((x) => x.id !== p.id) });
  }

  function elenco(puzzle) {
    if (modo !== 'elenco') {
      cambia(dentro, uscita, guardia, testa, h('section', { class: 'in-corso' }, tavolo, sulTavolo, accanto), altri, prova, posto, piede);
      const segna = ([v]) => testa.classList.toggle('scorre', !v.isIntersecting);
      const occhio = new IntersectionObserver(segna, { root: radice });
      occhio.observe(guardia);
      const basta = copertina(tavolo, { sgombro: true });
      smetti = () => {
        occhio.disconnect();
        basta();
      };
    }
    schede = new Map(puzzle.map((p) => [p.id, schede.get(p.id) || scheda()]));
    puzzle.forEach((p) => schede.get(p.id).aggiorna(p));
    const [uno, ...resto] = puzzle.map((p) => p.id), c = schede.get(uno);
    if (accanto.dataset.id !== uno) {
      accanto.dataset.id = uno;
      cambia(sulTavolo, c.figura);
      cambia(accanto, h('h2', {}, c.nome), c.stato, c.ora, h('div', { class: 'fila' }, c.tasto, c.via));
    }
    if (altri.dataset.ordine !== resto.join()) {
      altri.dataset.ordine = resto.join();
      cambia(altri, resto.map((id) => {
        const x = schede.get(id);
        return h('li', {}, x.figura, h('div', { class: 'sotto' }, h('div', {}, h('h3', {}, x.nome), x.stato, x.ora), x.via));
      }));
    }
    altri.hidden = !resto.length;
    schede.forEach((x) => x.misura());
  }

  // --- impostazioni -----------------------------------------------------------------------------

  function interruttore(chiave, testo, si) {
    const i = h('input', { type: 'checkbox', checked: si });
    i.addEventListener('change', async () => {
      try {
        await api.post('/api/impostazioni', { [chiave]: i.checked });
      } catch (e) {
        i.checked = !i.checked;
        guaio(e);
      }
    });
    return h('label', { class: 'interruttore' }, i, testo);
  }

  const uscita = h('div', { class: 'nota uscita', role: 'status', hidden: true }), piede = h('footer', { class: 'piede' });
  let detto = '';

  /** La versione che c'è, quella nuova se ne è uscita una, e se si vuole saperlo. */
  function versioni({ versione, nuova, impostazioni }) {
    const firma = JSON.stringify([versione, nuova, impostazioni.avvisa_versioni]);
    if (firma === detto) return;
    detto = firma;
    uscita.hidden = !nuova;
    if (nuova) {
      cambia(uscita, icona('scarica'), h('span', {}, `È uscita Incastro ${nuova.versione}. Questa è la ${versione}.`),
        h('a', { class: 'bottone', href: nuova.pagina, target: '_blank', rel: 'noreferrer' }, 'Apri la pagina per scaricarla'),
        bottone('Salta questa versione', { quieto: true, su: () => api.post('/api/impostazioni', { versione_saltata: nuova.versione }) }));
    }
    cambia(piede, h('span', {}, `Incastro ${versione}`),
      interruttore('avvisa_versioni', 'Dimmi quando esce una versione nuova', impostazioni.avvisa_versioni),
      h('span', {}, 'Claude e Claude Code sono di Anthropic, che con Incastro non c’entra.'));
  }

  // --- Claude Code ------------------------------------------------------------------------------

  const posto = h('section', { class: 'con-claude', 'aria-label': 'Claude Code' });
  let ultimo = '';

  const comando = () => h('span', { class: 'comando' }, h('code', {}, 'claude'),
    bottone('Copia il comando', { icona: 'copia', solo: true, quieto: true, su: async () => {
      await navigator.clipboard.writeText('claude');
      avviso('Copiato: incollalo nel terminale.');
    } }));

  function claude(st) {
    const c = st?.claude, firma = JSON.stringify([c, st?.impostazioni]);
    if (firma === ultimo) return;
    ultimo = firma;
    posto.hidden = !c;
    if (!c) return;
    posto.classList.toggle('da-fare', !(c.trovato && c.accesso));
    if (c.trovato && c.accesso) {
      cambia(posto, icona('claude'),
        h('div', {}, h('h2', {}, 'Claude Code è collegato'),
          h('p', { class: 'piano' }, [c.versione && `versione ${c.versione}`, c.piano].filter(Boolean).join(', '))),
        h('p', {}, 'Legge la scatola, ricontrolla i pezzi dubbi e risponde alle domande sul puzzle.'),
        interruttore('claude_da_solo', 'Lavora anche senza che glielo chieda', st.impostazioni.claude_da_solo));
      return;
    }
    const pagina = 'claude.com/claude-code';
    const sito = h('a', { href: `https://${pagina}`, target: '_blank', rel: 'noreferrer' }, pagina);
    const passi = c.trovato ? [
      [`${TERMINALE.join(' ')}.`],
      ['Scrivi ', comando(), ' e premi Invio.'],
      ['Fai l’accesso con il tuo account, poi torna qui.'],
    ] : [
      ['Scaricalo da ', sito, ' e installalo.'],
      [`${TERMINALE[0]}, scrivi `, comando(), ' e premi Invio.'],
      ['Fai l’accesso con il tuo account, poi torna qui.'],
    ];
    cambia(posto, icona('claude'),
      h('div', {}, h('h2', {}, c.trovato ? 'A Claude Code manca l’accesso' : 'Claude Code non è su questo computer'),
        h('p', { class: 'piano' }, 'Incastro funziona anche senza. Con Claude, però, la scatola la legge lui e i pezzi '
          + 'dubbi li ricontrolla lui.'),
        c.errore && h('p', { class: 'nota forse' }, icona('attenzione'), h('span', {}, c.errore))),
      h('div', {}, h('ol', {}, passi.map((x) => h('li', {}, h('span', {}, x)))),
        bottone('Ricontrolla', { icona: 'riprova', su: async () => aggiorna(await api.get('/api/stato')) })));
  }

  // ----------------------------------------------------------------------------------------------

  function aggiorna(st) {
    if (!st) return;
    const nuovoModo = st.puzzle.length ? 'elenco' : 'invito';
    if (modo !== nuovoModo) {
      smetti?.();
      smetti = null;
      radice.classList.toggle('vuoto', nuovoModo === 'invito');
    }
    prova.hidden = !st.esempio;
    if (nuovoModo === 'elenco') elenco(st.puzzle);
    else if (modo !== 'invito') invito(st);
    modo = nuovoModo;
    versioni(st);
    claude(st);
  }

  return {
    aggiorna,
    smonta() {
      togliZona();
      smetti?.();
    },
  };
}

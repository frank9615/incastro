// Come fotografare i pezzi, prima della prima foto. I disegni usano la figura della scatola dell'utente, tagliata a
// pezzi: quello che si vede è già il suo tavolo. Finché la figura non c'è, un paesaggio disegnato.

import { h } from '../nucleo.js';
import { s, taglia } from '../sagome.js';
import { paesaggio } from './scatola.js';

const TAVOLO = '#33424a', TAVOLO_CHIARO = '#3d4d56';

/** Segni a penna sul bordo bianco delle stampe: va bene, non va bene. */
const SI = 'M1 8.2C2.4 9.4 3.8 11.2 4.7 13 6.9 8.3 10.2 4 14.4.8';
const NO = 'M1.4 1.6C5 4.9 8.4 8.600 11.800 12.900M12.300 1.100C8.300 4.500 4.500 8.500.9 13.100';

let serie = 0;

/** Il puzzle dell'utente tagliato in pezzi grandi: `pezzo(k, x, y, gradi)` ne mette uno sul tavolo. */
function fustella(figura, passo) {
  const verticale = figura && figura.altezza > figura.larghezza, [righe, colonne] = verticale ? [6, 5] : [5, 6];
  const foglio = taglia({ righe, colonne, passo, seme: 23 }), L = colonne * passo, A = righe * passo;
  const nome = `c${++serie}`, tagli = new Map();
  const quadro = figura ? { href: figura.href, width: L * 1.06, height: A * 1.06, preserveAspectRatio: 'xMidYMid slice' } : null;
  const defs = s('defs', {}, !figura && s('g', { id: `${nome}p`, transform: `scale(${L * 1.06} ${A * 1.06})` }, paesaggio(nome)));
  return {
    defs,
    pezzo(k, x, y, gradi = 0, { dorso = false } = {}) {
      // presi qua e là per la figura, così i colori sono diversi
      const n = (k * 11) % (righe * colonne), i = Math.floor(n / colonne), j = n % colonne;
      const d = foglio.sagoma(i, j), [cx, cy] = foglio.centro(i, j), id = `${nome}-${n}`;
      if (!tagli.has(n)) {
        tagli.set(n, id);
        defs.append(s('clipPath', { id }, s('path', { d })));
      }
      const dove = { x: -cx - L * 0.03, y: -cy - A * 0.03 };
      return s('g', { transform: `translate(${x} ${y})` },
        s('path', { class: 'sotto', d, transform: `translate(${passo * 0.035} ${passo * 0.07}) rotate(${gradi})` }),
        s('g', { transform: `rotate(${gradi})` },
          dorso ? s('path', { class: 'dorso', d })
            : s('g', { 'clip-path': `url(#${id})` },
              figura ? s('image', { ...quadro, ...dove }) : s('use', { href: `#${nome}p`, ...dove })),
          s('path', { class: 'filo', d })));
    },
  };
}

/** Una foto stampata, col bordo bianco e il segno a penna. `dentro` si disegna da 0,0 a largo,alto. */
function stampa(x, y, gradi, largo, alto, segno, ...dentro) {
  const b = 5, sotto = 21;
  return s('g', { class: segno === NO ? 'stampa no' : 'stampa', transform: `translate(${x} ${y}) rotate(${gradi})` },
    s('rect', { class: 'ombra', x: -b + 2, y: -b + 5, width: largo + 2 * b, height: alto + b + sotto, rx: 2 }),
    s('rect', { class: 'carta', x: -b, y: -b, width: largo + 2 * b, height: alto + b + sotto, rx: 2 }),
    s('svg', { width: largo, height: alto, viewBox: `0 0 ${largo} ${alto}` }, dentro),
    s('path', { class: 'segno', d: segno, transform: `translate(${largo - 17} ${alto + 3.5}) rotate(${-gradi})` }));
}

const piano = (largo, alto, colore = TAVOLO) => s('rect', { width: largo, height: alto, fill: colore });

function staccati(figura) {
  const f = fustella(figura, 30);
  return s('svg', { viewBox: '0 0 330 158' }, f.defs,
    stampa(16, 22, -4, 124, 92, NO, piano(124, 92),
      f.pezzo(3, 30, 30, 14), f.pezzo(8, 55, 43, -32), f.pezzo(5, 42, 64, 70), f.pezzo(6, 95, 26, 20, { dorso: true }),
      f.pezzo(12, 93, 66, -8), f.pezzo(14, 113, 53, 50)),
    stampa(150, 14, 2, 164, 118, SI, piano(164, 118),
      f.pezzo(3, 27, 28, 14), f.pezzo(8, 73, 32, -32), f.pezzo(5, 121, 25, 70), f.pezzo(2, 36, 81, 100),
      f.pezzo(12, 86, 87, -8), f.pezzo(14, 136, 78, 50)));
}

function unColore(figura) {
  const f = fustella(figura, 30), quadri = `q${++serie}`;
  const sparsi = [[1, 30, 27, -20], [4, 76, 34, 44], [9, 125, 26, 160], [7, 32, 80, 76], [10, 84, 84, -58], [13, 134, 80, 12]];
  const tovaglia = s('pattern', { id: quadri, width: 22, height: 22, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(8)' },
    s('rect', { width: 22, height: 22, fill: '#e8ecec' }), s('rect', { width: 11, height: 22, fill: '#5f7fae', opacity: 0.55 }),
    s('rect', { width: 22, height: 11, fill: '#5f7fae', opacity: 0.55 }));
  f.defs.append(tovaglia);
  return s('svg', { viewBox: '0 0 330 158' }, f.defs,
    stampa(16, 26, 3.5, 124, 92, NO, piano(124, 92, `url(#${quadri})`),
      sparsi.map(([k, x, y, g]) => f.pezzo(k, x * 0.76, y * 0.78, g))),
    stampa(152, 13, -1.5, 164, 118, SI, piano(164, 118), sparsi.map(([k, x, y, g]) => f.pezzo(k, x, y, g))));
}

/** Il tavolo visto di lato dall'alto: il telefono in piano, quello che riprende, e la foto fatta prima. */
function sovrapposte(figura) {
  const f = fustella(figura, 27), W = 128, H = 92, passo = (W * 2) / 3;
  const M = [0.92, 0.2, -0.42, 0.53], alto = 92;       // dal piano del tavolo al disegno, e a che altezza sta il telefono
  const punto = (x, y, z = 0) => [M[0] * x + M[2] * y + 62, M[1] * x + M[3] * y + 96 - z];
  const giro = (...p) => `M${p.map((q) => punto(...q).map((v) => v.toFixed(1)).join(' ')).join('L')}Z`;
  const sparsi = [[2, 16, 20, 10], [5, 52, 26, -40], [8, 96, 16, 30], [3, 28, 66, 80], [9, 70, 70, -14], [12, 112, 62, 58],
    [6, 142, 26, -70], [10, 184, 18, 22], [1, 154, 72, 120], [13, 198, 66, -30], [4, 224, 32, 48]];
  const [x0, x1] = [passo, passo + W], lente = [passo + W / 2 - 9, H / 2, alto];
  const [lx, ly] = punto(...lente), telefono = [passo + W / 2 - 15, H / 2 - 5];
  const lastra = (a, b, dx, dy, z) => giro([a - dx, b - dy, z], [a + dx, b - dy, z], [a + dx, b + dy, z], [a - dx, b + dy, z]);
  const raggi = [[x0, 0], [x1, 0], [x1, H], [x0, H]].map(([x, y]) => punto(x, y).map((v) => v.toFixed(1)));
  return s('svg', { class: 'alto', viewBox: '0 0 330 206' }, f.defs,
    s('path', { d: giro([-26, -22], [248, -22], [248, H + 20], [-26, H + 20]), fill: TAVOLO_CHIARO }),
    s('g', { transform: `matrix(${M.join(' ')} 62 96)` }, sparsi.map(([k, x, y, g]) => f.pezzo(k, x, y, g))),
    s('path', { class: 'comune', d: giro([x0, 0], [W, 0], [W, H], [x0, H]) }),
    s('path', { class: 'fatta', d: giro([0, 0], [W, 0], [W, H], [0, H]) }),
    raggi.map((q, i) => s('path', { class: 'raggio', d: `M${lx.toFixed(1)} ${ly.toFixed(1)}L${q.join(' ')}L${raggi[(i + 1) % 4].join(' ')}Z` })),
    s('path', { class: 'ora', d: giro([x0, 0], [x1, 0], [x1, H], [x0, H]) }),
    s('path', { class: 'spessore', d: lastra(...telefono, 33, 17, alto - 4) }),
    s('path', { class: 'telefono', d: lastra(...telefono, 33, 17, alto) }),
    s('path', { class: 'schermo', d: lastra(...telefono, 28, 14, alto) }),
    s('g', { transform: `matrix(${M.map((v) => v * 0.42).join(' ')} ${punto(telefono[0] - 27, telefono[1] - 19.4, alto).join(' ')})` },
      sparsi.map(([k, x, y, g]) => x > x0 + 10 && x < x1 - 8 && f.pezzo(k, x - x0, y, g))));
}

/** I vassoi, coi pezzi numerati uno dopo l'altro. */
function vassoi(figura) {
  const f = fustella(figura, 27);
  const uno = (x, y, gradi, sparsi, da) => s('g', { transform: `translate(${x} ${y}) rotate(${gradi})` },
    s('rect', { class: 'ombra', x: 2, y: 5, width: 146, height: 116, rx: 12 }),
    s('rect', { class: 'orlo', width: 146, height: 116, rx: 12 }), s('rect', { class: 'fondo', x: 7, y: 7, width: 132, height: 102, rx: 7 }),
    sparsi.map(([k, a, b, g], i) => [f.pezzo(k, a, b, g), s('g', { transform: `translate(${a} ${b}) rotate(${-gradi})` },
      s('rect', { class: 'targa', x: -8.5, y: -8.5, width: 17, height: 17, rx: 4 }),
      s('text', { class: 'cifra', y: 4.6 }, String(da + i)))]));
  return s('svg', { viewBox: '0 0 330 150' }, f.defs,
    uno(14, 18, -3, [[3, 34, 34, 20], [8, 80, 32, -40], [12, 114, 60, 74], [5, 42, 80, 130], [14, 82, 82, 10]], 1),
    uno(172, 12, 2, [[2, 32, 36, -60], [7, 76, 30, 24], [10, 114, 42, 100], [13, 46, 80, -12], [1, 98, 82, 48]], 6));
}

const CONSIGLI = [
  ['Staccati e a faccia in su', 'Nessuno deve toccarne un altro, e il disegno deve stare in vista.', staccati],
  ['Su un piano di un colore solo', 'Diverso dai pezzi: un tavolo scuro, un lenzuolo. Le tovaglie a quadri confondono.', unColore],
  ['Dall’alto, un terzo sopra l’altra', 'Tieni il telefono in piano sopra i pezzi. Ogni foto riprende un terzo di quella prima: così le '
    + 'unisco. Luce diffusa, senza sole diretto.', sovrapposte],
  ['Se il tavolo è piccolo, usa dei vassoi', 'Riempine uno, fotografalo e mettilo da parte così com’è, poi passa al prossimo. '
    + 'Ognuno resta un gruppo a sé.', vassoi],
];

/** `figura`: { href, larghezza, altezza } della scatola raddrizzata, o null. */
export function consigli(figura) {
  return h('div', { class: 'consigli' },
    h('header', {},
      h('h1', {}, 'Fotografa i pezzi, poi lasciali dove sono'),
      h('p', {}, 'Dalle foto ogni pezzo prende un numero, che vale finché resta in quel posto. '
        + 'Da lì si muove solo per andare nel puzzle.')),
    h('ol', {}, CONSIGLI.map(([titolo, testo, disegno]) => {
      const e = disegno(figura);
      e.setAttribute('aria-hidden', 'true');
      return h('li', {}, h('div', {}, h('h2', {}, titolo), h('p', {}, testo)), e);
    })));
}

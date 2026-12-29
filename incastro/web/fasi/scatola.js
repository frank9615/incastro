// Il coperchio di una scatola fotografato di sbieco, coi quattro angoli già segnati: fa vedere che cosa serve.

import { applica, dalQuadrato } from '../prospettiva.js';
import { s } from '../sagome.js';

const COPERCHIO = [[106, 66], [446, 40], [530, 344], [52, 384]];        // come lo vede la macchina fotografica
const FIGURA = [[0.045, 0.06], [0.955, 0.06], [0.955, 0.8], [0.045, 0.8]];      // dove sta il disegno, in parti di coperchio
const SPESSORE = 38, ANELLO = 11;

/** Il disegno sulla scatola: monti, luna e bosco, tutto con l'inchiostro di un colore solo. In parti di figura. */
const PIANI = [
  ['#7f95cf', 0.52, [[0.05, 0.13], [0.21, 0.2], [0.35, 0.09], [0.52, 0.24], [0.7, 0.11], [0.88, 0.19]]],
  ['#4a65b8', 0.68, [[0.1, 0.17], [0.3, 0.08], [0.46, 0.16], [0.63, 0.06], [0.82, 0.2], [0.97, 0.12]]],
  ['#27418f', 0.86, [[0.14, 0.08], [0.38, 0.13], [0.6, 0.05], [0.79, 0.1]]],
];
const ALBERI = [[0.07, 0.3], [0.13, 0.24], [0.19, 0.33], [0.74, 0.27], [0.8, 0.36], [0.87, 0.29], [0.93, 0.38]];

const tondo = (x, y, r, forma) => Array.from({ length: 48 }, (_, i) => {
  const a = (i / 48) * 2 * Math.PI;
  return [x + r * Math.cos(a), y + r * Math.sin(a) * forma];
});

function monte(base, cime) {
  const punti = [[0, 1], [0, base]];
  for (let x = 0; x <= 1.0001; x += 0.0125) {
    punti.push([x, base - cime.reduce((t, [cx, alta]) => Math.max(t, alta - Math.abs(x - cx) * 1.1 * (0.9 + alta)), 0)]);
  }
  return [...punti, [1, 1]];
}

/** Il paesaggio in un quadrato di lato 1. `sul(punti)` ne fa un tracciato: di suo lo lascia dritto. `nome`: per gli
 *  id, che nella pagina devono essere unici. */
export function paesaggio(nome, sul = (punti) => `M${punti.map((p) => p.map((v) => v.toFixed(4)).join(' ')).join('L')}Z`) {
  const albero = (x, alto) => [0, 1, 2].map((k) => {
    const y = 1 - alto + (k * alto) / 3.4, w = 0.012 + k * 0.009;
    return sul([[x, y], [x + w, y + alto * 0.4], [x - w, y + alto * 0.4]]);
  }).join('');
  return s('g', { class: 'paesaggio' },
    s('linearGradient', { id: `${nome}cielo`, x1: 0, y1: 0, x2: 0, y2: 1 },
      s('stop', { offset: 0, 'stop-color': '#27408f' }), s('stop', { offset: 0.72, 'stop-color': '#a9b9e2' })),
    s('path', { d: sul([[0, 0], [1, 0], [1, 1], [0, 1]]), fill: `url(#${nome}cielo)` }),
    s('path', { d: sul(tondo(0.68, 0.23, 0.062, 1.5)), fill: '#eef2f2' }),
    PIANI.map(([tinta, base, cime]) => s('path', { d: sul(monte(base, cime)), fill: tinta })),
    s('path', { d: ALBERI.map(([x, alto]) => albero(x, alto)).join(''), fill: '#15235a' }));
}

export function scatola() {
  const dalFoglio = dalQuadrato(COPERCHIO);
  const lungo = (punti, H) => `M${punti.map((p) => applica(H, p).map((v) => v.toFixed(1)).join(' ')).join('L')}Z`;
  const angoli = FIGURA.map((p) => applica(dalFoglio, p)), figura = dalQuadrato(angoli);

  const [tl, , br, bl] = COPERCHIO, basso = ([x, y]) => [x + (x < 300 ? 5 : -5), y + SPESSORE];
  const lati = angoli.map((a, i) => {
    const b = angoli[(i + 1) % 4], d = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const u = [(b[0] - a[0]) / d, (b[1] - a[1]) / d].map((v) => v * ANELLO);
    return `M${a[0] + u[0]} ${a[1] + u[1]}L${b[0] - u[0]} ${b[1] - u[1]}`;
  }).join('');
  const piatto = lungo([[0, 0], [1, 0], [1, 1], [0, 1]], dalFoglio);
  const fianco = `M${[bl, br, basso(br), basso(bl)].map((p) => p.join(' ')).join('L')}Z`;

  return s('svg', { class: 'scatola', viewBox: '44 28 494 402', 'aria-hidden': 'true' },
    s('defs', {}, s('filter', { id: 'morbida', x: '-20%', y: '-20%', width: '140%', height: '150%' },
      s('feGaussianBlur', { stdDeviation: 13 }))),
    s('path', { class: 'ombra', filter: 'url(#morbida)', transform: 'translate(10 34)',
      d: `M${[tl, COPERCHIO[1], basso(br), basso(bl)].map((p) => p.join(' ')).join('L')}Z` }),
    s('path', { class: 'fianco', d: fianco }), s('path', { class: 'coperchio', d: piatto }),
    paesaggio('scatola', (punti) => lungo(punti, figura)),
    // la fascia col nome e il numero dei pezzi
    s('path', { class: 'scritta', d: lungo([[0.045, 0.855], [0.36, 0.855], [0.36, 0.89], [0.045, 0.89]], dalFoglio)
      + lungo([[0.045, 0.915], [0.24, 0.915], [0.24, 0.94], [0.045, 0.94]], dalFoglio) }),
    s('path', { class: 'marchio', d: lungo([[0.8, 0.85], [0.955, 0.85], [0.955, 0.945], [0.8, 0.945]], dalFoglio) }),
    s('path', { class: 'sotto', d: lati }), s('path', { class: 'linea', d: lati }),
    angoli.map(([cx, cy]) => ['sotto', 'linea'].map((classe) => s('circle', { class: classe, cx, cy, r: ANELLO }))));
}

// Il tavolo della prima pagina: la pagina è il cartone di un puzzle quasi finito, visto dal dorso, e dove finisce
// si vede il tavolo. La prima volta ci stanno i pezzi sciolti, numerati in fila come fa l'app, e cinque prendono il
// loro posto; dopo ci sta il puzzle a cui si sta lavorando.

import { h } from './nucleo.js';
import { aPenna, larghezzaPenna, s, taglia } from './sagome.js';

const RIGHE = 6, COLONNE = 14, SU = 1, PRIMA = 2;   // il foglio comincia una riga sopra e due colonne prima del disegno

// Righe e colonne contate dal filo del tavolo; `a` e `da` sono centri sul tavolo, in lati di pezzo; angoli in gradi.
// Sul tavolo i numeri sono dritti (li ha visti così la foto), quindi nel puzzle finito ognuno porta il suo storto a
// modo suo.
const FERMI = [
  [-1, -1, 9, 0], [-1, 0, 15, 0], [-1, 1, 71, 0], [0, -1, 812, 200], [0, 0, 57, -95], [1, -1, 344, 84],
  [2, -1, 6, -20], [2, 0, 590, 172], [3, -1, 975, -78], [3, 0, 128, 12], [3, 1, 703, 96],
  [4, -1, 41, 0], [4, 0, 266, -168], [4, 1, 88, 24], [4, 2, 519, -92], [4, 4, 930, 98], [4, 5, 14, -14],
  [4, 6, 655, 180], [4, 7, 402, 80], [4, 8, 77, -30], [4, 9, 118, 160], [4, 10, 840, -88], [4, 11, 23, 10],
];
const ARRIVANO = [
  { r: 1, c: 0, n: 231, da: [1.42, 1.62], gira: 38 },
  { r: 3, c: 2, n: 275, da: [3.34, 3.1], gira: -64 },
  { r: 2, c: 1, n: 234, da: [6.25, 1.55], gira: 112 },
  { r: 0, c: 1, n: 190, da: [3.6, -0.35], gira: -27 },
  { r: 4, c: 3, n: 277, da: [6.5, 3.05], gira: 71 },
];
const SPARSI = [
  { r: 1, c: 2, n: 232, a: [2.92, 1.5], gira: -38 }, { r: 2, c: 4, n: 233, a: [4.6, 1.2], gira: 80 },
  { r: 3, c: 4, n: 276, a: [4.95, 2.86], gira: 33 }, { r: 1, c: 6, n: 191, a: [5.32, -0.32], gira: -16 },
  { r: 2, c: 7, n: 235, a: [7.8, 1.3], gira: -108 }, { r: 3, c: 7, n: 278, a: [8.1, 2.95], gira: 18 },
  { r: 0, c: 7, n: 192, a: [6.95, -0.2], gira: -52 }, { r: 1, c: 8, n: 193, a: [8.7, -0.3], gira: 60 },
  { r: 2, c: 9, n: 236, a: [9.4, 1.5], gira: 100 }, { r: 3, c: 10, n: 279, a: [9.75, 3.05], gira: -24 },
  { r: 1, c: 11, n: 194, a: [10.4, -0.1], gira: 40 }, { r: 2, c: 11, n: 237, a: [11, 1.6], gira: 12 },
];

// col puzzle in corso il tavolo è sgombro: resta solo il taglio del cartone, a sinistra e sotto
const TAGLIO = [];
for (let r = -SU; r < RIGHE - SU; r++) TAGLIO.push([r, -1]);
for (let c = 0; c < COLONNE - PRIMA; c++) TAGLIO.push([RIGHE - SU - 1, c]);

const DURATA = 2100, OGNI = 1150, ATTESA = 900;
let vista = false;      // chi torna all'elenco trova il disegno già finito

/** Riempie `radice` (che ha già la sua misura, `--filo-tavolo` e `--file`) e restituisce la funzione per smettere.
 *  Con `sgombro` niente pezzi: solo il tavolo e il cartone attorno. */
export function copertina(radice, { sgombro = false } = {}) {
  const calma = sgombro || matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fermi = sgombro ? TAGLIO : FERMI, arrivano = sgombro ? [] : ARRIVANO, sparsi = sgombro ? [] : SPARSI;
  let animazioni = [], ultima = '';

  function disegna(fermo) {
    animazioni.forEach((a) => a.cancel());
    animazioni = [];
    const W = radice.clientWidth, H = radice.clientHeight;
    if (!W || !H) return;
    const stile = getComputedStyle(radice), misura = (nome) => parseFloat(stile.getPropertyValue(nome));
    const filo = (misura('--filo-tavolo') / 100) * W, passo = H / misura('--file');
    const dritti = sgombro ? ['giu', 'sinistra'] : [];
    const foglio = taglia({ righe: RIGHE, colonne: COLONNE, passo, seme: 11, dritti });
    const x0 = filo - PRIMA * passo, y0 = H - (RIGHE - SU) * passo;
    const posto = (r, c) => {
      const [x, y] = foglio.centro(r, c + PRIMA);
      return [x + x0, y + y0];
    };
    const sagoma = (r, c) => foglio.sagoma(r + SU, c + PRIMA);
    const numero = (r, c, n, angolo) => {
      const q = foglio.spazio(r + SU, c + PRIMA, larghezzaPenna(n), { angolo, grande: 0.25 });
      return s('g', { transform: `translate(${q.x.toFixed(1)} ${q.y.toFixed(1)}) rotate(${angolo})` },
        aPenna(n, { alto: q.alto }));
    };
    const faccia = (r, c, n, angolo) => [s('path', { class: 'faccia', d: sagoma(r, c) }),
      s('path', { class: 'luce', d: sagoma(r, c), transform: 'translate(.8 1)' }), numero(r, c, n, angolo)];
    const alzo = Math.max(2, passo * 0.028);

    // il tavolo e il foglio di cartone, che gli fa ombra
    const bordi = s('g', {}), ombre = s('g', {}), piani = s('g', {});
    for (const [r, c, n, a] of fermi) {
      const [x, y] = posto(r, c);
      if (x - passo > W) continue;
      bordi.append(s('path', { class: 'bordo', d: sagoma(r, c), transform: `translate(${x} ${y + alzo})` }));
      ombre.append(s('path', { d: sagoma(r, c), transform: `translate(${x + alzo * 1.6} ${y + alzo * 2.6})` }));
      piani.append(s('g', { transform: `translate(${x} ${y})` },
        sgombro ? s('path', { class: 'liscia', d: sagoma(r, c) }) : faccia(r, c, n, a)));
    }
    const appoggi = arrivano.map(({ r, c }) => {
      const [x, y] = posto(r, c);
      return s('g', { opacity: fermo ? 1 : 0 },
        s('path', { class: 'ombra', filter: 'url(#sfuma)', d: sagoma(r, c),
          transform: `translate(${x + alzo * 1.6} ${y + alzo * 2.6})` }),
        s('path', { class: 'bordo', d: sagoma(r, c), transform: `translate(${x} ${y + alzo})` }));
    });
    const sciolti = s('g', {});
    for (const { r, c, n, a, gira } of sparsi) {
      const x = filo + a[0] * passo, y = y0 + a[1] * passo, d = sagoma(r, c), t = `rotate(${gira})`;
      if (x - passo > W) continue;
      ombre.append(s('path', { d, transform: `translate(${x + alzo * 1.2} ${y + alzo * 2.2}) ${t}` }));
      sciolti.append(s('path', { class: 'bordo', d, transform: `translate(${x} ${y + alzo}) ${t}` }),
        s('g', { transform: `translate(${x} ${y}) ${t}` }, faccia(r, c, n, -gira)));
    }
    const dentro = `M${filo - passo * 0.5} ${-passo}H${W + passo}V${H - passo * 0.5}H${filo - passo * 0.5}Z`;
    const quadro = s('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` },
      s('defs', {},
        s('pattern', { id: 'cartone', width: 384, height: 384, patternUnits: 'userSpaceOnUse' },
          s('image', { href: '/web/cartone.webp', width: 384, height: 384 })),
        s('filter', { id: 'sfuma', x: '-10%', y: '-10%', width: '120%', height: '125%' },
          s('feGaussianBlur', { stdDeviation: alzo * 1.1 })),
        s('clipPath', { id: 'sul-tavolo' }, s('path', { d: dentro }))),
      s('path', { class: 'tavolo', d: dentro }),
      s('g', { 'clip-path': 'url(#sul-tavolo)' },
        s('g', { class: 'ombra', filter: 'url(#sfuma)' }, ombre), bordi, appoggi, sciolti),
      piani);

    // quelli che si muovono stanno in elementi loro: si spostano senza ridisegnare niente
    const mobili = arrivano.map(({ r, c, n, da, gira }) => {
      const [x, y] = posto(r, c), lato = passo * 1.8, d = sagoma(r, c), viewBox = `${-lato / 2} ${-lato / 2} ${lato} ${lato}`;
      const foglietto = (classe, ...figli) => s('svg', { class: classe, width: lato, height: lato, viewBox }, ...figli);
      const ombra = foglietto('ombra', s('path', { d })), bordo = foglietto('', s('path', { class: 'bordo', d }));
      const sopra = foglietto('', faccia(r, c, n, -gira));
      const misure = { left: `${x - lato / 2}px`, top: `${y - lato / 2}px`, width: `${lato}px`, height: `${lato}px` };
      const e = h('div', { class: 'mobile', style: misure }, ombra, bordo, sopra);
      return { e, ombra, bordo, sopra, gira, dx: filo + da[0] * passo - x, dy: y0 + da[1] * passo - y };
    });
    radice.replaceChildren(quadro, ...mobili.map((m) => m.e));

    mobili.forEach(({ e, ombra, bordo, sopra, gira, dx, dy }, i) => {
      if (fermo) {
        ombra.style.opacity = bordo.style.opacity = 0;
        return;
      }
      // si alza, viaggia girando, si ferma sopra il suo posto e scende
      const tempo = { duration: DURATA, delay: ATTESA + i * OGNI, fill: 'both' };
      const muovi = (chi, tappe) => animazioni.push(chi.animate(tappe, tempo));
      const viaggia = 'cubic-bezier(0.5, 0.05, 0.15, 1)', scende = 'cubic-bezier(0.5, 0, 0.8, 0.6)';
      const giro = (x, y, gradi, scala = 1) => `translate(${x}px, ${y}px) rotate(${gradi}deg) scale(${scala})`;
      const basso = [alzo, alzo * 2.2], alto = [alzo * 5, alzo * 9];
      muovi(e, [
        { transform: giro(dx, dy, 0), offset: 0 },
        { transform: giro(dx, dy, 0), offset: 0.1, easing: viaggia },
        { transform: giro(0, 0, 0), offset: 0.85 },
        { transform: giro(0, 0, 0), offset: 1 }]);
      muovi(sopra, [
        { transform: giro(0, 0, gira), offset: 0, easing: 'ease-out' },
        { transform: giro(0, 0, gira, 1.06), offset: 0.12, easing: viaggia },
        { transform: giro(0, 0, 0, 1.06), offset: 0.86, easing: scende },
        { transform: giro(0, 0, 0), offset: 0.96 },
        { transform: giro(0, 0, 0), offset: 1 }]);
      muovi(bordo, [
        { transform: giro(0, alzo, gira), opacity: 1, offset: 0, easing: 'ease-out' },
        { transform: giro(0, alzo, gira, 1.06), opacity: 1, offset: 0.12, easing: viaggia },
        { transform: giro(0, alzo, 0, 1.06), opacity: 1, offset: 0.86, easing: scende },
        { transform: giro(0, alzo, 0), opacity: 1, offset: 0.95 },
        { transform: giro(0, alzo, 0), opacity: 0, offset: 0.98 },
        { transform: giro(0, alzo, 0), opacity: 0, offset: 1 }]);
      muovi(ombra, [
        { transform: giro(...basso, gira), opacity: 0.6, offset: 0, easing: 'ease-out' },
        { transform: giro(...alto, gira, 1.06), opacity: 0.34, offset: 0.12, easing: viaggia },
        { transform: giro(...alto, 0, 1.06), opacity: 0.34, offset: 0.86, easing: scende },
        { transform: giro(...basso, 0), opacity: 0.6, offset: 0.95 },
        { transform: giro(...basso, 0), opacity: 0, offset: 0.98 },
        { transform: giro(...basso, 0), opacity: 0, offset: 1 }]);
      const compare = { duration: 70, delay: tempo.delay + DURATA * 0.93, fill: 'both' };
      animazioni.push(appoggi[i].animate([{ opacity: 0 }, { opacity: 1 }], compare));
      if (i === mobili.length - 1) animazioni.at(-1).finished.then(() => { vista = true; }, () => {});
    });
  }

  const guarda = new ResizeObserver(() => {
    const ora = `${radice.clientWidth}x${radice.clientHeight}`;
    if (ora === ultima) return;
    disegna(calma || vista || ultima !== '');
    ultima = ora;
  });
  guarda.observe(radice);
  return () => {
    guarda.disconnect();
    animazioni.forEach((a) => a.cancel());
    vista ||= !sgombro;
  };
}

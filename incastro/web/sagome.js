// Pezzi di puzzle disegnati per le schermate d'ingresso: il taglio della fustella e i numeri a penna.

const SVG = 'http://www.w3.org/2000/svg';

/** Come h() di nucleo.js, ma per gli elementi SVG. */
export function s(tag, attributi, ...figli) {
  const e = document.createElementNS(SVG, tag);
  for (const [nome, valore] of Object.entries(attributi || {})) {
    if (valore != null && valore !== false) e.setAttribute(nome, valore);
  }
  for (const f of figli.flat(Infinity)) if (f != null && f !== false) e.append(f);
  return e;
}

/** Numeri a caso che non cambiano mai: lo stesso seme dà sempre lo stesso disegno. */
export function caso(seme) {
  let a = seme >>> 0;
  const uno = () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  uno.tra = (basso, alto) => basso + (alto - basso) * uno();
  return uno;
}

// --- taglio --------------------------------------------------------------------------------------

/** Un lato con la linguetta, da (0,0) a (1,0), che sporge verso y > 0. Collo stretto, testa tonda larga quasi
 *  il doppio, spalle appena curve: sono le proporzioni dei puzzle veri, e nessuna è uguale a un'altra.
 *  `a0` e `a1`: quanto è storta la linea di taglio nei due nodi. Restituisce tratti [p0, c0, c1, p1]. */
function linguetta(a0, a1, r) {
  const c = r.tra(0.45, 0.55), collo = r.tra(0.165, 0.2) / 2, alta = r.tra(0.3, 0.345);
  const testa = r.tra(0.315, 0.355) / 2, base = r.tra(0.05, 0.075), cb = c + r.tra(-0.022, 0.022);
  const b0 = testa * r.tra(0.95, 1.05), b1 = testa * r.tra(0.95, 1.05);
  const h0 = base + (alta - base) * r.tra(0.47, 0.54), h1 = base + (alta - base) * r.tra(0.47, 0.54);
  const P = [[0, 0], [c - collo, base], [cb - b0, h0], [cb, alta], [cb + b1, h1], [c + collo, base], [1, 0]];
  const m0 = 2 * (c - collo), m1 = 2 * (1 - c - collo);
  const esce = [[m0, m0 * a0], [0, 1.5 * (h0 - base)], [0, 1.657 * (alta - h0)],
    [1.657 * b1, 0], [0, -1.3 * (h1 - base)], [0, -0.34]];
  const entra = [[0, 0.34], [0, 1.3 * (h0 - base)], [1.657 * b0, 0],
    [0, -1.657 * (alta - h1)], [0, -1.5 * (h1 - base)], [m1, m1 * a1]];
  return esce.map((e, i) => [P[i], [P[i][0] + e[0] / 3, P[i][1] + e[1] / 3],
    [P[i + 1][0] - entra[i][0] / 3, P[i + 1][1] - entra[i][1] / 3], P[i + 1]]);
}

const due = (v) => Math.round(v * 10) / 10;

/** Un foglio tagliato in righe x colonne pezzi di lato `passo`. `dritti`: quali bordi del foglio sono lisci
 *  ('su', 'giu', 'sinistra', 'destra'); gli altri proseguono. Restituisce la sagoma di ogni pezzo come tracciato
 *  SVG centrato sulla sua casella, e il centro della casella nel foglio. */
export function taglia({ righe, colonne, passo, seme = 1, dritti = [] }) {
  const r = caso(seme);
  const liscio = (lato) => dritti.includes(lato);
  const lisciaRiga = (i) => (i === 0 && liscio('su')) || (i === righe && liscio('giu'));
  const lisciaColonna = (j) => (j === 0 && liscio('sinistra')) || (j === colonne && liscio('destra'));
  const nodi = [], storti = [];
  for (let i = 0; i <= righe; i++) {
    for (let j = 0; j <= colonne; j++) {
      const x = j + (lisciaColonna(j) ? 0 : r.tra(-0.035, 0.035)), y = i + (lisciaRiga(i) ? 0 : r.tra(-0.035, 0.035));
      nodi.push([x * passo, y * passo]);
      storti.push([r.tra(-0.07, 0.07), r.tra(-0.07, 0.07)]);
    }
  }
  const n = (i, j) => i * (colonne + 1) + j;
  const lato = (a, b, asse, dritto) => {
    const [A, B] = [nodi[a], nodi[b]], d = [B[0] - A[0], B[1] - A[1]];
    if (dritto) return [[A, A, B, B]];
    const verso = r() < 0.5 ? 1 : -1;
    return linguetta(verso * storti[a][asse], verso * storti[b][asse], r).map((t) => t.map(([x, y]) => [
      A[0] + x * d[0] - verso * y * d[1], A[1] + x * d[1] + verso * y * d[0]]));
  };
  const orizzontali = [], verticali = [];
  for (let i = 0; i <= righe; i++) {
    for (let j = 0; j < colonne; j++) orizzontali.push(lato(n(i, j), n(i, j + 1), 0, lisciaRiga(i)));
  }
  for (let i = 0; i < righe; i++) {
    for (let j = 0; j <= colonne; j++) verticali.push(lato(n(i, j), n(i + 1, j), 1, lisciaColonna(j)));
  }
  const giralo = (l) => l.map((t) => [...t].reverse()).reverse();
  const centro = (i, j) => [(j + 0.5) * passo, (i + 0.5) * passo];
  /** il giro intorno a un pezzo, in senso orario, con l'origine al centro della casella */
  const giro = (i, j) => {
    const [cx, cy] = centro(i, j);
    return [...orizzontali[i * colonne + j], ...verticali[i * (colonne + 1) + j + 1],
      ...giralo(orizzontali[(i + 1) * colonne + j]), ...giralo(verticali[i * (colonne + 1) + j])]
      .map((t) => t.map(([x, y]) => [x - cx, y - cy]));
  };
  return {
    righe, colonne, passo, centro,
    sagoma(i, j) {
      const tratti = giro(i, j), p = ([x, y]) => `${due(x)} ${due(y)}`;
      const passi = tratti.map(([a, b, c, d]) => (a === b ? `L${p(d)}` : `C${p(b)} ${p(c)} ${p(d)}`));
      return `M${p(tratti[0][0])}${passi.join('')}Z`;
    },
    /** Dove scrivere un numero largo `largo` volte la sua altezza, girato di `angolo` gradi: più grande che si può
     *  senza finire su un incavo, più vicino che si può al centro. */
    spazio(i, j, largo, { angolo = 0, grande = 0.27 } = {}) {
      const g = (angolo * Math.PI) / 180, cos = Math.cos(g), sen = Math.sin(g);
      const bordo = giro(i, j).flatMap(([a, b, c, d]) => [0, 0.2, 0.4, 0.6, 0.8].map((t) => {
        const u = 1 - t;
        const [x, y] = [0, 1].map((k) => u ** 3 * a[k] + 3 * u * u * t * b[k] + 3 * u * t * t * c[k] + t ** 3 * d[k]);
        return [x * cos + y * sen, y * cos - x * sen];      // il pezzo visto da chi scrive
      }));
      const prove = [];
      for (let y = -0.24; y <= 0.241; y += 0.04) {
        for (let x = -0.24; x <= 0.241; x += 0.04) prove.push([x * passo, y * passo]);
      }
      prove.sort((p, q) => Math.hypot(...p) - Math.hypot(...q));
      let alto = grande * passo, libero = null;
      for (; alto > 0.13 * passo && !libero; alto *= 0.92) {
        const w = (alto * largo) / 2 + 0.07 * passo, h = alto / 2 + 0.07 * passo;
        libero = prove.find(([x, y]) => bordo.every(([a, b]) => Math.abs(a - x) > w || Math.abs(b - y) > h));
        if (libero) break;
      }
      const [x, y] = libero || [0, 0];
      return { x: x * cos - y * sen, y: x * sen + y * cos, alto, angolo };
    },
  };
}

// --- penna ---------------------------------------------------------------------------------------

/** Le cifre come si scrivono a mano, un tratto dopo l'altro, alte 16. */
const CIFRE = {
  0: [9.6, 'M5.6.5C2.2.1.3 4.2.4 8.6c.1 4.2 1.7 7.2 4.5 7.1 3.1-.1 4.7-4 4.6-8C9.4 3.8 8 .9 5.6.5c-.8-.1-1.5.1-2.1.6'],
  1: [5.4, 'M.5 5.3C2.3 4.1 3.9 2.4 4.9.4c-.1 5.1-.3 10.2-.4 15.4'],
  2: [9.4, 'M.7 3.9C1 1.7 2.7.3 4.9.4c2.4.1 3.9 1.7 3.7 3.9-.3 3.3-4.3 6.6-8 10.9 2.8-.5 5.7-.4 8.7 0'],
  3: [9, 'M1 2.2C2.1.9 3.6.3 5.1.4c2.1.1 3.3 1.5 3.1 3.3-.2 2.1-2.1 3.4-4.5 3.6 3.1-.1 5.3 1.5 5.2 4'
    + '-.1 2.7-2.4 4.5-5 4.4-1.6-.1-2.8-.7-3.6-1.8'],
  4: [9.8, 'M5.4.5C4.3 4.2 2.6 7.5.5 10.5c3-.3 6-.3 9-.1M7.2 6.6c-.3 3.1-.5 6.1-.6 9.2'],
  5: [9.2, 'M8.6.7C6.5 1 4.4 1 2.3.8 2 2.8 1.7 4.9 1.2 6.9c1.3-.8 2.7-1.2 4-1 2.4.3 3.8 2.1 3.6 4.7'
    + '-.2 3-2.4 5.1-5 5-1.5-.1-2.6-.7-3.4-1.8'],
  6: [9, 'M7.2.5C4 2.3 1.3 5.8.7 9.7c-.5 3.4 1.1 6 3.9 5.9 2.5-.1 4.2-2 4.1-4.4-.1-2.2-1.6-3.7-3.6-3.6'
    + '-2.1.1-3.8 1.7-4.4 3.8'],
  7: [9, 'M.6 1c2.7.4 5.4.3 8.2-.2C6.7 5.1 4.8 9.9 3.8 15.7M2.4 8.2c1.7-.3 3.5-.4 5.3-.3'],
  8: [9.2, 'M7.7 2.6C6.9 1 5.6.3 4.3.5 2.6.8 1.6 2.2 1.8 3.9c.5 3 6.4 3.9 6.7 7.6.2 2.4-1.5 4.2-3.9 4.1'
    + '-2.4-.1-4-1.7-3.8-3.8.3-3.4 6.3-4.8 7-7.9.1-.5.1-.9-.1-1.3'],
  9: [8.8, 'M8.2 4.7C7.9 2.1 6.5.4 4.5.5 2.2.6.7 2.6.8 4.9c.1 2.2 1.5 3.5 3.4 3.4 2-.1 3.6-1.5 4-3.6.1 3.9-.7 7.6-2.3 11'],
};

const STACCO = 2.6;

const largoDi = (testo) => [...testo].reduce((t, c) => t + CIFRE[c][0] + STACCO, -STACCO);

/** Quanto è largo un numero rispetto alla sua altezza. */
export const larghezzaPenna = (numero) => (largoDi(String(numero)) + 1.4) / 17.4;

/** Un numero scritto a penna, centrato sull'origine, alto `alto`. Sotto a quelli che capovolti ne diventano un
 *  altro (6 e 9, 68 e 89) ci va la riga, come si fa sul cartone. */
export function aPenna(numero, { alto = 40, seme = Number(numero), riga = true } = {}) {
  const r = caso(seme * 7919 + 13), testo = String(numero), largo = largoDi(testo);
  let x = -largo / 2;
  const segni = [...testo].map((c) => {
    const [w, d] = CIFRE[c];
    const storto = `translate(${due(x)} ${due(r.tra(-0.5, 0.5) - 8)}) rotate(${due(r.tra(-3, 3))})`;
    x += w + STACCO;
    return s('path', { d, transform: `${storto} scale(${r.tra(0.96, 1.04).toFixed(2)})` });
  });
  if (riga && /^[0689]*[69][0689]*$/.test(testo)) {
    const curva = `c${due(largo * 0.3)}-.7 ${due(largo * 0.6)}-.5 ${due(largo - 0.8)}-.2`;
    segni.push(s('path', { d: `M${due(-largo / 2 + 0.4)} 11${curva}` }));
  }
  return s('g', { class: 'penna', transform: `scale(${(alto / 16).toFixed(3)})` }, segni);
}

// Il palco della soluzione: il tavolo visto dall'alto, i pezzi che si accendono mentre si lavora e, alla
// fine, il volo di tutti i pezzi verso il loro posto.
//
// I pezzi si ritagliano una volta sola dalle tessere del tavolo in un'unica tela di appoggio (`ritagli`): poi
// ogni fotogramma è soltanto un elenco di copie, e mille pezzi restano a 60 fotogrammi al secondo.

import { h } from '../nucleo.js';

const BUIO = 500;           // ms: la luce si spegne sul legno e resta sui pezzi
const PARTENZE = 2650;      // ms fra la prima e l'ultima partenza
const VOLO = 1150;          // ms che ogni pezzo passa in aria
const LAMPO = 260;          // ms di luce quando un pezzo arriva
const MARGINE = 26;         // punti liberi attorno al tavolo
const LARGO_MASSIMO = 4096; // punti di lato delle tele di appoggio

const fra = (a, b, t) => a + (b - a) * t;
const chiuso = (t) => Math.max(0, Math.min(1, t));
const morbido = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
export const senzaMoto = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Baricentro e superficie di una sagoma [x, y, x, y...]. */
export function baricentro(p) {
  let a = 0, x = 0, y = 0;
  for (let i = 0, j = p.length - 2; i < p.length; j = i, i += 2) {
    const v = p[j] * p[i + 1] - p[i] * p[j + 1];
    a += v;
    x += (p[j] + p[i]) * v;
    y += (p[j + 1] + p[i + 1]) * v;
  }
  return Math.abs(a) < 1 ? { x: p[0], y: p[1], area: 0 } : { x: x / (3 * a), y: y / (3 * a), area: Math.abs(a) / 2 };
}

const mediana = (v) => (v.length ? [...v].sort((a, b) => a - b)[v.length >> 1] : 1);

/** Quanti punti del puzzle finito vale un punto del tavolo: le due immagini hanno scale diverse. */
export function rapporto(tavolo, montato) {
  return mediana(montato.caselle.filter((c) => c.n && c.g != null && tavolo.pezzi[c.n - 1]).slice(0, 200).map((c) => {
    const a = baricentro(tavolo.pezzi[c.n - 1].p).area;
    return a ? Math.sqrt(baricentro(c.p).area / a) : 1;
  }));
}

const tela = (w, hh) => Object.assign(document.createElement('canvas'), { width: Math.max(1, w), height: Math.max(1, hh) });

/** Tutte le tessere di un livello in una tela sola. Quelle che non arrivano restano scure. */
export async function livello(scena, liv, url) {
  const q = 2 ** liv, w = Math.ceil(scena.larghezza / q), hh = Math.ceil(scena.altezza / q), T = scena.tessera;
  const intera = tela(w, hh), c = intera.getContext('2d');
  const attese = [];
  for (let y = 0; y * T < hh; y++) {
    for (let x = 0; x * T < w; x++) {
      const im = new Image();
      im.src = url(liv, x, y);
      attese.push(im.decode().then(() => c.drawImage(im, x * T, y * T), () => null));
    }
  }
  await Promise.all(attese);
  return intera;
}

/** Il turno di partenza: dal bordo verso il centro, girando in tondo, come si monta davvero. */
function turni(montato) {
  const { righe: R, colonne: C } = montato;
  const posto = (k) => {
    const r = Math.floor(k / C), c = k % C, a = Math.min(r, c, R - 1 - r, C - 1 - c);
    const w = C - 1 - 2 * a, hh = R - 1 - 2 * a;
    const passo = r === a ? c - a : c === C - 1 - a ? w + r - a : r === R - 1 - a ? w + hh + (C - 1 - a - c) : 2 * w + hh + (R - 1 - a - r);
    return a * 1e5 + passo;
  };
  return montato.caselle.map((c, k) => k).sort((a, b) => posto(a) - posto(b));
}

export class Palco {
  constructor(radice) {
    this.tela = h('canvas', { class: 'palco', 'aria-hidden': 'true' });
    this.c = this.tela.getContext('2d');
    radice.append(this.tela);
    this.tavolo = this.legno = this.ritagli = null;
    this.quota = null;          // null: il tavolo com'è; 0..1: al buio, coi pezzi accesi fin lì
    this.luce = 1;              // quanto si vede il legno
    this.accesi = 0;
    this.volo = null;
    this.fondo = getComputedStyle(document.documentElement).getPropertyValue('--tavolo').trim() || '#222b30';
    this._occhio = new ResizeObserver(() => this._misura());
    this._occhio.observe(this.tela);
    this._misura();
  }

  distruggi() {
    this._occhio.disconnect();
    cancelAnimationFrame(this._giro);
    this.volo?.fine();
    this.morto = true;
    for (const t of [this.tela, this.legno, this.ritagli, this.ombre, this.posati]) if (t) t.width = t.height = 1;
    this.tela.remove();
  }

  _misura() {
    const w = this.tela.clientWidth, hh = this.tela.clientHeight;
    if (!w || !hh) return;
    this.punti = Math.min(devicePixelRatio || 1, 2);
    this.w = w;
    this.h = hh;
    this.tela.width = Math.round(w * this.punti);
    this.tela.height = Math.round(hh * this.punti);
    if (this.tavolo) this._inquadra();
    this.volo?.misura();
    this._chiedi();
  }

  /** Il tavolo intero al centro del palco: `s` punti dello schermo per ogni punto del tavolo. */
  _inquadra() {
    const { larghezza: w, altezza: hh } = this.tavolo, m = Math.min(MARGINE, this.w / 20);
    const s = Math.min((this.w - 2 * m) / w, (this.h - 2 * m) / hh);
    this.vista = { s, x: (this.w - w * s) / 2, y: (this.h - hh * s) / 2 };
  }

  /** Carica il tavolo e ritaglia i pezzi. `url(livello, x, y)`: una tessera. `grande`: quanto sarà grande il
   *  lato di un pezzo sullo schermo, in punti veri: decide da quale livello ritagliare. */
  async carica(scena, url, grande) {
    const lato = mediana(scena.pezzi.map((p) => Math.sqrt(baricentro(p.p).area))) || scena.casella;
    const utile = Math.max(grande * this.punti, 8);
    let liv = scena.livelli - 1;
    while (liv > 1 && lato / 2 ** liv < 1.25 * utile) liv--;
    while (Math.max(scena.larghezza, scena.altezza) / 2 ** liv > 6500) liv++;
    const intera = await livello(scena, liv, url);
    if (this.morto) return;
    this._ritaglia(scena, intera, liv, Math.min(1, utile / (lato / 2 ** liv)) / 2 ** liv);
    // il legno serve solo da fondo: basta grande come lo schermo
    const k = Math.min(1, 2200 / intera.width);
    this.legno = tela(Math.round(intera.width * k), Math.round(intera.height * k));
    const c = this.legno.getContext('2d');
    c.imageSmoothingQuality = 'high';
    c.drawImage(intera, 0, 0, this.legno.width, this.legno.height);
    intera.width = intera.height = 1;
    this.tavolo = scena;
    this._misura();
    this._inquadra();
    this._chiedi();
  }

  /** Ogni pezzo scontornato, in fila su una tela sola; accanto la stessa tela in ombra. */
  _ritaglia(scena, intera, liv, scala) {
    const aria = 4, q = 2 ** liv;
    const voci = scena.pezzi.map((p, i) => {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let j = 0; j < p.p.length; j += 2) {
        x0 = Math.min(x0, p.p[j]); x1 = Math.max(x1, p.p[j]);
        y0 = Math.min(y0, p.p[j + 1]); y1 = Math.max(y1, p.p[j + 1]);
      }
      const b = baricentro(p.p);
      return { i, x0, y0, w: Math.ceil((x1 - x0) * scala) + 2 * aria, h: Math.ceil((y1 - y0) * scala) + 2 * aria, b };
    });
    const largo = Math.min(LARGO_MASSIMO, Math.ceil(Math.sqrt(voci.reduce((t, v) => t + v.w * v.h, 0) * 1.12)) + 64);
    let x = 0, y = 0, alta = 0;
    for (const v of [...voci].sort((a, b) => b.h - a.h)) {
      if (x + v.w > largo) {
        x = 0;
        y += alta;
        alta = 0;
      }
      v.sx = x;
      v.sy = y;
      x += v.w;
      alta = Math.max(alta, v.h);
    }
    this.ritagli = tela(largo, y + alta);
    const c = this.ritagli.getContext('2d');
    c.imageSmoothingQuality = 'high';
    for (const v of voci) {
      const p = scena.pezzi[v.i].p;
      c.save();
      c.setTransform(scala, 0, 0, scala, v.sx + aria - v.x0 * scala, v.sy + aria - v.y0 * scala);
      c.beginPath();
      for (let j = 0; j < p.length; j += 2) c.lineTo(p[j], p[j + 1]);
      c.closePath();
      c.clip();
      const m = 4 * q, u = Math.max(0, v.x0 - m), w = Math.max(0, v.y0 - m);
      const dx = Math.min(scena.larghezza - u, v.w / scala + 2 * m), dy = Math.min(scena.altezza - w, v.h / scala + 2 * m);
      c.drawImage(intera, u / q, w / q, dx / q, dy / q, u, w, dx, dy);
      c.restore();
      // il perno del pezzo dentro il suo ritaglio
      v.px = aria + (v.b.x - v.x0) * scala;
      v.py = aria + (v.b.y - v.y0) * scala;
    }
    this.ombre = tela(this.ritagli.width, this.ritagli.height);
    const o = this.ombre.getContext('2d');
    o.filter = `brightness(0) blur(${Math.max(1, scala * scena.casella * 0.07).toFixed(1)}px)`;
    o.drawImage(this.ritagli, 0, 0);
    this.voci = voci;
    this.scala = scala;
  }

  /** Il tavolo com'è (null), oppure al buio coi pezzi accesi fino a `quota`. */
  mostra(quota) {
    this.quota = quota;
    this._chiedi();
  }

  /** Fa volare ogni pezzo nella sua casella. `vista` dà { s, x, y }: come si vedrà il puzzle finito quando
   *  il volo sarà finito. La promessa arriva in fondo quando tutto è a posto, o subito dopo `salta()`. */
  vola(montato, vista) {
    this.volo?.fine();
    const k = rapporto(this.tavolo, montato), N = montato.caselle.length;
    const pezzi = [];
    turni(montato).forEach((casella, turno) => {
      const q = montato.caselle[casella], v = q.n && q.g != null && this.voci[q.n - 1];
      if (!v) return;
      const b = baricentro(q.p);
      pezzi.push({ v, b, g: (q.g * Math.PI) / 180, parte: BUIO * 0.6 + (turno / N) * PARTENZE + Math.random() * 160,
        piega: 0.1 + Math.random() * 0.08, dura: VOLO * (0.88 + Math.random() * 0.24) });
    });
    const fermi = new Set(this.voci.map((v) => v.i));
    for (const p of pezzi) fermi.delete(p.v.i);
    return new Promise((bene) => {
      const volo = this.volo = {
        pezzi, k, avanzati: this.voci.filter((v) => fermi.has(v.i)), inizio: 0, prove: 0, salta: false,
        ultimo: Math.max(0, ...pezzi.map((p) => p.parte + p.dura)),
        fine: () => {
          if (this.volo !== volo) return;
          this.volo = null;
          bene();
        },
        misura: () => {
          volo.vista = vista();
          this.posati = tela(this.tela.width, this.tela.height);
          volo.pose = pezzi.map((p) => this._pose(p, volo));
          for (const p of pezzi) p.posato = false;
        },
      };
      volo.misura();
      this._chiedi();
    });
  }

  salta() {
    if (this.volo) this.volo.salta = true;
  }

  /** Da dove parte e dove arriva un pezzo, in punti veri della tela. */
  _pose({ v, b }, { vista: a, k }) {
    const d = this.punti, t = this.vista;
    return { x0: (v.b.x * t.s + t.x) * d, y0: (v.b.y * t.s + t.y) * d, s0: (t.s * d) / this.scala,
      x1: (b.x * a.s + a.x) * d, y1: (b.y * a.s + a.y) * d, s1: (a.s * k * d) / this.scala };
  }

  _chiedi() {
    if (!this._giro && !this.morto) this._giro = requestAnimationFrame((t) => this._gira(t));
  }

  _gira(ora) {
    this._giro = 0;
    if (this.morto || !this.w) return;
    const passo = Math.min(1, (ora - (this._ultimo || ora)) / 1000);
    this._ultimo = ora;
    let ancora = false;
    const c = this.c;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, this.tela.width, this.tela.height);
    if (this.volo) ancora = this._disegnaVolo(ora);
    else if (this.tavolo) {
      const versoLuce = this.quota == null ? 1 : 0.3;
      const versoAccesi = this.quota == null ? 0 : this.quota * this.voci.length;
      const f = 1 - Math.exp(-passo * 5);
      this.luce = Math.abs(versoLuce - this.luce) < 0.004 ? versoLuce : fra(this.luce, versoLuce, f);
      this.accesi = Math.abs(versoAccesi - this.accesi) < 0.4 ? versoAccesi : fra(this.accesi, versoAccesi, f);
      ancora = this.luce !== versoLuce || this.accesi !== versoAccesi;
      this._disegnaTavolo();
    }
    if (ancora) this._chiedi();
    else this._ultimo = 0;
  }

  /** La foto del tavolo. Dove nessuna foto arriva è quasi nera: «lighten» la fonde col fondo del palco. */
  _legno(luce) {
    const { c, punti: d, vista: t, tavolo } = this, { width: w, height: hh } = this.tela;
    // in due metà: se si copre tutto in un colpo il browser butta quello che c'è sotto, prove comprese
    c.fillStyle = this.fondo;
    c.fillRect(0, 0, w, hh >> 1);
    c.fillRect(0, hh >> 1, w, hh);
    if (luce <= 0) return;
    c.globalAlpha = luce;
    c.globalCompositeOperation = 'lighten';
    c.imageSmoothingQuality = 'high';
    c.drawImage(this.legno, t.x * d, t.y * d, tavolo.larghezza * t.s * d, tavolo.altezza * t.s * d);
    c.globalCompositeOperation = 'source-over';
    c.globalAlpha = 1;
  }

  _disegnaTavolo() {
    this._legno(this.luce);
    if (this.quota == null && this.luce === 1) return;
    const { c, punti: d, vista: t } = this, s = (t.s * d) / this.scala;
    for (const v of this.voci) {
      const a = chiuso(this.accesi - v.i);
      if (!a) break;
      c.globalAlpha = a;
      c.setTransform(s, 0, 0, s, (v.b.x * t.s + t.x) * d - v.px * s, (v.b.y * t.s + t.y) * d - v.py * s);
      c.drawImage(this.ritagli, v.sx, v.sy, v.w, v.h, 0, 0, v.w, v.h);
    }
    c.globalAlpha = 1;
    c.setTransform(1, 0, 0, 1, 0, 0);
  }

  _copia(da, v, x, y, s, g) {
    const co = Math.cos(g) * s, se = Math.sin(g) * s;
    this.c.setTransform(co, se, -se, co, x, y);
    this.c.drawImage(da, v.sx, v.sy, v.w, v.h, -v.px, -v.py, v.w, v.h);
  }

  _disegnaVolo(ora) {
    const volo = this.volo;
    // i primi fotogrammi sono una prova generale che nessuno vede, a tavolo fermo: la scheda grafica prepara
    // tele e passaggi, e il volo parte senza singhiozzi
    if (volo.prove < 3) {
      volo.prove++;
      volo.inizio = ora;
      for (const t of [120, 400, 800, 1500, 2600]) this._dipingi(t, true);
    }
    const t = volo.salta ? volo.ultimo + LAMPO + 1 : ora - volo.inizio;
    this._dipingi(t, false);
    if (t <= volo.ultimo + LAMPO) return true;
    this.luce = 0;
    volo.fine();
    return false;
  }

  /** Il volo `t` millisecondi dopo la partenza. In prova chi arriva non si posa. */
  _dipingi(t, prova) {
    const { volo, c, punti: d, vista: q } = this, posati = this.posati.getContext('2d');
    this._legno(this.luce * (1 - morbido(chiuso(t / BUIO))));

    // chi un posto non ce l'ha resta sul tavolo e si spegne
    const resta = 1 - chiuso((t - BUIO * 0.6 - PARTENZE * 0.5) / 900), s = (q.s * d) / this.scala;
    if (resta > 0) {
      c.globalAlpha = resta * 0.55;
      for (const { b, ...v } of volo.avanzati) this._copia(this.ritagli, v, (b.x * q.s + q.x) * d, (b.y * q.s + q.y) * d, s, 0);
      c.globalAlpha = 1;
    }
    const aria = [], lampi = [];
    volo.pezzi.forEach((p, i) => {
      const e = volo.pose[i], u = (t - p.parte) / p.dura;
      if (u <= 0) this._copia(this.ritagli, p.v, e.x0, e.y0, e.s0, 0);
      else if (u < 1) aria.push([p, e, u]);
      else {
        const f = 1 - (t - p.parte - p.dura) / LAMPO;
        if (f > 0) lampi.push([p, e, f]);
        if (p.posato || prova) return;
        p.posato = true;
        const co = Math.cos(p.g) * e.s1, se = Math.sin(p.g) * e.s1;
        posati.setTransform(co, se, -se, co, e.x1, e.y1);
        posati.drawImage(this.ritagli, p.v.sx, p.v.sy, p.v.w, p.v.h, -p.v.px, -p.v.py, p.v.w, p.v.h);
      }
    });
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.drawImage(this.posati, 0, 0);

    // un lampo dove un pezzo è appena entrato
    c.globalCompositeOperation = 'lighter';
    for (const [p, e, f] of lampi) {
      c.globalAlpha = f * 0.38;
      this._copia(this.ritagli, p.v, e.x1, e.y1, e.s1, p.g);
    }
    c.globalCompositeOperation = 'source-over';

    // in aria: prima tutte le ombre, poi i pezzi; piegano tutti dalla stessa parte, come in un vortice
    const volanti = aria.map(([p, e, u]) => {
      const m = morbido(u), alto = Math.sin(Math.PI * u), dx = e.x1 - e.x0, dy = e.y1 - e.y0, k = Math.sin(Math.PI * m) * p.piega;
      return { p, alto, x: e.x0 + dx * m - dy * k, y: e.y0 + dy * m + dx * k, s: fra(e.s0, e.s1, m) * (1 + 0.32 * alto), g: p.g * m };
    });
    for (const o of volanti) {
      c.globalAlpha = 0.34 * o.alto;
      this._copia(this.ombre, o.p.v, o.x + o.alto * 5 * d, o.y + o.alto * 11 * d, o.s, o.g);
    }
    c.globalAlpha = 1;
    for (const o of volanti) this._copia(this.ritagli, o.p.v, o.x, o.y, o.s, o.g);
    c.setTransform(1, 0, 0, 1, 0, 0);
  }
}

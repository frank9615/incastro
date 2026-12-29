// Il visore di immagini enormi: tessere come nelle mappe e, sopra, le sagome dei pezzi col loro numero.
//
// Tutto si misura in punti del livello 0 dell'immagine. Disegna la scheda grafica (WebGL 2), così mille
// contorni costano quanto uno; dove manca, un disegnatore in 2D fa le stesse cose più piano. Si disegna solo
// quando qualcosa cambia: a riposo non gira niente. L'interfaccia è in docs/contratto.md, sezione «Mappa».

const PASSAGGIO = 80;       // ms: con che passo velo, maschere e opacità vanno al valore nuovo
const ARRIVO = 180;         // ms: dissolvenza di una tessera appena arrivata
const SLANCIO = 325;        // ms: quanto si trascina lo slancio dopo aver lasciato
const INSIEME = 5;          // tessere chieste insieme: le connessioni con l'app sono sei, una è degli eventi
const TOCCO = 600;          // ms: oltre, non è più un tocco
const DOPPIO = 320;         // ms fra i due tocchi di un doppio tocco
const FONDO = 10;           // tessere dei livelli più piccoli tenute sempre: sono quello che si vede intanto
// Le sagome a quattro finezze: fino a che lato del pezzo sullo schermo, e quanto si semplificano (in lati di
// pezzo). La prima, per quando il pezzo è grande, ha invece le curve arrotondate.
const FINEZZE = [[Infinity, 0], [45, 0], [18, 0.02], [6, 0.06]];
const VELO = [0.045, 0.062, 0.072]; // il velo ha la tinta della scena scura (--tavolo), quasi nera
const PREDEFINITO = { bordo: 'rgb(255 255 255 / 0.9)', spessore: 1.5 };
const PICCOLO = 22;         // sotto questo lato sullo schermo i contorni si assottigliano, o coprono i pezzi
const CORPI = [11, 26];     // il corpo dei numeri, dal più piccolo che si legge al più grande che serve

const limita = (v, basso, alto) => Math.min(Math.max(v, basso), alto);
const verso = (v, meta, q) => (Math.abs(meta - v) < 0.004 ? meta : v + (meta - v) * q);
const insiemeDi = (ids) => (ids instanceof Set ? new Set(ids) : new Set(ids || []));

// Le richieste di tutte le mappe aperte passano da qui, così insieme non soffocano le altre chiamate.
const rete = { inVolo: 0, mappe: new Set() };

// --- tessere -------------------------------------------------------------------------------------

/** Un'immagine a tessere: `livelli` copie, ognuna grande la metà della precedente. */
class Strato {
  constructor({ id, url, livelli = 1, tessera = 512, opacita = 1 }, larghezza, altezza) {
    Object.assign(this, { id, url, livelli, passo: tessera, opacita, meta: opacita });
    this.misure = [[larghezza, altezza]];
    for (let k = 1; k < livelli; k++) this.misure.push(this.misure[k - 1].map((v) => Math.ceil(v / 2)));
    this.livello = livelli - 1;
    this.maschera = null;       // gli id delle sagome dentro cui si vede
    this.canale = 0;            // quale peso delle sagome le corrisponde (0 = nessuna maschera)
    this.tessere = new Map();
    this.fondo = [];
    for (let k = livelli - 1, n = 0; k >= 0; k--) {
      const [colonne, righe] = this.misure[k].map((v) => Math.ceil(v / tessera));
      n += colonne * righe;
      if (n > FONDO && k < livelli - 1) break;
      for (let y = 0; y < righe; y++) for (let x = 0; x < colonne; x++) this.fondo.push([k, x, y]);
    }
  }

  tessera(k, x, y) {
    const chiave = `${k}/${x}_${y}`;
    let t = this.tessere.get(chiave);
    if (!t) {
      const [L, A] = this.misure[0], [l, a] = this.misure[k];
      // il bordo comune a due tessere esce dallo stesso conto: fra l'una e l'altra non resta mai un filo
      const X = (v) => (Math.min(v * this.passo, l) * L) / l;
      const Y = (v) => (Math.min(v * this.passo, a) * A) / a;
      t = { strato: this, chiave, k, x, y, r: [X(x), Y(y), X(x + 1), Y(y + 1)], tex: null, prima: null,
        stato: '', prove: 0, quando: 0, vecchia: false, attesa: false, nata: 0, usata: 0, giro: 0, peso: 0 };
      this.tessere.set(chiave, t);
    }
    return t;
  }

  /** Le tessere del livello `k` che toccano il rettangolo, con un margine in tessere. */
  finestra(k, [x0, y0, x1, y1], margine = 0) {
    const [L, A] = this.misure[0], [l, a] = this.misure[k];
    const px = (this.passo * L) / l, py = (this.passo * A) / a, fuori = [];
    const prima = (v, p) => Math.max(0, Math.floor(v / p - margine));
    const ultima = (v, p, lato) => Math.min(Math.ceil(lato / this.passo) - 1, Math.floor(v / p + margine));
    for (let j = prima(y0, py); j <= ultima(y1, py, a); j++) {
      for (let i = prima(x0, px); i <= ultima(x1, px, l); i++) fuori.push(this.tessera(k, i, j));
    }
    return fuori;
  }

  /** Le tessere già pronte da disegnare. */
  pronte() {
    return [...this.tessere.values()].filter((t) => t.tex);
  }

  /** Il livello giusto quando un punto dell'immagine ne occupa `s` dello schermo; cambia con un po' di gioco,
   *  per non andare avanti e indietro sul confine. */
  scegli(s, denso) {
    const ideale = -Math.log2(s) + (denso ? 0.5 : 0.25);
    if (Math.abs(ideale - this.livello - 0.5) > 0.56) this.livello = Math.floor(ideale);
    this.livello = limita(this.livello, 0, this.livelli - 1);
    return this.livello;
  }
}

// --- sagome --------------------------------------------------------------------------------------

/** Toglie i punti che da lontano non si vedono (Douglas-Peucker su un contorno chiuso). */
function semplifica(p, tolleranza) {
  const n = p.length / 2;
  if (n < 9) return p;
  let lontano = 0, massimo = -1;
  for (let i = 1; i < n; i++) {
    const d = (p[2 * i] - p[0]) ** 2 + (p[2 * i + 1] - p[1]) ** 2;
    if (d > massimo) [lontano, massimo] = [i, d];
  }
  const tieni = new Uint8Array(n), pila = [0, lontano, lontano, n];
  tieni[0] = tieni[lontano] = 1;
  while (pila.length) {
    const b = pila.pop(), a = pila.pop(), bb = b % n;
    const ax = p[2 * a], ay = p[2 * a + 1], dx = p[2 * bb] - ax, dy = p[2 * bb + 1] - ay;
    const l = dx * dx + dy * dy || 1;
    let chi = 0, peggio = tolleranza * tolleranza;
    for (let i = a + 1; i < b; i++) {
      const x = p[2 * i] - ax, y = p[2 * i + 1] - ay, t = limita((x * dx + y * dy) / l, 0, 1);
      const d = (x - t * dx) ** 2 + (y - t * dy) ** 2;
      if (d > peggio) [chi, peggio] = [i, d];
    }
    if (chi) {
      tieni[chi] = 1;
      pila.push(a, chi, chi, b);
    }
  }
  const fuori = [];
  for (let i = 0; i < n; i++) if (tieni[i]) fuori.push(p[2 * i], p[2 * i + 1]);
  return fuori.length >= 6 ? fuori : p;
}

/** Arrotonda le curve di un contorno, non gli spigoli: da vicino le teste sono tonde, non a facce. */
function arrotonda(p) {
  const n = p.length / 2, fuori = [];
  const [piega, dx, dy, l] = Array.from({ length: 4 }, () => new Float32Array(n));
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n;
    dx[i] = p[2 * j] - p[2 * i];
    dy[i] = p[2 * j + 1] - p[2 * i + 1];
    l[i] = Math.hypot(dx[i], dy[i]) || 1;
  }
  for (let i = 0; i < n; i++) {
    const a = (i + n - 1) % n;
    piega[i] = Math.atan2(dx[a] * dy[i] - dy[a] * dx[i], dx[a] * dx[i] + dy[a] * dy[i]);
  }
  // la direzione in un punto: quella della curva, o del lato stesso se lì c'è uno spigolo
  const spigolo = (i) => Math.abs(piega[i]) > 0.95;
  const tangente = (i, lato) => {
    if (spigolo(i)) return [dx[lato] / l[lato], dy[lato] / l[lato]];
    const a = (i + n - 1) % n, qa = l[i] / l[a], qi = l[a] / l[i];
    const x = dx[a] * qa + dx[i] * qi, y = dy[a] * qa + dy[i] * qi, d = Math.hypot(x, y) || 1;
    return [x / d, y / d];
  };
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n, x = p[2 * i], y = p[2 * i + 1];
    fuori.push(x, y);
    const curva = (spigolo(i) ? 0 : Math.abs(piega[i])) + (spigolo(j) ? 0 : Math.abs(piega[j]));
    const parti = Math.min(3, Math.ceil(curva / 0.45), Math.floor(l[i] / 1.5));
    if (parti < 2) continue;
    const [ax, ay] = tangente(i, i), [bx, by] = tangente(j, i);
    for (let q = 1; q < parti; q++) {
      const t = q / parti, u = 1 - t, a = t * u * u * l[i], b = -t * t * u * l[i], c = t * t * (3 - 2 * t);
      fuori.push(x + c * dx[i] + a * ax + b * bx, y + c * dy[i] + a * ay + b * by);
    }
  }
  return fuori;
}

function area(p) {
  let s = 0;
  for (let i = 0, j = p.length - 2; i < p.length; j = i, i += 2) s += p[j] * p[i + 1] - p[i] * p[j + 1];
  return s / 2;
}

/** Divide un contorno in triangoli, un orecchio alla volta; chiama `metti` coi tre indici. */
function triangola(p, segno, metti) {
  const n = p.length / 2, prec = new Uint16Array(n), succ = new Uint16Array(n);
  for (let i = 0; i < n; i++) [prec[i], succ[i]] = [(i + n - 1) % n, (i + 1) % n];
  const giro = (a, b, c) => segno * ((p[2 * b] - p[2 * a]) * (p[2 * c + 1] - p[2 * a + 1])
    - (p[2 * b + 1] - p[2 * a + 1]) * (p[2 * c] - p[2 * a]));
  // un orecchio si può tagliare se non ha dentro nessun altro vertice; contano solo quelli che rientrano
  const orecchio = (a, b, c) => {
    if (giro(a, b, c) <= 0) return false;
    const ax = p[2 * a], bx = p[2 * b], cx = p[2 * c], x0 = Math.min(ax, bx, cx), x1 = Math.max(ax, bx, cx);
    const ay = p[2 * a + 1], by = p[2 * b + 1], cy = p[2 * c + 1];
    const y0 = Math.min(ay, by, cy), y1 = Math.max(ay, by, cy);
    for (let q = succ[c]; q !== a; q = succ[q]) {
      const x = p[2 * q], y = p[2 * q + 1];
      if (x < x0 || x > x1 || y < y0 || y > y1) continue;
      if (giro(a, b, q) < 0 || giro(b, c, q) < 0 || giro(c, a, q) < 0) continue;
      if (giro(prec[q], q, succ[q]) <= 0) return false;
    }
    return true;
  };
  let i = 0, restano = n, vani = 0;
  while (restano > 3) {
    const a = prec[i], c = succ[i];
    // un contorno che si tocca da solo può restare senza orecchi: si taglia lo stesso e si va avanti
    if (vani > restano || orecchio(a, i, c)) {
      if (giro(a, i, c) > 0) metti(a, i, c);
      succ[a] = c;
      prec[c] = a;
      restano--;
      vani = 0;
      i = succ[c];
    } else {
      vani++;
      i = c;
    }
  }
  if (n > 2) metti(prec[i], i, succ[i]);
}

/** Le sagome: forma, aspetto e quanto pesano per velo e maschere. `tabella` è pronta per la scheda grafica:
 *  1024 sagome per riga, cinque righe (bordo, riempimento, testo, altro, pesi). */
class Sagome {
  constructor(lista) {
    this.lista = lista.filter((f) => f.p?.length >= 6);
    const n = this.n = this.lista.length;
    this.indice = new Map(this.lista.map((f, i) => [f.id, i]));
    this.scatole = new Float32Array(4 * n);
    this.centri = new Float32Array(2 * n);
    this.righe = 5 * Math.max(1, Math.ceil(n / 1024));
    this.tabella = new Float32Array(4 * 1024 * this.righe);
    this.mete = new Float32Array(4 * n);        // dove stanno andando i pesi
    this.testi = new Array(n).fill('');
    this.sopra = [];                            // gli indici di quelle da disegnare per ultime
    this.versione = this.versioneTesti = 0;
    this.daCapo();
    const lati = [];
    this.lista.forEach((f, i) => {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let j = 0; j < f.p.length; j += 2) {
        x0 = Math.min(x0, f.p[j]);
        x1 = Math.max(x1, f.p[j]);
        y0 = Math.min(y0, f.p[j + 1]);
        y1 = Math.max(y1, f.p[j + 1]);
      }
      this.scatole.set([x0, y0, x1, y1], 4 * i);
      this.centri.set(f.c || [(x0 + x1) / 2, (y0 + y1) / 2], 2 * i);
      lati.push(Math.sqrt(Math.abs(area(f.p))));
    });
    // il lato di un pezzo senza le linguette: ci si misurano numeri e margini
    this.lato = lati.sort((a, b) => a - b)[n >> 1] || 1;
    this._griglia();
  }

  posto(i, riga) {
    return 4 * (((i >> 10) * 5 + riga) * 1024 + (i & 1023));
  }

  _griglia() {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < this.n; i++) {
      x0 = Math.min(x0, this.scatole[4 * i]);
      y0 = Math.min(y0, this.scatole[4 * i + 1]);
      x1 = Math.max(x1, this.scatole[4 * i + 2]);
      y1 = Math.max(y1, this.scatole[4 * i + 3]);
    }
    if (!this.n) x0 = y0 = x1 = y1 = 0;
    const passo = Math.max(this.lato, (x1 - x0) / 400, (y1 - y0) / 400, 1);
    const [colonne, righe] = [x1 - x0, y1 - y0].map((v) => Math.floor(v / passo) + 1);
    this.griglia = { x0, y0, passo, colonne, righe, celle: new Map() };
    for (let i = 0; i < this.n; i++) {
      this._celle(...this.scatole.subarray(4 * i, 4 * i + 4), (c) => {
        const cella = this.griglia.celle.get(c);
        if (cella) cella.push(i);
        else this.griglia.celle.set(c, [i]);
      });
    }
  }

  _celle(x0, y0, x1, y1, fn) {
    const g = this.griglia, i1 = Math.min(g.colonne - 1, Math.floor((x1 - g.x0) / g.passo));
    const j1 = Math.min(g.righe - 1, Math.floor((y1 - g.y0) / g.passo));
    for (let j = Math.max(0, Math.floor((y0 - g.y0) / g.passo)); j <= j1; j++) {
      for (let i = Math.max(0, Math.floor((x0 - g.x0) / g.passo)); i <= i1; i++) fn(j * g.colonne + i);
    }
  }

  /** L'indice della sagoma sotto il punto, o della più vicina entro `gioco`; -1 se non ce n'è. */
  trova(x, y, gioco) {
    let dentro = -1, vicina = -1, minimo = gioco * gioco;
    const viste = new Set(), cella = (c) => this.griglia.celle.get(c)?.forEach((i) => viste.add(i));
    this._celle(x - gioco, y - gioco, x + gioco, y + gioco, cella);
    for (const i of viste) {
      const p = this.lista[i].p, [x0, y0, x1, y1] = this.scatole.subarray(4 * i, 4 * i + 4);
      if (x < x0 - gioco || y < y0 - gioco || x > x1 + gioco || y > y1 + gioco) continue;
      let in_ = false, vicino = Infinity;
      for (let a = 0, z = p.length - 2; a < p.length; z = a, a += 2) {
        const ax = p[a], ay = p[a + 1], dx = p[z] - ax, dy = p[z + 1] - ay;
        if (ay > y !== p[z + 1] > y && x < ((y - ay) * dx) / dy + ax) in_ = !in_;
        const t = limita(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1), 0, 1);
        vicino = Math.min(vicino, (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2);
      }
      if (in_) {
        if (dentro < 0 || this.sopra.includes(i)) dentro = i;
      } else if (vicino < minimo) [vicina, minimo] = [i, vicino];
    }
    return dentro >= 0 ? dentro : vicina;
  }

  /** Un altro po' della geometria alla finezza `k`: i nastri, o i triangoli se `pieni`. Vero quando è finita.
   *  Con mille sagome è un lavoro lungo: si fa a passi nei momenti liberi, o tutto se serve subito. */
  passo(k, pieni) {
    this.opere[2 * k + pieni] ||= pieni ? this._pieni(k) : this._nastri(k);
    return this.opere[2 * k + pieni].next().done;
  }

  nastri(k) {
    while (!this.passo(k, false));
    return this.livelli[k];
  }

  pieni(k) {
    this.nastri(k);
    while (!this.passo(k, true));
    return this.livelli[k];
  }

  /** Butta la geometria: chi disegna è cambiato e la rivuole. */
  daCapo() {
    this.livelli = [];
    this.opere = [];
  }

  /** I contorni come nastri: due vertici per punto, uno verso dentro e uno verso fuori, che la scheda grafica
   *  sposta di quanto serve allo spessore. */
  *_nastri(k) {
    const anelli = [], inizio = new Uint32Array(this.n + 1);
    for (const f of this.lista) {
      const p = k > 1 ? semplifica(f.p, FINEZZE[k][1] * this.lato) : f.p, q = [];
      for (let i = 0, j = p.length - 2; i < p.length; j = i, i += 2) {
        if (p[i] !== p[j] || p[i + 1] !== p[j + 1]) q.push(p[i], p[i + 1]);       // niente punti doppi
      }
      if (anelli.push(k ? q : arrotonda(q)) % 100 === 0) yield;
    }
    const punti = anelli.reduce((s, p) => s + p.length / 2, 0);
    const vertici = new Float32Array(punti * 10), indici = new Uint32Array(punti * 6);
    let v = 0, o = 0;
    for (let i = 0; i < this.n; i++) {
      if (i % 100 === 99) yield;
      const p = anelli[i], n = p.length / 2, base = v / 5, segno = area(p) < 0 ? -1 : 1;
      let dx = p[0] - p[2 * n - 2], dy = p[1] - p[2 * n - 1], l = segno / (Math.hypot(dx, dy) || 1);
      let nx = dy * l, ny = -dx * l;            // la normale, verso fuori, del lato che arriva
      for (let j = 0; j < n; j++) {
        const x = p[2 * j], y = p[2 * j + 1], q = j + 1 < n ? 2 * j + 2 : 0;
        dx = p[q] - x;
        dy = p[q + 1] - y;
        l = segno / (Math.hypot(dx, dy) || 1);
        const mx = dy * l, my = -dx * l, sx = nx + mx, sy = ny + my, t = sx * sx + sy * sy;
        // l'angolo si chiude sulla bisettrice; quelli strettissimi si smussano invece di fare una punta
        const g = t < 0.6 ? 1.8 : 2 / t;
        vertici[v] = vertici[v + 5] = x;
        vertici[v + 1] = vertici[v + 6] = y;
        vertici[v + 2] = 2 * i;
        vertici[v + 7] = 2 * i + 1;
        vertici[v + 3] = vertici[v + 8] = sx * g;
        vertici[v + 4] = vertici[v + 9] = sy * g;
        v += 10;
        const a = base + 2 * j, b = base + q;
        indici[o] = a;
        indici[o + 1] = indici[o + 4] = a + 1;
        indici[o + 2] = indici[o + 3] = b;
        indici[o + 5] = b + 1;
        o += 6;
        nx = mx;
        ny = my;
      }
      inizio[i + 1] = o;
    }
    this.livelli[k] = { anelli, vertici, indici, inizio };
  }

  /** Gli stessi contorni pieni, in triangoli: per riempimenti, velo e maschere. */
  *_pieni(k) {
    const { anelli } = this.nastri(k), inizio = new Uint32Array(this.n + 1);
    const t = new Uint32Array(anelli.reduce((s, p) => s + Math.max(0, 1.5 * p.length - 6), 0));
    let base = 0, o = 0;
    const metti = (a, b, c) => {
      t[o++] = base + 2 * a;
      t[o++] = base + 2 * b;
      t[o++] = base + 2 * c;
    };
    for (let i = 0; i < this.n; i++) {
      if (i % 100 === 99) yield;
      triangola(anelli[i], area(anelli[i]) < 0 ? -1 : 1, metti);
      base += anelli[i].length;
      inizio[i + 1] = o;
    }
    Object.assign(this.livelli[k], { pieni: t.subarray(0, o), inizioPieni: inizio });
  }

  /** Chiede l'aspetto di ogni sagoma e lo mette in tabella. */
  vesti(aspetto, colore) {
    const t = this.tabella;
    const chiaro = ([r, g, b]) => 0.3 * r + 0.59 * g + 0.11 * b > 0.4;
    let cambiati = false;
    this.sopra = [];
    this.piene = 0;                             // 1: qualcuna ha un riempimento, 2: anche fra quelle sopra
    this.lista.forEach((f, i) => {
      const a = aspetto ? aspetto(f) : PREDEFINITO;
      const bordo = colore(a && (a.spessore ?? 1.5) > 0 ? a.bordo : null), riempi = colore(a?.riempi);
      const testo = a && a.testo !== false ? String(a.testo ?? f.testo ?? '') : '';
      const inchiostro = colore(a?.coloreTesto || '#fff');
      t.set(bordo, this.posto(i, 0));
      t.set(riempi, this.posto(i, 1));
      t.set(inchiostro, this.posto(i, 2));
      // spessore, sopra, e se l'alone sotto al bordo e sotto al testo dev'essere chiaro o scuro
      const aloni = [bordo, inchiostro].map((c) => (chiaro(c) ? 0 : 1));
      t.set([a?.spessore ?? 1.5, a?.sopra ? 1 : 0, ...aloni], this.posto(i, 3));
      if (a?.sopra) this.sopra.push(i);
      if (riempi[3]) this.piene |= a.sopra ? 2 : 1;
      if (testo !== this.testi[i]) {
        this.testi[i] = testo;
        cambiati = true;
      }
    });
    if (cambiati) this.versioneTesti++;
    this.versione++;
  }

  /** Quali sagome contano per il canale (0 il velo, 1-3 le maschere); null = tutte. */
  punta(canale, ids, subito) {
    for (let i = 0; i < this.n; i++) {
      const peso = !ids || ids.has(this.lista[i].id) ? 1 : 0;
      this.mete[4 * i + canale] = peso;
      if (subito) this.tabella[this.posto(i, 4) + canale] = peso;
    }
    this.ferme = false;
    this.versione++;
  }

  /** Porta i pesi verso la meta; vero finché non sono arrivati. */
  avanza(q) {
    if (this.ferme) return false;
    this.ferme = true;
    for (let i = 0; i < this.n; i++) {
      const o = this.posto(i, 4);
      for (let c = 0; c < 4; c++) {
        const m = this.mete[4 * i + c];
        if (this.tabella[o + c] === m) continue;
        this.tabella[o + c] = verso(this.tabella[o + c], m, q);
        if (this.tabella[o + c] !== m) this.ferme = false;
      }
    }
    this.versione++;
    return !this.ferme;
  }
}

// --- disegno con la scheda grafica -----------------------------------------------------------------

const TESTA = `#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
`;
// u_c è un punto intero dell'immagine vicino al centro: misurare da lì tiene precise le immagini enormi
const POSA = `
uniform vec2 u_c, u_o, u_d;
uniform float u_s;
vec2 schermo(vec2 p) { return (p - u_c) * u_s + u_o; }
vec4 posa(vec2 q) { return vec4(q.x / u_d.x * 2.0 - 1.0, 1.0 - q.y / u_d.y * 2.0, 0.0, 1.0); }
const vec4 VIA = vec4(2.0, 2.0, 2.0, 1.0);
`;
const DATI = `
uniform sampler2D u_tabella;
uniform int u_modo, u_sopra;
uniform float u_dpr, u_velo;
vec4 dato(int i, int j) { return texelFetch(u_tabella, ivec2(i & 1023, (i >> 10) * 5 + j), 0); }
vec4 velata(vec4 c, vec4 altro, vec4 pesi) {
  c.a *= float(int(altro.y) == u_sopra);
  return vec4(mix(c.rgb, vec3(${VELO}), u_velo * (1.0 - pesi.x)) * c.a, c.a);
}
`;
const [BORDO, ALONE, ORLO, PIENO, COPERTA] = [0, 1, 2, 3, 4];

const PROGRAMMI = {
  tessera: [`${POSA}
uniform vec4 u_r;
out vec2 v;
void main() {
  v = vec2(gl_VertexID & 1, gl_VertexID >> 1);
  gl_Position = posa(schermo(mix(u_r.xy, u_r.zw, v)));
}`, `
uniform sampler2D u_img, u_coperta;
uniform vec4 u_canale;
uniform float u_alfa;
in vec2 v;
out vec4 o;
void main() {
  float a = u_alfa;
  if (u_canale != vec4(0.0)) a *= dot(texelFetch(u_coperta, ivec2(gl_FragCoord.xy), 0), u_canale);
  o = texture(u_img, v, -0.5) * a;
}`],

  // lo strato composto a parte, oppure il velo: tutta la tela dentro il rettangolo dell'immagine
  foglio: [`${POSA}
uniform vec4 u_r;
void main() { gl_Position = posa(schermo(mix(u_r.xy, u_r.zw, vec2(gl_VertexID & 1, gl_VertexID >> 1)))); }`, `
uniform sampler2D u_img, u_coperta;
uniform vec4 u_canale;
uniform float u_alfa, u_scuro;
out vec4 o;
void main() {
  ivec2 q = ivec2(gl_FragCoord.xy);
  vec4 c = texelFetch(u_coperta, q, 0);
  if (u_scuro > 0.0) o = vec4(vec3(${VELO}), 1.0) * u_scuro * (1.0 - c.x);
  else o = texelFetch(u_img, q, 0) * u_alfa * (u_canale == vec4(0.0) ? 1.0 : dot(c, u_canale));
}`],

  // il contorno: un nastro largo quanto serve, con il bordo sfumato di mezzo punto da ogni parte
  nastro: [`${POSA}${DATI}
in vec3 a_p;
in vec2 a_m;
uniform float u_sfuma, u_fine;
out float v_d;
flat out vec4 v_c;
flat out vec2 v_h;      // mezzo spessore del bordo, e quanto si allarga l'alone
void main() {
  int k = int(a_p.z), i = k >> 1;
  vec4 altro = dato(i, 3), pesi = dato(i, 4), c;
  vec2 h = vec2(0.5 * altro.x, 1.6) * u_dpr * mix(u_fine, 1.0, altro.y);
  float dentro, fuori;
  if (u_modo == ${COPERTA}) {
    c = pesi;
    dentro = -1.5;
    fuori = u_sfuma;
  } else if (u_modo == ${ORLO}) {
    c = velata(dato(i, 1), altro, pesi);
    dentro = 0.0;
    fuori = 1.5;
  } else {
    c = dato(i, 0);
    if (u_modo == ${ALONE}) c = vec4(vec3(altro.z), 0.42 * c.a);
    c = velata(c, altro, pesi);
    fuori = h.x + 1.0 + (u_modo == ${ALONE} ? h.y : 0.0);
    dentro = -fuori;
  }
  v_c = c;
  v_h = h;
  v_d = (k & 1) == 1 ? fuori : dentro;
  gl_Position = c == vec4(0.0) ? VIA : posa(schermo(a_p.xy) + a_m * v_d);
}`, `
uniform int u_modo;
uniform float u_sfuma, u_cresce;
in float v_d;
flat in vec4 v_c;
flat in vec2 v_h;
out vec4 o;
void main() {
  float d = abs(v_d), a;
  if (u_modo == ${COPERTA}) {
    // il velo si apre piano attorno alla sagoma; le maschere finiscono poco fuori, così due pezzi si toccano
    o = v_c * vec4(1.0 - smoothstep(0.0, u_sfuma, v_d), vec3(clamp(u_cresce + 0.5 - v_d, 0.0, 1.0)));
    return;
  }
  if (u_modo == ${ORLO}) a = v_d > 0.0 ? clamp(1.0 - v_d, 0.0, 1.0) : 0.0;
  else if (u_modo == ${ALONE})
    a = (1.0 - smoothstep(v_h.x, v_h.x + v_h.y, d)) * clamp(d - v_h.x + 0.5, 0.0, 1.0);
  else a = clamp(v_h.x + 0.5 - d, 0.0, 1.0) * min(1.0, 2.0 * v_h.x);
  o = v_c * a;
}`],

  pieno: [`${POSA}${DATI}
in vec3 a_p;
flat out vec4 v_c;
void main() {
  int i = int(a_p.z) >> 1;
  v_c = u_modo == ${COPERTA} ? dato(i, 4) : velata(dato(i, 1), dato(i, 3), dato(i, 4));
  gl_Position = v_c == vec4(0.0) ? VIA : posa(schermo(a_p.xy));
}`, `
flat in vec4 v_c;
out vec4 o;
void main() { o = v_c; }`],

  // i numeri: ogni cifra è un quadrato appoggiato ai punti interi dello schermo, così resta nitida
  scritta: [`${POSA}${DATI}
in vec3 a_p;            // centro della sagoma, indice
in vec4 a_q;            // quante cifre prima, quante in tutto, quale cifra, quale angolo
uniform vec4 u_cella;   // passo fra le cifre, larghezza e altezza della cella, orlo
uniform float u_alfa, u_mezzo;
out vec2 v;
flat out vec4 v_c;
void main() {
  int i = int(a_p.z), k = int(a_q.w);
  vec4 altro = dato(i, 3), c = dato(i, 2);
  if (u_modo == ${ALONE}) c = vec4(vec3(altro.w), c.a);
  c.a *= u_alfa;
  v_c = velata(c, altro, dato(i, 4));
  vec2 angolo = vec2(k & 1, k >> 1), centro = floor(schermo(a_p.xy) + 0.5);
  float x = floor(a_q.x * u_cella.x + 0.5) - floor(a_q.y * u_cella.x * 0.5 + 0.5) - u_cella.w;
  v = vec2(a_q.z + angolo.x, angolo.y) * u_cella.yz;
  gl_Position = v_c.a == 0.0 ? VIA : posa(centro + vec2(x, -u_mezzo) + angolo * u_cella.yz);
}`, `
uniform sampler2D u_img;
uniform int u_modo;
in vec2 v;
flat in vec4 v_c;
out vec4 o;
void main() {
  vec2 t = texelFetch(u_img, ivec2(v), 0).rg;
  o = v_c * (u_modo == ${ALONE} ? t.g : t.r);
}`],
};

class PittoreGL {
  constructor(tela) {
    const gl = this.gl = tela.getContext('webgl2', { antialias: false, depth: false });
    if (!gl) throw new Error('WebGL 2 non disponibile');
    this.programmi = {};
    for (const nome of Object.keys(PROGRAMMI)) this._compila(nome);
    this.fogli = {};
    this.corpi = new Map();         // corpo -> le cifre disegnate a quella grandezza
    this.versioneTesti = -1;
    this.reti = [];                 // le sagome già passate alla scheda, per livello di semplificazione
    this.vuoto = gl.createVertexArray();
    this.massimo = gl.getParameter(gl.MAX_TEXTURE_SIZE);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    this._tavola(gl.RGBA, gl.RGBA8, gl.UNSIGNED_BYTE, 1, 1, null, 1);       // la coperta, finché non serve
  }

  // --- immagini

  tessera(im) {
    const gl = this.gl, tex = gl.createTexture(), troppo = Math.max(im.width, im.height) / this.massimo;
    let fonte = im;
    if (troppo > 1) {       // una foto intera può essere più grande di quanto la scheda accetti
      fonte = document.createElement('canvas');
      [fonte.width, fonte.height] = [Math.floor(im.width / troppo), Math.floor(im.height / troppo)];
      fonte.getContext('2d').drawImage(im, 0, 0, fonte.width, fonte.height);
    }
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, fonte);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const byte = (fonte.width * fonte.height * 16) / 3;
    im.close();
    return { tex, byte };
  }

  libera(t) {
    this.gl.deleteTexture(t.tex);
  }

  _tavola(formato, tipoInterno, tipo, l, a, dati, unita) {
    const gl = this.gl, tex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + unita);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, tipoInterno, l, a, 0, formato, tipo, dati);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return tex;
  }

  /** Una tela d'appoggio grande come quella vera: `coperta` per velo e maschere, `strato` per comporre. */
  _foglio(nome) {
    const gl = this.gl, l = gl.drawingBufferWidth, a = gl.drawingBufferHeight;
    let f = this.fogli[nome];
    if (!f || f.l !== l || f.a !== a) {
      if (f) {
        gl.deleteTexture(f.tex);
        gl.deleteFramebuffer(f.fbo);
      }
      const tex = this._tavola(gl.RGBA, gl.RGBA8, gl.UNSIGNED_BYTE, l, a, null, 0);
      f = this.fogli[nome] = { l, a, tex, fbo: gl.createFramebuffer() };
      gl.bindFramebuffer(gl.FRAMEBUFFER, f.fbo);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, f.tex, 0);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, f.fbo);
    gl.clear(gl.COLOR_BUFFER_BIT);
    return f;
  }

  // --- programmi

  /** Avvia la compilazione e non l'aspetta: tutte insieme si fanno da parte, e il primo velo non inciampa. */
  _compila(nome) {
    const gl = this.gl, prog = gl.createProgram();
    const pezzi = PROGRAMMI[nome].map((testo, i) => {
      const s = gl.createShader(i ? gl.FRAGMENT_SHADER : gl.VERTEX_SHADER);
      gl.shaderSource(s, TESTA + testo);
      gl.compileShader(s);
      gl.attachShader(prog, s);
      return s;
    });
    ['a_p', 'a_m', 'a_q'].forEach((a, i) => gl.bindAttribLocation(prog, i, a));
    gl.linkProgram(prog);
    this.programmi[nome] = { prog, pezzi, giro: -1 };
  }

  _usa(nome) {
    const gl = this.gl, q = this.q, p = this.programmi[nome], { prog, pezzi } = p;
    if (pezzi) {
      if (!gl.getProgramParameter(prog, gl.LINK_STATUS) && !gl.isContextLost()) {
        const detto = pezzi.map((s) => gl.getShaderInfoLog(s)).join(' ');
        throw new Error(`mappa, programma ${nome}: ${detto} ${gl.getProgramInfoLog(prog)}`);
      }
      p.pezzi = null;
      const quanti = gl.getProgramParameter(prog, gl.ACTIVE_UNIFORMS) || 0;
      for (let i = 0; i < quanti; i++) {
        const { name } = gl.getActiveUniform(prog, i);
        p[name] = gl.getUniformLocation(prog, name);
      }
      gl.useProgram(prog);
      gl.uniform1i(p.u_img, 0);
      gl.uniform1i(p.u_coperta, 1);
      gl.uniform1i(p.u_tabella, 2);
    }
    gl.useProgram(p.prog);
    if (p.giro !== q.giro) {
      p.giro = q.giro;
      gl.uniform2f(p.u_c, q.c[0], q.c[1]);
      gl.uniform2f(p.u_o, q.o[0], q.o[1]);
      gl.uniform2f(p.u_d, q.L, q.A);
      gl.uniform1f(p.u_s, q.s);
      gl.uniform1f(p.u_dpr, q.dpr);
      gl.uniform1f(p.u_velo, q.velo);
    }
    return p;
  }

  // --- sagome

  /** Le sagome sono cambiate: si butta quello che c'era. */
  sagome(S) {
    const gl = this.gl;
    for (const r of this.reti.filter(Boolean)) {
      gl.deleteVertexArray(r.vao);
      for (const b of [r.vertici, r.nastri, r.pieni]) if (b) gl.deleteBuffer(b);
    }
    this.reti = [];
    this.S = S;
    this.passata = this.versioneTesti = -1;
  }

  /** Passa alla scheda le sagome del livello `k`; con `pieni` anche i triangoli. */
  prepara(k, pieni) {
    const gl = this.gl, S = this.S;
    let r = this.reti[k];
    const dati = (tipo, cosa) => {
      const b = gl.createBuffer();
      gl.bindBuffer(tipo, b);
      gl.bufferData(tipo, cosa, gl.STATIC_DRAW);
      return b;
    };
    if (!r) {
      const g = S.nastri(k);
      r = this.reti[k] = { vao: gl.createVertexArray(), inizio: g.inizio };
      gl.bindVertexArray(r.vao);
      r.vertici = dati(gl.ARRAY_BUFFER, g.vertici);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 20, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 20, 12);
      r.nastri = dati(gl.ELEMENT_ARRAY_BUFFER, g.indici);
      g.vertici = g.indici = null;
    }
    if (pieni && !r.pieni) {
      const g = S.pieni(k);
      gl.bindVertexArray(r.vao);
      r.pieni = dati(gl.ELEMENT_ARRAY_BUFFER, g.pieni);
      r.inizioPieni = g.inizioPieni;
      g.pieni = [];
    }
    return r;
  }

  _tabella() {
    const gl = this.gl, S = this.S;
    gl.activeTexture(gl.TEXTURE2);
    if (this.passata < 0 || this.righe !== S.righe) {
      if (this.tabella) gl.deleteTexture(this.tabella);
      this.tabella = this._tavola(gl.RGBA, gl.RGBA32F, gl.FLOAT, 1024, S.righe, S.tabella, 2);
      this.righe = S.righe;
    } else {
      gl.bindTexture(gl.TEXTURE_2D, this.tabella);
      if (this.passata !== S.versione) {
        gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, 1024, S.righe, gl.RGBA, gl.FLOAT, S.tabella);
      }
    }
    this.passata = S.versione;
  }

  _tratti(modo, zone, sopra = 0) {
    const gl = this.gl, q = this.q, piene = modo === PIENO;
    const r = this.prepara(q.k, piene || modo === COPERTA);
    const giro = (nome, m, buffer, inizio) => {
      const p = this._usa(nome);
      gl.uniform1i(p.u_modo, m);
      gl.uniform1i(p.u_sopra, sopra);
      if (nome === 'nastro') {
        gl.uniform1f(p.u_fine, q.fine);
        gl.uniform1f(p.u_sfuma, 5 * q.dpr);
        gl.uniform1f(p.u_cresce, limita(1.1 * q.s, 0.5, 4 * q.dpr));
      }
      gl.bindVertexArray(r.vao);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffer);
      for (const [a, b] of zone) {
        gl.drawElements(gl.TRIANGLES, inizio[b] - inizio[a], gl.UNSIGNED_INT, 4 * inizio[a]);
      }
    };
    if (piene || modo === COPERTA) giro('pieno', modo, r.pieni, r.inizioPieni);
    giro('nastro', piene ? ORLO : modo, r.nastri, r.inizio);
  }

  // --- numeri

  _penna(g, corpo) {
    g.font = `600 ${corpo}px system-ui, sans-serif`;
    if (this.famiglia) g.font = `600 ${corpo}px ${this.famiglia}`;      // se non si capisce resta il primo
    g.lineJoin = 'round';
    return g;
  }

  /** Il carattere è cambiato o è appena arrivato: le cifre si rifanno. */
  carattere(famiglia) {
    this.famiglia = famiglia;
    this.segni = null;
    this.versioneTesti = -1;
  }

  /** Disegna i numeri a un corpo prima che servano: farlo mentre si ingrandisce si noterebbe. */
  inchiostra(corpo) {
    if (this.versioneTesti !== this.S.versioneTesti) this._componi();
    if (this.quanti) this._segni(corpo);
    return true;
  }

  /** Che cosa c'è scritto e dove. Le misure sono in cifre, non in punti: ingrandendo non cambia niente. */
  _componi() {
    const gl = this.gl, S = this.S;
    // le cifre ci sono sempre: quelle già disegnate restano buone anche se cambiano i testi
    const segni = [...new Set(`0123456789${S.testi.join('')}`)].sort();
    if (segni.join('') !== this.segni?.join('')) {
      for (const c of this.corpi.values()) gl.deleteTexture(c.tex);
      this.corpi.clear();
      this.segni = segni;
    }
    const g = this._penna(document.createElement('canvas').getContext('2d'), 100);
    // le cifre sono tutte larghe uguali, così i numeri stanno in colonna; gli altri segni quanto serve
    const cifra = g.measureText('0').width;
    const quanto = (c) => (/\d/.test(c) ? 1 : g.measureText(c).width / cifra);
    const largo = new Map(this.segni.map((c, i) => [c, [i, quanto(c)]]));
    this.larga = Math.max(1, ...[...largo.values()].map(([, l]) => l));
    const dati = [];
    S.testi.forEach((testo, i) => {
      const segni = [...testo].map((c) => largo.get(c)), tutto = segni.reduce((t, [, l]) => t + l, 0);
      let x = 0;
      for (const [quale, l] of segni) {
        for (let k = 0; k < 4; k++) dati.push(S.centri[2 * i], S.centri[2 * i + 1], i, x, tutto, quale, k);
        x += l;
      }
    });
    this.quanti = dati.length / 28;
    if (!this.scritte) {
      this.scritte = gl.createVertexArray();
      this.datiScritte = gl.createBuffer();
      this.angoli = gl.createBuffer();
      gl.bindVertexArray(this.scritte);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.angoli);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.datiScritte);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0);
      gl.enableVertexAttribArray(2);
      gl.vertexAttribPointer(2, 4, gl.FLOAT, false, 28, 12);
    }
    gl.bindVertexArray(this.scritte);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.datiScritte);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(dati), gl.STATIC_DRAW);
    const angoli = new Uint32Array(this.quanti * 6);
    for (let i = 0; i < this.quanti; i++) angoli.set([0, 1, 2, 2, 1, 3].map((k) => 4 * i + k), 6 * i);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, angoli, gl.STATIC_DRAW);
    this.versioneTesti = S.versioneTesti;
  }

  /** I segni a un corpo dato, in fila: nel rosso il segno, nel verde l'alone che lo stacca dalle foto. */
  _segni(corpo) {
    let c = this.corpi.get(corpo);
    if (c) return c;
    const tela = document.createElement('canvas');
    const g = this._penna(tela.getContext('2d', { willReadFrequently: true }), corpo);
    const cifra = g.measureText('0'), passo = Math.round(cifra.width), orlo = Math.ceil(corpo * 0.36) + 1;
    const largo = Math.ceil(this.larga * passo) + 2 * orlo, alto = Math.ceil(corpo * 1.25) + 2 * orlo;
    const base = orlo + Math.ceil(corpo * 0.95);
    tela.width = largo * this.segni.length;
    tela.height = alto;
    const strati = [false, true].map((alone) => {
      g.clearRect(0, 0, tela.width, alto);
      this._penna(g, corpo);
      this.segni.forEach((s, i) => {
        const x = i * largo + orlo + (/\d/.test(s) ? (passo - g.measureText(s).width) / 2 : 0);
        g.save();
        g.beginPath();
        g.rect(i * largo, 0, largo, alto);
        g.clip();
        if (alone) {
          g.lineWidth = corpo * 0.2;
          g.strokeStyle = 'rgb(0 0 0 / 0.72)';
          g.shadowColor = '#000';
          g.shadowBlur = corpo * 0.3;
          g.strokeText(s, x, base);
        } else g.fillText(s, x, base);
        g.restore();
      });
      return g.getImageData(0, 0, tela.width, alto).data;
    });
    const dati = new Uint8Array(2 * tela.width * alto);
    for (let i = 0; i < dati.length; i++) dati[i] = strati[i & 1][4 * (i >> 1) + 3];
    const gl = this.gl, { actualBoundingBoxAscent: su, actualBoundingBoxDescent: giu } = cifra;
    c = { cella: [passo, largo, alto, orlo], mezzo: base - Math.round((su - giu) / 2),
      tex: this._tavola(gl.RG, gl.RG8, gl.UNSIGNED_BYTE, tela.width, alto, dati, 0) };
    this.corpi.set(corpo, c);
    return c;
  }

  _numeri(sopra) {
    const gl = this.gl, q = this.q;
    if (this.versioneTesti !== this.S.versioneTesti) this._componi();
    if (!this.quanti) return;
    const p = this._usa('scritta'), c = this._segni(q.corpo);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, c.tex);
    gl.bindVertexArray(this.scritte);
    gl.uniform4f(p.u_cella, ...c.cella);
    gl.uniform1f(p.u_mezzo, c.mezzo);
    gl.uniform1f(p.u_alfa, q.nitide);
    gl.uniform1i(p.u_sopra, sopra);
    for (const modo of [ALONE, BORDO]) {
      gl.uniform1i(p.u_modo, modo);
      gl.drawElements(gl.TRIANGLES, 6 * this.quanti, gl.UNSIGNED_INT, 0);
    }
  }

  // --- il fotogramma

  _tessere(s, opacita, canale) {
    const gl = this.gl, p = this._usa('tessera');
    gl.bindVertexArray(this.vuoto);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform4f(p.u_canale, 0, canale === 1, canale === 2, canale === 3);
    for (const [t, r, alfa] of s.tessere) {
      gl.bindTexture(gl.TEXTURE_2D, t.tex);
      gl.uniform4f(p.u_r, r[0], r[1], r[2], r[3]);
      gl.uniform1f(p.u_alfa, opacita * alfa);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
  }

  _piano(tex, opacita, canale, scuro, r = this.q.r) {
    const gl = this.gl, p = this._usa('foglio');
    gl.bindVertexArray(this.vuoto);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.uniform4f(p.u_r, r[0], r[1], r[2], r[3]);
    gl.uniform4f(p.u_canale, 0, canale === 1, canale === 2, canale === 3);
    gl.uniform1f(p.u_alfa, opacita);
    gl.uniform1f(p.u_scuro, scuro);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  /** I riempimenti si compongono a parte: due pezzi accostati non si sommano lungo il bordo comune. */
  _riempi(zone, sopra) {
    const gl = this.gl, f = this._foglio('strato');
    gl.blendEquation(gl.MAX);
    this._tratti(PIENO, zone, sopra);
    gl.blendEquation(gl.FUNC_ADD);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    this._piano(f.tex, 1, 0, 0, this.q.vista);
  }

  disegna(q) {
    const gl = this.gl, S = this.S;
    if (gl.isContextLost()) return;
    this.q = q;
    gl.viewport(0, 0, q.L, q.A);
    gl.clearColor(0, 0, 0, 0);
    gl.disable(gl.BLEND);
    if (S) this._tabella();
    let coperta = null;
    if (q.velo > 0 || q.strati.some((s) => s.canale)) {
      coperta = this._foglio('coperta');
      if (S && q.pesate.length) {
        gl.enable(gl.BLEND);
        gl.blendEquation(gl.MAX);
        this._tratti(COPERTA, q.pesate);
        gl.blendEquation(gl.FUNC_ADD);
      }
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, coperta.tex);
    }
    gl.enable(gl.BLEND);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.clear(gl.COLOR_BUFFER_BIT);
    for (const s of q.strati) {
      // finché si sovrappongono tessere di livelli diversi uno strato trasparente va composto a parte
      if (s.intero || (s.opacita === 1 && !s.canale)) this._tessere(s, s.opacita, s.canale);
      else {
        const f = this._foglio('strato');
        this._tessere(s, 1, 0);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        this._piano(f.tex, s.opacita, s.canale, 0);
      }
    }
    if (q.velo > 0) this._piano(coperta.tex, 1, 0, q.velo);
    if (!S?.n) return;
    const piani = [[0, q.visibili], [1, q.scelte]].filter(([, zone]) => zone.length);
    for (const [sopra, zone] of piani) {
      if (S.piene & (1 << sopra)) this._riempi(zone, sopra);
      this._tratti(ALONE, zone, sopra);
      this._tratti(BORDO, zone, sopra);
    }
    // i numeri dopo tutti i contorni: una sagoma che sta sopra non copre quelli delle vicine
    if (q.nitide > 0) for (const [sopra] of piani) this._numeri(sopra);
  }

  chiudi() {
    this.gl.getExtension('WEBGL_lose_context')?.loseContext();
  }
}

// --- disegno in 2D, dove la scheda grafica non aiuta -------------------------------------------------

class Pittore2D {
  constructor(tela) {
    this.g = tela.getContext('2d');
    this.appoggio = document.createElement('canvas').getContext('2d');
    this.vie = [];
  }

  tessera(im) {
    return { immagine: im, byte: im.width * im.height * 4 };
  }

  libera(t) {
    t.immagine.close();
  }

  sagome(S) {
    this.S = S;
    this.vie = [];
  }

  /** Qui bastano i punti dei contorni: il resto della geometria si può buttare. */
  prepara(k) {
    Object.assign(this.S.nastri(k), { vertici: null, indici: null, pieni: null });
  }

  carattere(famiglia) {
    this.famiglia = famiglia;
  }

  inchiostra() {
    return true;
  }

  /** Il contorno di una sagoma, in punti dell'immagine. */
  _via(i) {
    const k = this.q.k, vie = (this.vie[k] ||= []);
    if (!vie[i]) {
      const v = vie[i] = new Path2D(), p = this.S.nastri(k).anelli[i];
      for (let j = 0; j < p.length; j += 2) v[j ? 'lineTo' : 'moveTo'](p[j], p[j + 1]);
      v.closePath();
    }
    return vie[i];
  }

  /** Tutte insieme le sagome che pesano su un canale, in punti dello schermo. */
  _unione(canale) {
    const { zone, S, mossa } = this, v = new Path2D();
    for (const i of zone) if (S.tabella[S.posto(i, 4) + canale] > 0.5) v.addPath(this._via(i), mossa);
    return v;
  }

  _tessere(g, s) {
    const { s: scala, c, o } = this.q;
    const X = (v) => Math.round((v - c[0]) * scala + o[0]), Y = (v) => Math.round((v - c[1]) * scala + o[1]);
    for (const [t, r, alfa] of s.tessere) {
      g.globalAlpha = alfa;
      g.drawImage(t.immagine, X(r[0]), Y(r[1]), X(r[2]) - X(r[0]), Y(r[3]) - Y(r[1]));
    }
    g.globalAlpha = 1;
  }

  disegna(q) {
    const { g, S, appoggio } = this;
    this.q = q;
    this.mossa = new DOMMatrix([q.s, 0, 0, q.s, q.o[0] - q.c[0] * q.s, q.o[1] - q.c[1] * q.s]);
    const elenco = (zone) => zone.flatMap(([a, b]) => Array.from({ length: b - a }, (_, i) => a + i));
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, q.L, q.A);
    this.zone = elenco(q.pesate);
    for (const s of q.strati) {
      if (s.opacita === 1 && !s.canale) {
        this._tessere(g, s);
        continue;
      }
      const f = appoggio;
      if (f.canvas.width !== q.L || f.canvas.height !== q.A) [f.canvas.width, f.canvas.height] = [q.L, q.A];
      f.globalCompositeOperation = 'source-over';
      f.clearRect(0, 0, q.L, q.A);
      this._tessere(f, s);
      if (s.canale) {
        f.globalCompositeOperation = 'destination-in';
        f.fill(this._unione(s.canale));
      }
      g.globalAlpha = s.opacita;
      g.drawImage(f.canvas, 0, 0);
      g.globalAlpha = 1;
    }
    if (q.velo > 0) {
      const v = this._unione(0), [x0, y0, x1, y1] = q.r;
      v.rect((x0 - q.c[0]) * q.s + q.o[0], (y0 - q.c[1]) * q.s + q.o[1], (x1 - x0) * q.s, (y1 - y0) * q.s);
      g.fillStyle = `rgb(${VELO.map((c) => Math.round(c * 255)).join(' ')} / ${q.velo})`;
      g.fill(v, 'evenodd');
    }
    if (!S?.n) return;
    const piani = [elenco(q.visibili).filter((i) => !S.tabella[S.posto(i, 3) + 1]), elenco(q.scelte)];
    for (const quali of piani) this._contorni(quali);
    if (q.nitide > 0) for (const quali of piani) this._numeri(quali);
  }

  _tinta(o, alfa = 1) {
    const [r, g, b, a] = this.S.tabella.subarray(o, o + 4);
    return `rgb(${Math.round(r * 255)} ${Math.round(g * 255)} ${Math.round(b * 255)} / ${a * alfa})`;
  }

  /** Sotto il velo si spengono anche contorni e numeri. */
  _vivo(i) {
    return 1 - this.q.velo * (1 - this.S.tabella[this.S.posto(i, 4)]);
  }

  _contorni(quali) {
    const { g, S, q } = this, { tabella } = S;
    g.save();
    g.setTransform(this.mossa);
    g.lineJoin = 'round';
    // quelle della stessa tinta si riempiono insieme: fra due pezzi accostati non resta un filo
    const tinte = new Map();
    for (const i of quali) {
      if (!tabella[S.posto(i, 1) + 3]) continue;
      const colore = this._tinta(S.posto(i, 1), this._vivo(i));
      if (!tinte.has(colore)) tinte.set(colore, new Path2D());
      tinte.get(colore).addPath(this._via(i));
    }
    for (const [colore, vie] of tinte) {
      g.fillStyle = colore;
      g.fill(vie);
    }
    for (const i of quali) {
      const o = S.posto(i, 0), altro = S.posto(i, 3);
      const fine = ((tabella[altro + 1] ? 1 : q.fine) * q.dpr) / q.s, l = tabella[altro] * fine;
      if (!tabella[o + 3]) continue;
      g.lineWidth = l + 2 * fine;
      g.strokeStyle = `rgb(${tabella[altro + 2] ? '255 255 255' : '0 0 0'} / ${0.3 * tabella[o + 3]})`;
      g.stroke(this._via(i));
      g.lineWidth = l;
      g.strokeStyle = this._tinta(o, this._vivo(i));
      g.stroke(this._via(i));
    }
    g.restore();
  }

  _numeri(quali) {
    const { g, S, q } = this;
    g.save();
    g.font = `600 ${q.corpo}px system-ui, sans-serif`;
    if (this.famiglia) g.font = `600 ${q.corpo}px ${this.famiglia}`;
    g.textAlign = 'center';
    g.lineJoin = 'round';
    g.lineWidth = q.corpo * 0.26;
    for (const i of quali) {
      if (!S.testi[i]) continue;
      const x = (S.centri[2 * i] - q.c[0]) * q.s + q.o[0];
      const y = (S.centri[2 * i + 1] - q.c[1]) * q.s + q.o[1] + q.corpo * 0.36;
      g.globalAlpha = q.nitide * this._vivo(i);
      g.strokeStyle = S.tabella[S.posto(i, 3) + 3] ? '#fff' : '#0b0f12';
      g.strokeText(S.testi[i], x, y);
      g.fillStyle = this._tinta(S.posto(i, 2));
      g.fillText(S.testi[i], x, y);
    }
    g.restore();
  }

  chiudi() {}
}

// --- la mappa ------------------------------------------------------------------------------------

export class Mappa {
  constructor(contenitore, { larghezza, altezza, strati, etichetta, massimo = 4 }) {
    Object.assign(this, { contenitore, larghezza, altezza, massimo });
    this.strati = strati.map((s) => new Strato(s, larghezza, altezza));
    // il punto dell'immagine al centro, e quanti punti di pagina ne vale uno
    this.v = { x: larghezza / 2, y: altezza / 2, s: 0 };
    this.orli = { sopra: 0, destra: 0, sotto: 0, sinistra: 0 };
    this.forza = this.metaForza = 0;                        // del velo
    this.chi = new Map();                                   // chi ascolta che cosa
    this.dita = new Map();
    this._inquadrato = { tutto: true };                     // l'inquadratura chiesta, finché nessuno sposta
    this._arrivate = [];
    this._coda = [];
    this._inVolo = new Set();
    this._giro = 0;
    this._calma = matchMedia('(prefers-reduced-motion: reduce)');
    // le tessere tenute in memoria: sui telefoni meno, lì la scheda grafica divide la memoria col resto
    this.tetto = matchMedia('(pointer: coarse)').matches ? 100e6 : 220e6;

    const t = this.tela = document.createElement('canvas');
    t.style.cssText = 'position:absolute;inset:0;display:block;width:100%;height:100%;outline-offset:-3px;'
      + 'cursor:grab;touch-action:none;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;'
      + '-webkit-tap-highlight-color:transparent';
    t.tabIndex = 0;
    t.setAttribute('role', 'application');
    t.setAttribute('aria-roledescription', 'mappa');
    t.setAttribute('aria-label', etichetta || 'Immagine da esplorare. Frecce per spostarsi, più e meno per '
      + 'ingrandire, zero per vederla tutta, invio per scegliere il pezzo al centro.');
    contenitore.prepend(t);
    this._pittore();
    this._via = new AbortController();
    this._ascolta();
    this._occhio = new ResizeObserver((e) => this._misura(e.at(-1)));
    try {
      this._occhio.observe(t, { box: 'device-pixel-content-box' });
    } catch {
      this._occhio.observe(t);      // Safari non sa dire i punti esatti dello schermo
    }
    rete.mappe.add(this);
    for (const s of this.strati) this._coda.push(s.tessera(...s.fondo[0]));
    this._carica();
    this._misura();                 // subito: chi l'ha creata può già chiedere dov'è un punto
  }

  // --- quello che si può chiedere

  /** Le sagome da mostrare e da toccare: [{ id, p, c, testo }]. Velo e maschere restano quelli di prima. */
  forme(lista) {
    const prima = this.S, S = this.S = new Sagome(lista);
    S.punta(0, this.velati, true);
    for (const s of this.strati) if (s.canale) S.punta(s.canale, s.maschera, true);
    // chi c'era già riparte da com'era: se cambia una sagoma le altre non lampeggiano
    if (prima) {
      S.lista.forEach((f, i) => {
        const j = prima.indice.get(f.id), o = j === undefined ? -1 : prima.posto(j, 4);
        if (o >= 0) S.tabella.set(prima.tabella.subarray(o, o + 4), S.posto(i, 4));
      });
    }
    this.pittore?.sagome(S);
    this._spogliate = true;
    if (this._manca) this._ripeti(!!prima);
    // geometria e numeri delle altre grandezze si preparano nei momenti liberi: il primo volo non inciampa
    const aRiposo = window.requestIdleCallback || ((f) => setTimeout(f, 12));
    const opere = [false, true].flatMap((pieni) => FINEZZE.map((_, k) => () => {
      const finita = S.passo(k, pieni);
      if (finita) this.pittore.prepara(k, pieni);
      return finita;
    }));
    for (let c = CORPI[0]; c <= CORPI[1]; c++) {
      opere.push(() => !this.dpr || this.pittore.inchiostra(Math.round(c * this.dpr)));
    }
    const prepara = (tempo) => {
      do {
        if (this.S !== S || !this.pittore) return;
        if (opere[0]()) opere.shift();
      } while (opere.length && tempo?.timeRemaining() > 8);
      if (opere.length) aRiposo(prepara);
    };
    aRiposo(prepara);
    this._chiedi();
  }

  /** `f => ({ bordo, spessore, riempi, testo, coloreTesto, sopra })`, o null per non disegnarla. */
  aspetto(fn) {
    this._aspetto = fn;
    this.ridisegna();
  }

  /** È cambiato qualcosa da cui dipende `aspetto`. */
  ridisegna() {
    this._spogliate = true;
    this._chiedi();
  }

  opacita(id, valore, anima = true) {
    const s = this._strato(id);
    s.meta = limita(valore, 0, 1);
    if (!anima || !this._disegnata) s.opacita = s.meta;
    this._chiedi();
  }

  /** Lo strato si vede solo dentro queste sagome; null = tutto. */
  maschera(id, ids) {
    const s = this._strato(id);
    if (ids && !s.canale) {
      s.canale = [1, 2, 3].find((c) => !this.strati.some((x) => x.canale === c));
      if (!s.canale) throw new Error('mappa: al massimo tre strati con la maschera');
      this.S?.punta(s.canale, null, true);
    }
    s.maschera = ids ? insiemeDi(ids) : null;
    if (s.canale) this.S?.punta(s.canale, s.maschera, !this._disegnata);
    this._chiedi();
  }

  /** Scurisce tutto tranne queste sagome; null = via il velo. */
  velo(ids, forza = 0.55) {
    this.metaForza = ids ? limita(forza, 0, 1) : 0;
    if (ids) {
      this.velati = insiemeDi(ids);
      this.S?.punta(0, this.velati, this.forza === 0);
    }
    if (!this._disegnata) this.forza = this.metaForza;
    this._chiedi();
  }

  /** { ids, margine } porta a quelle sagome, con attorno `margine` volte la loro larghezza; { tutto: true } a
   *  tutta l'immagine. */
  inquadra({ ids, tutto = false, margine = 1, anima = true } = {}) {
    this._inquadrato = { ids: ids && [...ids], tutto, margine };
    this._ripeti(anima);
  }

  /** Avvicina (o allontana, sotto 1) tenendo fermo il centro. */
  avvicina(fattore = 1.6) {
    const { cx, cy } = this._area();
    this._zoom(cx, cy, fattore, 90);
  }

  /** Quanto dei quattro lati è coperto da pannelli: le inquadrature si centrano in quello che resta. */
  bordi(orli) {
    const prima = this._area(), prossimi = { sopra: 0, destra: 0, sotto: 0, sinistra: 0, ...orli };
    if (Object.keys(prossimi).every((k) => prossimi[k] === this.orli[k])) return;
    this.orli = prossimi;
    if (!this.l) return;
    if (this._inquadrato) this._ripeti(true);
    else {
      const ora = this._area(), { x, y, s } = this.v;
      this._poni(x + (ora.cx - prima.cx) / s, y + (ora.cy - prima.cy) / s, s);
      this._rientra();
    }
  }

  /** Le immagini di uno strato sono cambiate: { id, url }. Le vecchie restano finché arrivano le nuove. */
  aggiorna({ id, url }) {
    const s = this._strato(id);
    s.url = url;
    for (const [chiave, t] of s.tessere) {
      t.freno?.abort();
      if (t.tex) t.vecchia = true;
      else s.tessere.delete(chiave);
    }
    this._chiedi();
  }

  /** Dove si sta guardando: il punto al centro, la scala, e le misure della tela in punti di pagina. */
  get vista() {
    return { x: this.v.x, y: this.v.y, scala: this.v.s, larghezza: this.l || 0, altezza: this.h || 0 };
  }

  /** Dal punto dell'immagine a quello della tela, e ritorno: per appoggiare qualcosa accanto a un pezzo. */
  schermo(x, y) {
    const { cx, cy } = this._area();
    return [(x - this.v.x) * this.v.s + cx, (y - this.v.y) * this.v.s + cy];
  }

  punto(sx, sy) {
    const { cx, cy } = this._area();
    return [(sx - cx) / this.v.s + this.v.x, (sy - cy) / this.v.s + this.v.y];
  }

  /** 'tocca' e 'sopra' ({ id, x, y, sx, sy }), 'vista'. Restituisce la funzione per smettere. */
  su(evento, fn) {
    if (!this.chi.has(evento)) this.chi.set(evento, new Set());
    this.chi.get(evento).add(fn);
    return () => this.chi.get(evento).delete(fn);
  }

  distruggi() {
    if (this._finita) return;
    this._finita = true;
    cancelAnimationFrame(this._atteso);
    this._occhio.disconnect();
    this._via.abort();
    rete.mappe.delete(this);
    this._coda = [];
    for (const t of this._inVolo) t.freno.abort();
    for (const t of this._arrivate) t.immagine?.close();
    for (const s of this.strati) for (const t of s.tessere.values()) this._butta(t);
    this.pittore?.chiudi();
    this.pittore = null;
    this.chi.clear();
    this._mirino?.remove();
    this.tela.remove();
    if (this._posato) this.contenitore.style.position = '';
  }

  // --- la tela

  /** Uno strato che non si vede affatto: trasparente, o con una maschera senza sagome. */
  _spento(s) {
    if (s.opacita === 0 && s.meta === 0) return true;
    return s.canale > 0 && s.maschera?.size === 0 && this.S?.ferme !== false;
  }

  _strato(id) {
    const s = this.strati.find((x) => x.id === id);
    if (!s) throw new Error(`mappa: lo strato ${id} non c'è`);
    return s;
  }

  _pittore() {
    try {
      this.pittore = new PittoreGL(this.tela);
    } catch {
      this.pittore = new Pittore2D(this.tela);
    }
    this._carattere();
    if (this.S) {
      this.S.daCapo();
      this.pittore.sagome(this.S);
    }
  }

  /** Il carattere dei numeri viene dalla pagina; se deve ancora arrivare si ridisegna appena c'è. */
  _carattere() {
    const famiglia = getComputedStyle(this.contenitore).getPropertyValue('--testo').trim();
    if (famiglia === this._famiglia && this.pittore.famiglia !== undefined) return;
    this._famiglia = famiglia;
    this.pittore.carattere(famiglia);
    const tipo = famiglia && `600 20px ${famiglia}`;
    try {
      if (!tipo || document.fonts.check(tipo, '0123456789')) return;
      document.fonts.load(tipo, '0123456789').then(() => {
        this.pittore?.carattere(famiglia);
        this._chiedi();
      }, () => {});
    } catch { /* un nome che il browser non capisce: resta il carattere di sistema */ }
  }

  _misura(e) {
    if (this._finita) return;
    if (getComputedStyle(this.contenitore).position === 'static') {
      this.contenitore.style.position = 'relative';     // la tela lo riempie: ha bisogno di un appoggio
      this._posato = true;
    }
    const { width: l, height: h } = e?.contentRect || this.tela.getBoundingClientRect();
    if (!l || !h) {
      this.l = this.h = 0;
      return;
    }
    const densita = Math.min(devicePixelRatio || 1, 3), esatta = e?.devicePixelContentBoxSize?.[0];
    let [L, A] = [Math.round(l * densita), Math.round(h * densita)];
    // i punti esatti dello schermo, se tornano con la densità: qualche browser li dà senza contarla
    const torna = esatta && Math.abs(esatta.inlineSize - L) < 2 && Math.abs(esatta.blockSize - A) < 2;
    if (torna) [L, A] = [esatta.inlineSize, esatta.blockSize];
    if (this.tela.width !== L || this.tela.height !== A) [this.tela.width, this.tela.height] = [L, A];
    const nuova = !this.l;
    Object.assign(this, { l, h, dpr: L / l });
    this._carattere();
    if (nuova && !this.v.s) this.v.s = this._minimo();
    // cambiata la finestra si resta sulla stessa cosa: l'inquadratura chiesta, o il punto che era al centro
    if (this._inquadrato) this._ripeti(false);
    else this._poni(...this._dentro(this.v.x, this.v.y, limita(this.v.s, this._minimo(), this._massimo())));
    if (this._disegnata) this._fotogramma(performance.now());       // subito: cambiare misura svuota la tela
    else this._chiedi();
  }

  /** La parte di tela che si vede davvero, tolti i pannelli che la coprono. */
  _area() {
    const o = this.orli, l = Math.max((this.l || 0) - o.sinistra - o.destra, 40);
    const h = Math.max((this.h || 0) - o.sopra - o.sotto, 40);
    return { l, h, cx: o.sinistra + l / 2, cy: o.sopra + h / 2 };
  }

  _minimo() {
    const { l, h } = this._area();
    return 0.96 * Math.min(l / this.larghezza, h / this.altezza);
  }

  _massimo() {
    return Math.max(this.massimo, this._minimo());
  }

  /** Riporta il centro dove l'immagine non si perde: in mezzo se ci sta tutta, se no mai oltre il bordo. */
  _dentro(x, y, s) {
    const { l, h } = this._area();
    const asse = (v, lato, libero) => {
      const m = limita(libero / s - lato / 2, 0, lato / 2);
      return limita(v, m, lato - m);
    };
    return [asse(x, this.larghezza, l), asse(y, this.altezza, h), s];
  }

  _poni(x, y, s) {
    Object.assign(this.v, { x, y, s });
    this._chiedi();
  }

  // --- movimenti: ognuno è una funzione (ora, dt) che muove la vista e dice se deve continuare

  _muovi(passo, meta, scala = null) {
    this._moto = passo;
    this._meta = meta;          // dove si arriva: le tessere si chiedono già per lì
    this._scala = scala;        // a che scala, se si sta ingrandendo: altri scatti di rotella si sommano
    this._chiedi();
  }

  _ferma() {
    this._moto = this._meta = this._scala = null;
  }

  /** Insegue una scala tenendo il punto `ax, ay` dell'immagine sotto il punto `px, py` della tela. */
  _insegui(ax, ay, px, py, meta, tempo) {
    const { cx, cy } = this._area();
    const posto = (s) => this._dentro(ax - (px - cx) / s, ay - (py - cy) / s, s);
    const fine = posto(meta);
    if (this._calma.matches) {
      this._ferma();
      this._poni(...fine);
      return;
    }
    this._muovi((ora, dt) => {
      const manca = Math.log(meta / this.v.s), arrivata = Math.abs(manca) < 0.0008;
      this._poni(...(arrivata ? fine : posto(this.v.s * Math.exp(manca * (1 - Math.exp(-dt / tempo))))));
      return !arrivata;
    }, { x: fine[0], y: fine[1], s: meta }, meta);
  }

  _zoom(px, py, fattore, tempo) {
    if (!this.l) return;
    const meta = limita((this._scala || this.v.s) * fattore, this._minimo(), this._massimo());
    this._inquadrato = Math.abs(meta - this._minimo()) < 1e-9 ? { tutto: true } : null;
    this._insegui(...this.punto(px, py), px, py, meta, tempo);
  }

  /** Va verso un centro nuovo alla stessa scala (le frecce). */
  _scorri(dx, dy) {
    const da = this._moto && this._meta ? this._meta : this.v, s = this.v.s;
    const [x, y] = this._dentro(da.x + dx / s, da.y + dy / s, s);
    this._inquadrato = null;
    if (this._calma.matches) {
      this._poni(x, y, s);
      return;
    }
    this._muovi((ora, dt) => {
      const q = 1 - Math.exp(-dt / 90), v = this.v, arrivata = Math.hypot(x - v.x, y - v.y) * s < 0.4;
      this._poni(...(arrivata ? [x, y, s] : [v.x + (x - v.x) * q, v.y + (y - v.y) * q, s]));
      return !arrivata;
    }, { x, y, s });
  }

  /** Lo slancio dopo un trascinamento (punti di pagina al millisecondo); fuori dai bordi frena e torna. */
  _scivola(vx, vy) {
    const { v } = this, s = v.s;
    const [mx, my] = this._dentro(v.x - (vx * SLANCIO) / s, v.y - (vy * SLANCIO) / s, s);
    if (this._calma.matches) {
      this._poni(...this._dentro(v.x, v.y, s));
      return;
    }
    this._muovi((ora, dt) => {
      const f = Math.exp(-dt / SLANCIO), torna = 1 - Math.exp(-dt / 75);
      let x = v.x - (vx * SLANCIO * (1 - f)) / s, y = v.y - (vy * SLANCIO * (1 - f)) / s;
      [vx, vy] = [vx * f, vy * f];
      const [dx, dy] = this._dentro(x, y, s);
      if (dx !== x) [x, vx] = [x + (dx - x) * torna, vx * Math.exp(-dt / 45)];
      if (dy !== y) [y, vy] = [y + (dy - y) * torna, vy * Math.exp(-dt / 45)];
      const ferma = Math.hypot(vx, vy) < 0.012 && Math.hypot(dx - x, dy - y) * s < 0.4;
      this._poni(ferma ? dx : x, ferma ? dy : y, s);
      return !ferma;
    }, { x: mx, y: my, s });
  }

  /** Se la vista è finita fuori misura o fuori bordo, ci torna piano. */
  _rientra(px, py) {
    const { v } = this, s = limita(v.s, this._minimo(), this._massimo()), [x, y] = this._dentro(v.x, v.y, s);
    if (Math.abs(s / v.s - 1) > 1e-6) {
      const { cx, cy } = this._area();
      this._insegui(...this.punto(px ?? cx, py ?? cy), px ?? cx, py ?? cy, s, 90);
    } else if (x !== v.x || y !== v.y) this._scivola(0, 0);
  }

  _ripeti(anima) {
    const m = this._bersaglio(this._inquadrato);
    this._manca = !m;
    if (!m) return;
    if (!anima || this._calma.matches || !this._disegnata) {
      this._ferma();
      this._poni(m.x, m.y, m.s);
    } else this._vola(m);
  }

  _bersaglio({ ids, tutto, margine }) {
    if (!this.l) return null;
    const minimo = this._minimo();
    if (tutto) return { x: this.larghezza / 2, y: this.altezza / 2, s: minimo };
    const quali = (ids || []).map((id) => this.S?.indice.get(id)).filter((i) => i !== undefined);
    if (!quali.length) return null;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, lato = 0;
    for (const i of quali) {
      const [a, b, c, d] = this.S.scatole.subarray(4 * i, 4 * i + 4);
      [x0, y0, x1, y1] = [Math.min(x0, a), Math.min(y0, b), Math.max(x1, c), Math.max(y1, d)];
      lato += Math.max(c - a, d - b) / quali.length;
    }
    const { l, h } = this._area(), m = 2 * margine * lato;
    const s = limita(Math.min(l / (x1 - x0 + m), h / (y1 - y0 + m)), minimo, this._massimo());
    const [x, y] = this._dentro((x0 + x1) / 2, (y0 + y1) / 2, s);
    return { x, y, s };
  }

  /** Il volo di van Wijk e Nuij: se la meta è lontana si allarga, si sposta e stringe, sempre alla stessa
   *  velocità percepita. */
  _vola(m) {
    const da = { ...this.v }, { l } = this._area();
    const w0 = l / da.s, w1 = l / m.s, dx = m.x - da.x, dy = m.y - da.y, d = Math.hypot(dx, dy);
    let strada, S;
    if (d * da.s < 1) {
      const k = Math.log(w1 / w0);
      S = Math.abs(k) / 1.4;
      strada = (t) => [t, w0 * Math.exp(k * t)];
    } else {
      const conti = (rho) => {
        const r2 = rho * rho, b0 = (w1 * w1 - w0 * w0 + r2 * r2 * d * d) / (2 * w0 * r2 * d);
        const b1 = (w1 * w1 - w0 * w0 - r2 * r2 * d * d) / (2 * w1 * r2 * d);
        const a0 = Math.log(Math.sqrt(b0 * b0 + 1) - b0), a1 = Math.log(Math.sqrt(b1 * b1 + 1) - b1);
        return { rho, a0, S: (a1 - a0) / rho, colmo: a0 < 0 && a1 > 0 ? w0 * Math.cosh(a0) : 0 };
      };
      // più larga dell'immagine intera non serve: in quel caso il volo si schiaccia
      const largo = l / this._minimo();
      let c = conti(1.35);
      if (c.colmo > largo) c = conti(Math.sqrt((2 * largo) / d));
      S = c.S;
      strada = (t) => {
        const r = c.rho * t * S + c.a0, C = Math.cosh(c.a0);
        return [(w0 / (c.rho * c.rho * d)) * (C * Math.tanh(r) - Math.sinh(c.a0)), (w0 * C) / Math.cosh(r)];
      };
    }
    if (d * da.s < 1 && Math.abs(Math.log(w1 / w0)) < 0.002) {
      this._ferma();
      this._poni(m.x, m.y, m.s);
      return;
    }
    const dura = limita(S * 330, 260, 1300);
    let t = 0;
    this._muovi((ora, dt) => {
      t = Math.min(1, t + dt / dura);
      const [u, w] = strada(t * t * (3 - 2 * t));
      if (t < 1) this._poni(da.x + u * dx, da.y + u * dy, l / w);
      else this._poni(m.x, m.y, m.s);
      return t < 1;
    }, m);
  }

  // --- gesti

  _ascolta() {
    const { signal } = this._via;
    const su = (nome, fn, altro) => this.tela.addEventListener(nome, fn, { signal, ...altro });
    su('pointerdown', (e) => this._giu(e));
    su('pointermove', (e) => this._trascina(e));
    su('pointerup', (e) => this._alza(e, false));
    su('pointercancel', (e) => this._alza(e, true));
    su('pointerleave', () => {
      this._mouse = null;
      this._passa();
    });
    su('wheel', (e) => this._rotella(e), { passive: false });
    su('keydown', (e) => this._tasto(e));
    su('blur', () => this._mira(false));
    // il pizzico sul touchpad: Chrome lo manda come rotella, Safari così
    su('gesturestart', (e) => {
      e.preventDefault();
      this._pinza = this.dita.size ? 0 : this.v.s;
    });
    su('gesturechange', (e) => {
      e.preventDefault();
      if (!this._pinza) return;
      const [px, py] = this._qui(e);
      this._zoom(px, py, (this._pinza * e.scale) / (this._scala || this.v.s), 30);
    });
    su('webglcontextlost', (e) => e.preventDefault());
    su('webglcontextrestored', () => this._risorgi());
    su('contextrestored', () => this._chiedi());
    // la densità cambia anche spostando la finestra su un altro schermo, senza che cambino le misure
    const guarda = () => {
      if (this._finita) return;
      matchMedia(`(resolution: ${devicePixelRatio}dppx)`).addEventListener('change', () => {
        guarda();
        this._misura();
      }, { once: true, signal });
    };
    guarda();
  }

  _risorgi() {
    this._pittore();
    for (const t of this.strati.flatMap((s) => [...s.tessere.values()])) {
      t.tex = t.prima = null;
      if (t.stato === 'pronta') t.stato = '';
    }
    this._memoria = 0;
    this._chiedi();
  }

  _qui(e) {
    const r = this.tela.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }

  _giu(e) {
    if (e.button) return;
    const [x, y] = this._qui(e);
    try {
      this.tela.setPointerCapture(e.pointerId);
    } catch { /* il puntatore è già andato via */ }
    this.dita.set(e.pointerId, { x, y });
    this._mira(false);
    // un dito che ferma la corsa della mappa non sta scegliendo un pezzo
    const correva = this._moto && this._corsa > 1.5, u = this._ultimo, sola = this.dita.size === 1;
    const doppio = sola && u && e.timeStamp - u.ora < DOPPIO && Math.hypot(x - u.x, y - u.y) < 32;
    // il primo tocco può aver fatto partire un volo verso il pezzo: il secondo lo lascia arrivare
    const vola = doppio && this._moto && this._inquadrato;
    if (!vola) this._ferma();
    const mouse = e.pointerType === 'mouse';
    this._tocco = sola ? { x, y, ora: e.timeStamp, correva, doppio, vola, mouse } : null;
    if (sola) this._leva = null;
    this._ultimo = null;
    this._aggancia();
  }

  /** Il punto fra le dita e l'immagine che c'è sotto: da qui si misura il gesto. */
  _aggancia() {
    const d = [...this.dita.values()].slice(0, 2);
    if (!d.length) return;
    const g = this._centro(d), [ax, ay] = this.punto(g.x, g.y);
    this._presa = { ...g, ax, ay, s: this.v.s };
    this._scia = [];
  }

  _centro([a, b]) {
    if (!b) return { x: a.x, y: a.y, d: 0 };
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, d: Math.max(Math.hypot(a.x - b.x, a.y - b.y), 20) };
  }

  _trascina(e) {
    const [x, y] = this._qui(e), dito = this.dita.get(e.pointerId);
    if (!dito) {
      if (e.pointerType === 'mouse') {
        this._mouse = [x, y];
        this._passa();
      }
      return;
    }
    Object.assign(dito, { x, y });
    const t = this._tocco;
    if (t) {
      if (Math.hypot(x - t.x, y - t.y) < (t.mouse ? 4 : 9)) return;
      this._tocco = null;
      this._ferma();
      this.tela.style.cursor = 'grabbing';
      // dopo un doppio tocco tenuto, su e giù ingrandiscono: si fa con una mano sola
      if (t.doppio && !t.mouse) this._leva = { y, px: t.x, py: t.y };
      this._aggancia();         // si parte da qui: niente salto dei primi punti
    }
    this._inquadrato = null;
    const p = this._presa, { l, h, cx, cy } = this._area();
    if (this._leva) {
      const v = this._leva;
      if (!v.a) v.a = this.punto(v.px, v.py);
      const s = limita(p.s * Math.exp((y - v.y) / 160), this._minimo(), this._massimo());
      this._poni(...this._dentro(v.a[0] - (v.px - cx) / s, v.a[1] - (v.py - cy) / s, s));
      return;
    }
    const g = this._centro([...this.dita.values()]);
    let s = g.d && p.d ? (p.s * g.d) / p.d : p.s;
    const basso = this._minimo(), alto = this._massimo();
    if (s < basso) s = basso * (s / basso) ** 0.35;
    if (s > alto) s = alto * (s / alto) ** 0.35;
    const X = p.ax - (g.x - cx) / s, Y = p.ay - (g.y - cy) / s, [dx, dy] = this._dentro(X, Y, s);
    // oltre il bordo l'immagine segue il dito sempre meno
    const molla = (oltre, lato) => (0.48 * oltre) / ((Math.abs(oltre) * 1.6) / lato + 1);
    this._poni(dx + molla((X - dx) * s, l) / s, dy + molla((Y - dy) * s, h) / s, s);
    this._scia.push({ t: e.timeStamp, x: g.x, y: g.y });
    if (this._scia.length > 12) this._scia.shift();
  }

  _alza(e, annullato) {
    if (!this.dita.delete(e.pointerId)) return;
    const t = this._tocco, scia = this._scia, [x, y] = this._qui(e);
    this._tocco = null;
    if (this.dita.size) {
      this._aggancia();
      return;
    }
    this.tela.style.cursor = this._sotto == null ? 'grab' : 'pointer';
    if (t) {
      if (t.vola) return;
      if (annullato || t.correva || e.timeStamp - t.ora > TOCCO) {
        this._rientra();
        return;
      }
      if (t.doppio) this._zoom(x, y, 2.4, 95);
      else {
        this._ultimo = { x, y, ora: e.timeStamp };
        this._scegli(x, y, t.mouse ? 5 : 12);
        if (!this._moto) this._rientra();
      }
      return;
    }
    if (this._leva) {
      this._leva = null;
      return;
    }
    if (this.v.s < this._minimo() || this.v.s > this._massimo()) {
      this._rientra(this._presa.x, this._presa.y);
      return;
    }
    // la velocità si misura sull'ultimo decimo di secondo, o fra gli ultimi due punti se ne arrivano pochi;
    // se il dito si era fermato non c'è slancio
    const ultimo = scia.at(-1), primo = scia.find((p, i) => ultimo.t - p.t < 90 || i === scia.length - 2);
    let vx = 0, vy = 0;
    if (!annullato && ultimo && e.timeStamp - ultimo.t < 60 && ultimo.t - primo.t > 8) {
      [vx, vy] = [(ultimo.x - primo.x) / (ultimo.t - primo.t), (ultimo.y - primo.y) / (ultimo.t - primo.t)];
      const forza = Math.hypot(vx, vy), tieni = forza < 0.12 ? 0 : Math.min(1, 6 / forza);
      [vx, vy] = [vx * tieni, vy * tieni];
    }
    this._scivola(vx, vy);
  }

  _rotella(e) {
    e.preventDefault();
    if (this.dita.size) return;
    const [px, py] = this._qui(e), righe = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1;
    const d = e.deltaY * righe;
    // col ctrl arriva il pizzico del touchpad, che ha passi piccoli
    const passo = e.ctrlKey ? limita(d, -40, 40) * 0.011 : limita(d, -300, 300) * 0.0029;
    if (passo) this._zoom(px, py, Math.exp(-passo), e.ctrlKey ? 35 : 75);
  }

  _tasto(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const { l, h, cx, cy } = this._area(), q = e.shiftKey ? 0.7 : 0.22;
    const frecce = { ArrowLeft: [-l, 0], ArrowRight: [l, 0], ArrowUp: [0, -h], ArrowDown: [0, h] }[e.key];
    if (frecce) this._scorri(frecce[0] * q, frecce[1] * q);
    else if (e.key === '+' || e.key === '=') this.avvicina(1.5);
    else if (e.key === '-' || e.key === '_') this.avvicina(1 / 1.5);
    else if (e.key === '0') this.inquadra({ tutto: true });
    else if (e.key === 'Enter' || e.key === ' ') this._scegli(cx, cy, 30);
    else return;
    e.preventDefault();
    this._mira(true);
  }

  /** Un cerchietto al centro per chi usa la tastiera: è lì che agisce Invio. */
  _mira(accesa) {
    if (accesa && !this._mirino) {
      this._mirino = document.createElement('div');
      this._mirino.style.cssText = 'position:absolute;width:18px;height:18px;margin:-9px;border-radius:50%;'
        + 'pointer-events:none;box-sizing:border-box;border:2px solid #fff;'
        + 'box-shadow:0 0 0 1.5px rgb(0 0 0 / .55),inset 0 0 0 1.5px rgb(0 0 0 / .55)';
      this.tela.after(this._mirino);
    }
    if (!this._mirino) return;
    const { cx, cy } = this._area();
    Object.assign(this._mirino.style, { display: accesa ? '' : 'none', left: `${cx}px`, top: `${cy}px` });
  }

  _trova(sx, sy, gioco) {
    const [x, y] = this.punto(sx, sy), i = this.S && this.v.s ? this.S.trova(x, y, gioco / this.v.s) : -1;
    return { id: i < 0 ? null : this.S.lista[i].id, x, y, sx, sy };
  }

  _scegli(sx, sy, gioco) {
    this._manda('tocca', this._trova(sx, sy, gioco));
  }

  /** Il pezzo sotto il mouse; si dice solo quando cambia. */
  _passa() {
    const nessuna = { id: null, x: 0, y: 0, sx: 0, sy: 0 };
    const t = this._mouse && !this.dita.size ? this._trova(...this._mouse, 3) : nessuna;
    if (!this.dita.size) this.tela.style.cursor = t.id === null ? 'grab' : 'pointer';
    if (t.id === (this._sotto ?? null)) return;
    this._sotto = t.id;
    this._manda('sopra', t);
  }

  _manda(evento, dati) {
    this.chi.get(evento)?.forEach((fn) => fn(dati));
  }

  // --- tessere da chiedere, da tenere, da buttare

  /** Il rettangolo dell'immagine che si vede da `v`, con tutto quello che sta sotto i pannelli. */
  _rettangolo(v) {
    const { cx, cy } = this._area();
    return [v.x - cx / v.s, v.y - cy / v.s, v.x + (this.l - cx) / v.s, v.y + (this.h - cy) / v.s];
  }

  /** Decide quali tessere servono e in che ordine; quelle in viaggio che non servono più si fermano. */
  _desidera(ora) {
    this._giro++;
    const coda = [], qui = this.v, meta = this._meta || qui, vista = this._rettangolo(meta);
    const mezzo = Math.hypot(vista[2] - vista[0], vista[3] - vista[1]) / 2;
    const vuole = (t, classe) => {
      if (t.giro === this._giro) return;
      t.giro = this._giro;
      if (t.stato === 'volo' || t.stato === 'arrivata' || (t.tex && !t.vecchia)) return;
      if (t.stato === 'errore' && ora < t.quando) return;
      const d = Math.hypot((t.r[0] + t.r[2]) / 2 - meta.x, (t.r[1] + t.r[3]) / 2 - meta.y) / mezzo;
      t.peso = classe + Math.min(d, 9) / 10;
      coda.push(t);
    };
    const tele = Math.floor(this.tetto / 1.4e6);
    const vicina = this._meta && Math.abs(Math.log2(meta.s / qui.s)) < 0.4;     // si arriva passando di qui
    for (const s of this.strati) {
      const k = s.scegli(meta.s * this.dpr, this.dpr >= 1.5);
      s.fondo.forEach((q, i) => vuole(s.tessera(...q), i ? 3 : 0));
      if (this._spento(s)) {
        // uno strato nascosto si prepara lo stesso, per ultimo: quando compare è già nitido
        if (!this._moto && this.strati.length > 1) s.finestra(k, vista).forEach((t) => vuole(t, 5));
        continue;
      }
      s.finestra(k, vista).forEach((t) => vuole(t, 1));
      if (vicina) s.finestra(k, this._rettangolo(qui)).forEach((t) => vuole(t, 1));
      if (coda.length < tele / 2) s.finestra(k, vista, 0.5).forEach((t) => vuole(t, 4));
    }
    for (const t of this._inVolo) if (t.giro !== this._giro) t.freno.abort();
    this._coda = coda.sort((a, b) => a.peso - b.peso);
    this._carica();
  }

  _carica() {
    while (rete.inVolo < INSIEME && this._coda.length) this._prendi(this._coda.shift());
  }

  async _prendi(t) {
    const freno = t.freno = new AbortController();
    t.stato = 'volo';
    rete.inVolo++;
    this._inVolo.add(t);
    try {
      // riprovando si salta la memoria del browser: potrebbe aver tenuto l'errore
      const cache = t.prove ? 'reload' : 'default';
      const r = await fetch(t.strato.url(t.k, t.x, t.y), { signal: freno.signal, cache });
      if (!r.ok) throw new Error(`tessera ${r.status}`);
      const im = await createImageBitmap(await r.blob());
      if (freno.signal.aborted || this._finita) im.close();
      else {
        Object.assign(t, { immagine: im, stato: 'arrivata', prove: 0 });
        this._arrivate.push(t);
        this._chiedi();
      }
    } catch {
      if (!freno.signal.aborted) {
        // si riprova da soli, sempre più di rado: sul telefono la rete va e viene
        const attesa = Math.min(15000, 700 * 3 ** t.prove++);
        Object.assign(t, { stato: 'errore', quando: performance.now() + attesa });
        setTimeout(() => this._chiedi(), attesa + 20);
      }
    } finally {
      if (t.freno === freno) {
        t.freno = null;
        this._inVolo.delete(t);
        if (t.stato === 'volo') {
          t.stato = '';
          if (t.giro === this._giro) this._chiedi();        // fermata, ma intanto serve di nuovo
        }
      }
      rete.inVolo--;
      for (const m of rete.mappe) m._carica();
    }
  }

  /** Passa alla scheda le tessere arrivate, poche per fotogramma per non far inciampare chi trascina. */
  _consegna() {
    const inizio = performance.now();
    while (this._arrivate.length) {
      const t = this._arrivate.shift(), im = t.immagine;
      t.immagine = null;
      if (t.stato !== 'arrivata' || t.strato.tessere.get(t.chiave) !== t) {
        im?.close();
        continue;
      }
      if (t.prima) this._libera(t, 'prima');
      if (t.tex) [t.prima, t.attesa] = [t.tex, true];
      t.tex = this.pittore.tessera(im);
      this._memoria = (this._memoria || 0) + t.tex.byte;
      Object.assign(t, { stato: 'pronta', vecchia: false, nata: 0 });
      if (performance.now() - inizio > 3) break;
    }
    return this._arrivate.length > 0;
  }

  _libera(t, quale) {
    this._memoria -= t[quale].byte;
    this.pittore?.libera(t[quale]);
    t[quale] = null;
  }

  _butta(t) {
    if (t.prima) this._libera(t, 'prima');
    if (t.tex) this._libera(t, 'tex');
    t.stato = '';
  }

  /** Oltre il tetto se ne vanno le tessere che non si vedono da più tempo. */
  _sfoltisci() {
    if (!(this._memoria > this.tetto)) return;
    const via = this.strati.flatMap((s) => s.pronte()).sort((a, b) => a.usata - b.usata);
    for (const t of via) {
      if (t.giro === this._giro || t.usata === this._quadro) continue;
      if (this._memoria <= this.tetto * 0.9) break;
      this._butta(t);
      t.strato.tessere.delete(t.chiave);
    }
  }

  /** Le tessere di uno strato da disegnare, dalla più grossolana: dove manca la giusta si vedono le altre. */
  _pila(s, vista, ora) {
    const k = s.scegli(this.v.s * this.dpr, this.dpr >= 1.5), giuste = [];
    let intero = true, ancora = false;
    const alfa = (t) => {
      if (!t.nata) t.nata = t.attesa && !this._calma.matches ? ora : -1e9;
      const a = limita((ora - t.nata) / ARRIVO, 0, 1);
      if (a < 1) ancora = true;
      else if (t.prima) this._libera(t, 'prima');
      return a;
    };
    const metti = (dove, t) => {
      const a = alfa(t);
      t.usata = this._quadro;
      if (t.prima) dove.push([t.prima, t.r, 1]);
      dove.push([t.tex, t.r, a]);
      return a;
    };
    for (const t of s.finestra(k, vista)) {
      if (!t.tex) {
        t.attesa = true;
        intero = false;
      } else if (metti(giuste, t) < 1) intero = false;
    }
    const sotto = [];
    if (!intero) {
      const [x0, y0, x1, y1] = vista;
      for (const t of s.pronte().sort((a, b) => b.k - a.k)) {
        const r = t.r;
        if (t.k !== k && r[0] < x1 && r[2] > x0 && r[1] < y1 && r[3] > y0) metti(sotto, t);
      }
    }
    return { tessere: sotto.concat(giuste), intero, ancora, opacita: s.opacita, canale: s.canale };
  }

  // --- il fotogramma

  _chiedi() {
    if (!this._atteso && !this._finita) this._atteso = requestAnimationFrame((ora) => this._fotogramma(ora));
  }

  _colore(testo) {
    if (!testo) return [0, 0, 0, 0];
    let c = this._colori.get(testo);
    if (!c) {
      this._prova ||= document.createElement('canvas').getContext('2d', { willReadFrequently: true });
      const g = this._prova;
      let vero = testo;
      if (/var\(|currentcolor/i.test(testo)) {
        this.tela.style.color = testo;
        vero = getComputedStyle(this.tela).color;
        this.tela.style.color = '';
      }
      g.clearRect(0, 0, 1, 1);
      g.fillStyle = '#000';
      g.fillStyle = vero;
      g.fillRect(0, 0, 1, 1);
      c = [...g.getImageData(0, 0, 1, 1).data].map((v) => v / 255);
      this._colori.set(testo, c);
    }
    return c;
  }

  _fotogramma(ora) {
    cancelAnimationFrame(this._atteso);
    this._atteso = 0;
    if (this._finita || !this.l) return;
    // dopo un intoppo non si salta, ma dove i fotogrammi sono pochi un volo dura lo stesso quanto deve
    const dt = this._ora ? limita(ora - this._ora, 1, 100) : 16, prima = { ...this.v };
    this._quadro = (this._quadro || 0) + 1;
    let ancora = false;
    if (this._moto) {
      if (this._moto(ora, dt)) ancora = true;
      else this._ferma();
      cancelAnimationFrame(this._atteso);
      this._atteso = 0;
    }
    const { v, S } = this, D = this.dpr, { cx, cy } = this._area();
    this._corsa = Math.hypot(v.x - prima.x, v.y - prima.y) * v.s + Math.abs(Math.log(v.s / prima.s)) * this.l;

    // velo, maschere e opacità verso il valore nuovo
    const q = this._calma.matches ? 1 : 1 - Math.exp(-dt / PASSAGGIO);
    for (const s of this.strati) {
      s.opacita = verso(s.opacita, s.meta, q);
      if (s.opacita !== s.meta) ancora = true;
    }
    this.forza = verso(this.forza, this.metaForza, q);
    if (S?.avanza(q) || this.forza !== this.metaForza) ancora = true;
    if (S?.ferme !== false) for (const s of this.strati) if (!s.maschera) s.canale = 0;     // tolta del tutto
    if (S && this._spogliate) {
      this._colori = new Map();
      S.vesti(this._aspetto, (c) => this._colore(c));
      this._spogliate = false;
    }

    if (this._consegna()) ancora = true;
    this._desidera(ora);

    const vista = this._rettangolo(v);
    const strati = this.strati.filter((s) => !this._spento(s)).map((s) => this._pila(s, vista, ora));
    if (strati.some((s) => s.ancora)) ancora = true;

    // a scala ferma l'immagine si muove di punti interi dello schermo: né le foto né i numeri tremano
    const zoomata = v.s !== this._scalaVista, s = v.s * D, c = [Math.floor(v.x), Math.floor(v.y)];
    let o = [cx * D - (v.x - c[0]) * s, cy * D - (v.y - c[1]) * s];
    if (zoomata) ancora = true;
    else o = o.map((n, i) => Math.round(n - c[i] * s) + c[i] * s);
    this._scalaVista = v.s;

    const lato = (S?.lato || 0) * v.s;
    this.pittore.disegna({
      giro: this._quadro, L: this.tela.width, A: this.tela.height, dpr: D, s, c, o, vista,
      r: [0, 0, this.larghezza, this.altezza], strati, velo: this.forza,
      k: FINEZZE.findLastIndex(([fino]) => lato <= fino),
      visibili: this._zone(vista), scelte: this._zone(vista, S?.sopra), pesate: this._pesate(vista),
      fine: limita(lato / PICCOLO, 0.3, 1),
      corpo: Math.round(Math.round(limita(0.3 * lato, ...CORPI)) * D), nitide: limita((lato - 28) / 6, 0, 1),
    });
    this._disegnata = true;
    this._sfoltisci();
    const detta = `${v.x} ${v.y} ${v.s} ${this.l} ${this.h}`;
    if (detta !== this._detta) {
      this._detta = detta;
      if (this._mouse && !this.dita.size) this._passa();
      this._manda('vista', this.vista);
    }
    this._ora = ancora ? ora : 0;
    if (ancora) this._chiedi();
    else {
      // tutto fermo: le immagini vecchie rimaste sotto a tessere che non si vedono non servono più
      for (const s of this.strati) for (const t of s.pronte()) if (t.prima) this._libera(t, 'prima');
    }
  }

  /** Le sagome che si vedono, come intervalli di indici: vicine sul tavolo sono vicine anche in elenco. */
  _zone([x0, y0, x1, y1], quali) {
    const { S } = this, zone = [];
    if (!S) return zone;
    const b = S.scatole, m = 12 / this.v.s, n = quali ? quali.length : S.n;
    let ultima = null;
    for (let j = 0; j < n; j++) {
      const i = quali ? quali[j] : j, o = 4 * i;
      if (b[o] > x1 + m || b[o + 2] < x0 - m || b[o + 1] > y1 + m || b[o + 3] < y0 - m) continue;
      if (ultima && i - ultima[1] < (quali ? 1 : 9)) ultima[1] = i + 1;
      else zone.push(ultima = [i, i + 1]);
    }
    return zone;
  }

  /** Quelle che contano per il velo o per una maschera. */
  _pesate(vista) {
    const { S } = this;
    if (!S || !(this.forza > 0 || this.strati.some((s) => s.canale))) return [];
    if (this._pesiVisti !== S.versione || this._pesiDi !== S) {
      this._pesiVisti = S.versione;
      this._pesiDi = S;
      this._conPeso = [];
      for (let i = 0; i < S.n; i++) {
        const o = S.posto(i, 4);
        if (S.tabella[o] || S.tabella[o + 1] || S.tabella[o + 2] || S.tabella[o + 3]) this._conPeso.push(i);
      }
    }
    return this._zone(vista, this._conPeso);
  }
}

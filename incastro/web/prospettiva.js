// Prospettiva in un piano: portare quattro punti su altri quattro. Le matrici sono 3x3, riga per riga.

/** La matrice che porta il quadrato di lato 1 (da in alto a sinistra, in senso orario) sui quattro punti. */
export function dalQuadrato([[x0, y0], [x1, y1], [x2, y2], [x3, y3]]) {
  const ax = x1 - x2, ay = y1 - y2, bx = x3 - x2, by = y3 - y2, sx = x0 - x1 + x2 - x3, sy = y0 - y1 + y2 - y3;
  const d = ax * by - bx * ay, g = (sx * by - bx * sy) / d, h = (ax * sy - sx * ay) / d;
  return [x1 - x0 + g * x1, x3 - x0 + h * x3, x0, y1 - y0 + g * y1, y3 - y0 + h * y3, y0, g, h, 1];
}

export const inversa = ([a, b, c, d, e, f, g, h, i]) => {
  const det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
  return [e * i - f * h, c * h - b * i, b * f - c * e,
    f * g - d * i, a * i - c * g, c * d - a * f,
    d * h - e * g, b * g - a * h, a * e - b * d].map((v) => v / det);
};

export const applica = ([a, b, c, d, e, f, g, h, i], [x, y]) => {
  const w = g * x + h * y + i;
  return [(a * x + b * y + c) / w, (d * x + e * y + f) / w];
};

/** La stessa trasformazione per il CSS, con l'origine in alto a sinistra. */
export const matrix3d = ([a, b, c, d, e, f, g, h, i]) => (
  `matrix3d(${[a, d, 0, g, b, e, 0, h, 0, 0, 1, 0, c, f, 0, i].join()})`);

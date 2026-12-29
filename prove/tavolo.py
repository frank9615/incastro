"""Finge un tavolo con i pezzi di un puzzle vero e lo fotografa con un telefono.

Serve a provare tutto il percorso (foto, unione, ritaglio, soluzione) conoscendo la risposta giusta.
Ogni foto ha una vera prospettiva: i pezzi sono spessi 2 mm e di sbieco si vede il cartone; ci sono
ombre, luce non uniforme, riflessi, rumore, colori leggermente diversi da una foto all'altra.

    python -m prove.tavolo deer tavolo_a --focale 52 --foto 5x4
"""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image

from .dati import CARTELLA, carica

W, H = 4032, 3024
SPESSORE = 2.0
BORDO = 50     # mm di tavolo inquadrati oltre i pezzi, in tutto


def legno(w, h, rng, base):
    """Un piano di legno: tavole, venature lunghe, qualche macchia. 3 px per mm."""
    q = 3
    n = (int(h * q), int(w * q))
    img = np.zeros(n, np.float32)
    for sy, sx, f in ((160, 1.2, 9), (400, 3, 7), (900, 6, 5), (24, 6, 7)):
        g = rng.standard_normal((max(4, int(n[0] / 900 * sy)), max(4, int(n[1] / 900 * sx)))).astype(np.float32)
        img += f * cv2.resize(g, n[::-1], interpolation=cv2.INTER_CUBIC)
    y = np.arange(n[0]) / q
    tavola = (y // 140).astype(int)
    img += (rng.standard_normal(tavola.max() + 1) * 6)[tavola][:, None]
    img -= 22 * np.exp(-(((y % 140) - 70) / 0.7) ** 2)[:, None]
    f = 1 + img / 110
    return np.clip(np.array(base, np.float32) * f[..., None] ** np.array([1.15, 1.0, 0.9], np.float32), 0, 255), q


def panno(w, h, rng, base):
    q = 3
    n = (int(h * q), int(w * q))
    img = rng.standard_normal(n).astype(np.float32) * 5
    img += 4 * cv2.resize(rng.standard_normal((n[0] // 60, n[1] // 60)).astype(np.float32), n[::-1],
                          interpolation=cv2.INTER_CUBIC)
    return np.clip(np.array(base, np.float32) * (1 + img[..., None] / 100), 0, 255), q


SFONDI = {
    "legno": lambda w, h, r: legno(w, h, r, (92, 134, 172)),
    "legno-scuro": lambda w, h, r: legno(w, h, r, (38, 52, 74)),
    "panno-verde": lambda w, h, r: panno(w, h, r, (78, 122, 46)),
    "bianco": lambda w, h, r: panno(w, h, r, (214, 220, 222)),
    "nero": lambda w, h, r: panno(w, h, r, (34, 32, 32)),
}


def disponi(n, passo, rng, sparsi=0.12, attaccati=0):
    """Posizioni (mm) e angoli: file ordinate alla buona, come fa una persona."""
    colonne = int(np.ceil(np.sqrt(n * 1.5)))
    righe = int(np.ceil(n / colonne))
    posti = np.array([(c, r) for r in range(righe) for c in range(colonne)])[:n].astype(float)
    xy = (posti + 0.5) * passo + rng.uniform(-sparsi, sparsi, (n, 2)) * passo
    xy[:, 1] += 4 * np.sin(xy[:, 0] / 230)
    for k in rng.choice(n - 1, attaccati, replace=False):
        d = xy[k + 1] - xy[k]
        if abs(d[1]) < passo / 2 and d[0] > 0:
            xy[k + 1] -= d * 0.24
    return xy, rng.uniform(0, 2 * np.pi, n), colonne * passo, righe * passo


def camera(cx, cy, z, incl, f_px, dim=(W, H)):
    """H(z): da un punto (x, y) a quota z del tavolo al pixel della foto. Quota positiva verso l'alto."""
    ax, ay, az = np.radians(incl)
    Rx = np.array([[1, 0, 0], [0, np.cos(ax), -np.sin(ax)], [0, np.sin(ax), np.cos(ax)]])
    Ry = np.array([[np.cos(ay), 0, np.sin(ay)], [0, 1, 0], [-np.sin(ay), 0, np.cos(ay)]])
    Rz = np.array([[np.cos(az), -np.sin(az), 0], [np.sin(az), np.cos(az), 0], [0, 0, 1]])
    R = Rx @ Ry @ Rz  # mondo -> camera, con l'asse ottico verso il tavolo
    C = np.array([cx, cy, -z])  # asse z verso il basso: il tavolo sta a z=0, la camera sopra
    K = np.array([[f_px, 0, dim[0] / 2], [0, f_px, dim[1] / 2], [0, 0, 1.0]])
    return lambda quota: K @ np.stack([R[:, 0], R[:, 1], R @ (np.array([0, 0, -quota]) - C)], 1)


def _porta(M, p):
    """Punti in millimetri portati nella foto."""
    v = np.c_[p, np.ones(len(p))] @ M.T
    return v[:, :2] / v[:, 2:]


def _sagoma(img_o_forma, p, sfuma=0.0):
    """Maschera sfumata di un poligono in pixel."""
    m = np.zeros(img_o_forma[:2], np.float32)
    cv2.fillPoly(m, [np.round(p * 8).astype(np.int32)], 1.0, cv2.LINE_AA, 3)
    return cv2.GaussianBlur(m, (0, 0), sfuma) if sfuma > 0.3 else m


def scatta(P, xy, ang, sfondo, q, Hz, luce, rng, foto, scena=None):
    """Disegna una foto. `luce`: gradiente, ombre e riflessi del tavolo, in mm. `scena`: tutto ciò che può
    andare storto su un tavolo vero (pezzi a rovescio, briciole, dita, la scatola, il pavimento oltre il bordo).
    """
    sc = scena or {}
    W, H = foto.get("dim", (globals()["W"], globals()["H"]))
    quali = sc.get("quali", range(len(xy)))
    rovescio = sc.get("rovescio", np.zeros(len(xy), bool))
    H0 = Hz(0)
    img = cv2.warpPerspective(sfondo, H0 @ np.diag([1 / q, 1 / q, 1.0]) @ np.array([[1, 0, 150 * -q], [0, 1, 150 * -q],
                              [0, 0, 1.0]]), (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    img += (rng.standard_normal((H // 2, W // 2)).astype(np.float32) * 3).repeat(2, 0).repeat(2, 1)[:H, :W, None]
    if "pavimento" in sc:
        _pavimento(img, Hz, sc["pavimento"])
    s = 1 / P.px_mm
    vis = []
    for p in range(len(xy)):
        c = H0 @ np.array([*xy[p], 1])
        c = c[:2] / c[2]
        scala = np.sqrt(abs(np.linalg.det(H0[:2, :2]))) / (H0[2] @ np.array([*xy[p], 1]))
        if -30 * scala < c[0] < W + 30 * scala and -30 * scala < c[1] < H + 30 * scala:
            vis.append((p, c, abs(scala)))
    ritagli = {}
    for p, _, _ in vis:
        col, alfa, o = P.ritaglio(quali[p])
        if rovescio[p]:
            grana = cv2.GaussianBlur(rng.standard_normal(alfa.shape).astype(np.float32), (0, 0), 0.8)[..., None]
            col = np.array(sc.get("dorso", (150, 154, 152)), np.float32) * (1 + 0.07 * grana)
        ritagli[p] = (col, alfa, o, P.contorni[quali[p]].mean(0))

    def messo(p, quota, dx=0.0, dy=0.0):
        col, alfa, o, centro = ritagli[p]
        co, si = np.cos(ang[p]) * s, np.sin(ang[p]) * s
        T = np.array([[co, -si, xy[p][0] + dx], [si, co, xy[p][1] + dy], [0, 0, 1]]) @ \
            np.diag([-1.0 if rovescio[p] else 1.0, 1, 1]) @ \
            np.array([[1, 0, o[0] - centro[0]], [0, 1, o[1] - centro[1]], [0, 0, 1.0]])
        return Hz(quota) @ T, col, alfa

    def finestra(A, alfa, largo=14):
        h, w = alfa.shape
        q4 = A @ np.array([[0, w, w, 0], [0, 0, h, h], [1, 1, 1, 1.0]])
        q4 = (q4[:2] / q4[2]).T
        a = np.maximum(np.floor(q4.min(0)).astype(int) - largo, 0)
        b = np.minimum(np.ceil(q4.max(0)).astype(int) + largo, (W, H))
        return (a, b) if (b > a).all() else None

    # prima tutte le ombre, poi i pezzi. Ogni luce fa la sua: lunga se è radente, più tenue e sfumata se è larga
    luci = luce.get("luci") or [{"ombra": luce["ombra"], "forza": luce["forza_ombra"], "sfuma": 0.7, "ferma": True}]
    for l in luci:
        ombra = np.zeros((H, W), np.float32)
        lungo = float(np.hypot(*l["ombra"]))
        for p, _, scala in vis:
            passi = [1.0] if l.get("ferma") else np.linspace(0, 1, 2 + int(lungo * scala / 5))
            A, _, alfa = messo(p, 0)
            f = finestra(A, alfa, int(14 + (lungo + 3 * l["sfuma"]) * scala))
            if f is None:
                continue
            (x0, y0), (x1, y1) = f
            d = (int(x1 - x0), int(y1 - y0))
            sposta = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1.0]])
            m = np.zeros(d[::-1], np.float32)
            for t in passi:
                m = np.maximum(m, cv2.warpPerspective(alfa, sposta @ messo(p, 0, t * l["ombra"][0], t * l["ombra"][1])[0], d))
            m = cv2.GaussianBlur(m, (0, 0), l["sfuma"] * scala)
            ombra[y0:y1, x0:x1] = np.maximum(ombra[y0:y1, x0:x1], m)
        img *= 1 - np.asarray(l["forza"], np.float32) * ombra[..., None]
    if "riflesso" in sc:
        img += sc["riflesso"]
    for p, colore in sc.get("briciole", ()):
        v = _porta(H0, p)
        a, b = np.maximum(np.floor(v.min(0)).astype(int) - 8, 0), np.minimum(np.ceil(v.max(0)).astype(int) + 9, (W, H))
        if (b - a > 2).all():
            z = img[a[1]:b[1], a[0]:b[0]]
            z *= 1 - 0.35 * _sagoma(z.shape, v - a + 3, 2.0)[..., None]
            m = _sagoma(z.shape, v - a)[..., None]
            z[:] = z * (1 - m) + np.array(colore, np.float32) * m
    for p, colore, lucido in sc.get("oggetti", ()):         # cose che non sono pezzi, appoggiate prima di loro
        v = _porta(H0, p)
        img *= 1 - 0.4 * _sagoma(img.shape, v + 3, 3.0)[..., None]
        m = _sagoma(img.shape, v)[..., None]
        sfuma = 1 + lucido * np.linspace(-1, 1, W, dtype=np.float32)[None, :, None]
        img[:] = img * (1 - m) + np.array(colore, np.float32) * sfuma * m
    cartone = np.array(sc.get("cartone", (142, 152, 158)), np.float32)
    verso_luce = -np.array(luci[0]["ombra"], float) / max(np.hypot(*luci[0]["ombra"]), 1e-6)
    for p, _, scala in vis:
        A0, col, alfa = messo(p, 0)
        f = finestra(A0, alfa)
        if f is None:
            continue
        (x0, y0), (x1, y1) = f
        d = (int(x1 - x0), int(y1 - y0))
        sposta = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1.0]])
        zona = img[y0:y1, x0:x1]
        strati = max(3, int(np.ceil(SPESSORE * scala / 2)))
        fianco = 1.0
        if scena is not None:       # il fianco verso la luce è chiaro, quello dietro è scuro
            m = cv2.GaussianBlur(cv2.warpPerspective(alfa, sposta @ A0, d), (0, 0), 2.0)
            gx, gy = cv2.Sobel(m, cv2.CV_32F, 1, 0), cv2.Sobel(m, cv2.CV_32F, 0, 1)
            fianco = 0.86 - 0.24 * ((gx * verso_luce[0] + gy * verso_luce[1]) / np.maximum(np.hypot(gx, gy), 1e-4))[..., None]
        for k in range(strati if sc.get("specchio") else 0):    # sul lucido il fianco si riflette capovolto
            m = cv2.warpPerspective(alfa, sposta @ messo(p, -SPESSORE * (1 - k / strati))[0], d)[..., None]
            zona[:] = zona * (1 - 0.5 * m) + sc["specchio"] * 0.5 * cartone * m
        for k in range(strati):
            z = SPESSORE * k / strati
            m = cv2.warpPerspective(alfa, sposta @ messo(p, z)[0], d)[..., None]
            zona[:] = zona * (1 - m) + cartone * fianco * (0.62 + 0.3 * k / strati) * m
        A = sposta @ messo(p, SPESSORE)[0]
        premolt = cv2.warpPerspective(col.astype(np.float32) * alfa[..., None], A, d)
        m = cv2.warpPerspective(alfa, A, d)[..., None]
        zona[:] = zona * (1 - m) + premolt
    if "scatola" in sc:
        _scatola(img, Hz, sc["scatola"])
    for p in sc.get("dita", ()):
        _dito(img, Hz, p)
    # luce: un lato più chiaro, un riflesso largo, vignettatura dell'obiettivo
    yy, xx = np.mgrid[0:H:16, 0:W:16].astype(np.float32)
    inv = np.linalg.inv(H0)
    m = inv @ np.stack([xx.ravel(), yy.ravel(), np.ones(xx.size)])
    mx, my = (m[0] / m[2]).reshape(xx.shape), (m[1] / m[2]).reshape(xx.shape)
    lx, ly = luce.get("metà", (700, 500))
    g = 1 + luce["pendenza"][0] * (mx / lx - 1) + luce["pendenza"][1] * (my / ly - 1)
    r2 = ((xx - W / 2) ** 2 + (yy - H / 2) ** 2) / (W / 2) ** 2
    g *= 1 - 0.10 * r2
    rif = np.zeros_like(g)
    for x, y, raggio, forza in luce["riflessi"]:
        rif += forza * np.exp(-((mx - x) ** 2 + (my - y) ** 2) / (2 * raggio ** 2))
    g = cv2.resize(g, (W, H), interpolation=cv2.INTER_CUBIC)[..., None]
    rif = cv2.resize(rif, (W, H), interpolation=cv2.INTER_CUBIC)[..., None]
    if "mano" in luce:              # l'ombra di chi scatta: copre tavolo e pezzi insieme
        o = luce["mano"]
        g = g * (1 - np.asarray(o["forza"], np.float32) * _sagoma((H, W), _porta(H0, np.array(o["sagoma"])), o["sfuma"])[..., None])
    img = (img * g + rif) * (foto["guadagno"] * np.array(foto["bilanciamento"], np.float32))
    img = img.astype(np.float32)
    # lieve distorsione dell'obiettivo rimasta dopo la correzione del telefono
    k1 = foto["k1"]
    gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    u, v = (gx - W / 2) / (W / 2), (gy - H / 2) / (W / 2)
    k = 1 + k1 * (u * u + v * v)
    img = cv2.remap(img, u * k * (W / 2) + W / 2, v * k * (W / 2) + H / 2, cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_REFLECT)
    del gx, gy, u, v, k
    img = cv2.GaussianBlur(img, (0, 0), foto["sfocatura"])
    if "mosso" in foto:
        L, a = foto["mosso"]
        n = int(np.ceil(L)) | 1
        nucleo = np.zeros((n + 2, n + 2), np.float32)
        c = (n + 1) / 2
        d = np.array([np.cos(np.radians(a)), np.sin(np.radians(a))]) * L / 2
        cv2.line(nucleo, tuple(np.round((c - d) * 16).astype(int).tolist()), tuple(np.round((c + d) * 16).astype(int).tolist()),
                 1.0, 1, cv2.LINE_AA, 4)
        img = cv2.filter2D(img, -1, nucleo / nucleo.sum(), borderType=cv2.BORDER_REFLECT)
    rumore = rng.standard_normal((H, W, 3), dtype=np.float32)
    img += rumore * (1.2 + 0.012 * np.maximum(img, 0)) * foto.get("rumore", 1.0)
    del rumore
    if foto.get("nitido"):          # i telefoni ripassano i bordi: da una parte più chiaro, dall'altra più scuro
        img += foto["nitido"] * np.clip(img - cv2.GaussianBlur(img, (0, 0), 1.6), -40, 40)
    return np.clip(img, 0, 255).astype(np.uint8)


def _pavimento(img, Hz, pav):
    """Oltre il bordo del tavolo si vede il pavimento, settanta centimetri più in basso e fuori fuoco."""
    H, W = img.shape[:2]
    fondo, q = pav["sfondo"]
    M = Hz(-700) @ np.diag([1 / q, 1 / q, 1.0]) @ np.array([[1, 0, -fondo.shape[1] / 2], [0, 1, -fondo.shape[0] / 2], [0, 0, 1.0]])
    sotto = cv2.warpPerspective(fondo, M, (W, H), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT)
    sotto = cv2.GaussianBlur(sotto, (0, 0), 3.5) * pav.get("luce", 0.7)
    bordo = np.array(pav["bordo"], float)       # poligono del piano del tavolo, in millimetri
    m = _sagoma(img.shape, _porta(Hz(0), bordo))[..., None]
    costa = np.maximum(_sagoma(img.shape, _porta(Hz(-22), bordo))[..., None] - m, 0)
    img[:] = img * m + (1 - m) * (sotto * (1 - costa) + costa * img.mean((0, 1)) * 0.45)


def _scatola(img, Hz, sca):
    """La scatola del puzzle col disegno sul coperchio, alta qualche centimetro."""
    q = np.array(sca["angoli"], float)
    ombra = _sagoma(img.shape, np.vstack([_porta(Hz(0), q + sca.get("ombra", (9, 12)))]), 14)
    img *= 1 - 0.5 * ombra[..., None]
    for z in np.linspace(0, sca["alta"], 24):
        m = _sagoma(img.shape, _porta(Hz(z), q))[..., None]
        img[:] = img * (1 - m) + np.array((120, 74, 52), np.float32) * (0.5 + 0.4 * z / sca["alta"]) * m
    f = sca["figura"]
    da = np.array([[0, 0], [f.shape[1], 0], [f.shape[1], f.shape[0]], [0, f.shape[0]]], np.float32)
    A = cv2.getPerspectiveTransform(da, _porta(Hz(sca["alta"]), q).astype(np.float32))
    m = _sagoma(img.shape, _porta(Hz(sca["alta"]), q))[..., None]
    img[:] = img * (1 - m) + cv2.warpPerspective(f.astype(np.float32), A, img.shape[1::-1], flags=cv2.INTER_AREA) * m


def _dito(img, Hz, p):
    """Un dito appoggiato: tondo, più scuro sui fianchi, con la sua ombra."""
    v = _porta(Hz(6), p)
    img *= 1 - 0.45 * _sagoma(img.shape, _porta(Hz(0), p + (4, 5)), 16)[..., None]
    m = _sagoma(img.shape, v)
    dentro = cv2.distanceTransform((m > 0.5).astype(np.uint8), cv2.DIST_L2, 3)
    tondo = np.sqrt(np.clip(dentro / max(float(dentro.max()), 1), 0, 1))[..., None]
    pelle = np.array((128, 158, 208), np.float32) * (0.55 + 0.45 * tondo)
    img[:] = img * (1 - m[..., None]) + pelle * m[..., None]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("set")
    ap.add_argument("nome")
    ap.add_argument("--focale", type=float, default=26, help="equivalente 35 mm: 26 = grandangolo, 52 = zoom 2x")
    ap.add_argument("--foto", default="4x3")
    ap.add_argument("--sfondo", default="legno", choices=list(SFONDI))
    ap.add_argument("--passo", type=float, default=37, help="distanza fra i pezzi, mm")
    ap.add_argument("--sormonto", type=float, default=0.32)
    ap.add_argument("--attaccati", type=int, default=6)
    ap.add_argument("--seme", type=int, default=1)
    a = ap.parse_args()
    t0 = time.time()
    rng = np.random.default_rng(a.seme)
    P = carica(a.set)
    n = len(P.forme)
    xy, ang, tw, th = disponi(n, a.passo, rng, attaccati=a.attaccati)
    sfondo, q = SFONDI[a.sfondo](tw + 300, th + 300, rng)
    nx, ny = map(int, a.foto.split("x"))
    so = a.sormonto
    # larghezza inquadrata: con nx foto sormontate di `so` si copre tutto il tavolo
    larg = max((tw + BORDO) / (nx - (nx - 1) * so), (th + BORDO) / (ny - (ny - 1) * so) * W / H)
    f_px = a.focale / 43.27 * np.hypot(W, H)
    z = larg * f_px / W
    alt = larg * H / W
    luce = {"ombra": rng.uniform(0.5, 1.3, 2) * rng.choice([-1, 1], 2), "forza_ombra": 0.45,
            "pendenza": rng.uniform(-0.10, 0.10, 2),
            "riflessi": [(rng.uniform(0, tw), rng.uniform(0, th), rng.uniform(60, 140), rng.uniform(8, 22))
                         for _ in range(3)]}
    uscita = CARTELLA / "tavoli" / a.nome
    uscita.mkdir(parents=True, exist_ok=True)
    camere, lavori = [], []
    for r in range(ny):
        for c in range(nx):
            cx = tw / 2 + (c - (nx - 1) / 2) * (tw + BORDO - larg) / max(nx - 1, 1) + rng.uniform(-9, 9)
            cy = th / 2 + (r - (ny - 1) / 2) * (th + BORDO - alt) / max(ny - 1, 1) + rng.uniform(-9, 9)
            zz = z * rng.uniform(0.97, 1.05)
            incl = (rng.uniform(-3, 3), rng.uniform(-3, 3), rng.uniform(-3, 3))
            Hz = camera(cx, cy, zz, incl, f_px)
            foto = {"guadagno": rng.uniform(0.94, 1.06), "bilanciamento": rng.uniform(0.97, 1.03, 3).tolist(),
                    "k1": -0.004, "sfocatura": 0.7}
            camere.append({"H0": Hz(0).tolist(), "Hs": Hz(SPESSORE).tolist(), "centro": [cx, cy, zz], "k1": foto["k1"]})
            lavori.append((len(lavori), Hz, foto, np.random.default_rng(a.seme * 1000 + len(lavori))))

    def una(lav):
        k, Hz, foto, r = lav
        im = scatta(P, xy, ang, sfondo, q, Hz, luce, r, foto)
        pil = Image.fromarray(im[..., ::-1])
        exif = pil.getexif()
        exif.get_ifd(0x8769)[0xA405] = round(a.focale)
        pil.save(uscita / f"foto_{k + 1:02d}.jpg", quality=93, exif=exif)

    with ThreadPoolExecutor(3) as ex:
        list(ex.map(una, lavori))
    (uscita / "verita.json").write_text(json.dumps({
        "set": a.set, "xy": xy.tolist(), "ang": ang.tolist(), "camere": camere, "tavolo": [tw, th],
        "focale": a.focale, "f_px": f_px, "sfondo": a.sfondo}))
    px_casella = f_px / z * np.mean([19.44, 17.86])
    print(f"{a.nome}: {len(lavori)} foto, tavolo {tw / 10:.0f}x{th / 10:.0f} cm, altezza {z / 10:.0f} cm, "
          f"{px_casella:.0f} px a casella, {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()

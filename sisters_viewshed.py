#!/usr/bin/env python3
"""
Render the Three Sisters skyline for the Seasons tree scene from real elevation data.

A ray is cast through every pixel of a panorama seen from a GPS point (default: the summit
of Pilot Butte in Bend, looking west), over a real DEM with earth curvature and atmospheric
refraction. For each pixel we keep what a renderer needs to stylise it later:

  texture A (RGB)  R = distance to the terrain (log, 0.3–300 km)
                   G = real elevation of the terrain hit (900–3300 m)
                   B = coverage (255 = terrain, 0 = sky)
  texture B (RGB)  R,G = surface normal in view space (right, up), as 0.5 + 0.5·n
                   B = ink line strength (silhouettes where a nearer ridge overlaps a farther one)

Both are written as PNGs and injected into index.html between the SISTERS_DEM markers.
The shader in index.html does the cartoon pass (toon light bands, ink lines, layered haze,
snow by true altitude), so the mountains still follow the seasons at runtime.

Elevation tiles: AWS Terrain Tiles (Terrarium encoding, public, no key), cached in ./dem_cache.

    pip install numpy pillow
    python3 sisters_viewshed.py                                # Pilot Butte, Bend
    python3 sisters_viewshed.py --lat 44.0582 --lon -121.3153  # downtown Bend (Drake Park)
    python3 sisters_viewshed.py --preview preview.png          # also save a flat-shaded check image
"""
import argparse, base64, io, json, math, os, re, sys, urllib.request

import numpy as np
from PIL import Image

R_EARTH = 6371008.8
HERE = os.path.dirname(os.path.abspath(__file__))
PEAKS = {  # name: (lat, lon) — used to report where each summit lands on screen
    "Mt Bachelor": (43.9792, -121.6886), "Broken Top": (44.0829, -121.6994),
    "South Sister": (44.1035, -121.7693), "Middle Sister": (44.1488, -121.7835),
    "North Sister": (44.1663, -121.7700), "Mt Washington": (44.3323, -121.8387),
}


def args():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--lat", type=float, default=44.0583, help="observer latitude (default Pilot Butte summit)")
    a.add_argument("--lon", type=float, default=-121.2817, help="observer longitude")
    a.add_argument("--eye", type=float, default=2.0, help="eye height above the ground, m")
    a.add_argument("--az", type=float, default=281.0, help="azimuth at the centre of the screen, degrees")
    a.add_argument("--deg-per-unit", type=float, default=10.5,
                   help="degrees of azimuth per screen-height unit (smaller = more zoomed in)")
    a.add_argument("--summit-y", type=float, default=0.215,
                   help="screen height (above the scene horizon) for the highest visible summit; "
                        "sets the vertical exaggeration")
    a.add_argument("--ground", type=float, help="observer ground elevation, m (default: highest DEM cell within ~100 m)")
    a.add_argument("--base-km", type=float, default=22.0,
                   help="terrain nearer than this sits at or below the scene horizon")
    a.add_argument("--width", type=int, default=2048)
    a.add_argument("--height", type=int, default=288)
    a.add_argument("--x-range", type=float, default=1.1, help="texture covers screen x in ±this")
    a.add_argument("--y-lo", type=float, default=-0.04, help="texture bottom, screen units from the horizon")
    a.add_argument("--y-hi", type=float, default=0.30, help="texture top")
    a.add_argument("--zoom", type=int, default=12, help="DEM tile zoom (12 ≈ 27 m/px here)")
    a.add_argument("--max-km", type=float, default=95.0)
    a.add_argument("--refraction", type=float, default=0.13)
    a.add_argument("--smooth", type=float, default=1.6, help="DEM blur (px) before normals: simpler cartoon forms")
    a.add_argument("--html", default=os.path.join(HERE, "index.html"))
    a.add_argument("--no-inject", action="store_true")
    a.add_argument("--preview", help="write a quick flat-shaded preview PNG here")
    return a.parse_args()


# ---------- DEM mosaic ----------
def tile_xy(lat, lon, z):
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def fetch_tile(z, x, y):
    cache = os.path.join(HERE, "dem_cache", str(z), str(x))
    os.makedirs(cache, exist_ok=True)
    f = os.path.join(cache, f"{y}.png")
    if not os.path.exists(f):
        url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
        with urllib.request.urlopen(url, timeout=30) as r, open(f + ".part", "wb") as o:
            o.write(r.read())
        os.replace(f + ".part", f)
    im = np.asarray(Image.open(f).convert("RGB"), dtype=np.float64)
    return im[..., 0] * 256 + im[..., 1] + im[..., 2] / 256 - 32768


class DEM:
    def __init__(self, lat0, lat1, lon0, lon1, z):
        self.z = z
        x0, y0 = tile_xy(lat1, lon0, z)
        x1, y1 = tile_xy(lat0, lon1, z)
        self.tx0, self.ty0 = int(x0), int(y0)
        tx1, ty1 = int(x1), int(y1)
        rows = []
        n = (tx1 - self.tx0 + 1) * (ty1 - self.ty0 + 1)
        print(f"DEM: {n} tiles at z{z}", file=sys.stderr)
        for ty in range(self.ty0, ty1 + 1):
            rows.append(np.hstack([fetch_tile(z, tx, ty) for tx in range(self.tx0, tx1 + 1)]))
        self.h = np.vstack(rows)
        self.mpp = 40075016.686 * math.cos(math.radians((lat0 + lat1) / 2)) / (256 * 2 ** z)

    def px(self, lat, lon):
        n = 2 ** self.z * 256
        x = (lon + 180) / 360 * n - self.tx0 * 256
        y = (1 - np.arcsinh(np.tan(np.radians(lat))) / math.pi) / 2 * n - self.ty0 * 256
        return x - 0.5, y - 0.5

    def sample(self, grid, lat, lon):
        x, y = self.px(lat, lon)
        H, W = grid.shape
        x = np.clip(x, 0, W - 1.001); y = np.clip(y, 0, H - 1.001)
        i, j = y.astype(int), x.astype(int)
        fy, fx = y - i, x - j
        g = grid
        return (g[i, j] * (1 - fx) * (1 - fy) + g[i, j + 1] * fx * (1 - fy)
                + g[i + 1, j] * (1 - fx) * fy + g[i + 1, j + 1] * fx * fy)


def blur(a, s):
    if s <= 0:
        return a
    r = int(math.ceil(s * 3)); k = np.exp(-0.5 * (np.arange(-r, r + 1) / s) ** 2); k /= k.sum()
    p = np.pad(a, r, mode="edge")
    p = np.apply_along_axis(lambda v: np.convolve(v, k, "valid"), 1, p)
    return np.apply_along_axis(lambda v: np.convolve(v, k, "valid"), 0, p)


def dest(lat, lon, az, d):
    """Points d metres from (lat, lon) along azimuth az (great circle)."""
    p1, l1, t, dr = math.radians(lat), math.radians(lon), np.radians(az), d / R_EARTH
    p2 = np.arcsin(np.sin(p1) * np.cos(dr) + np.cos(p1) * np.sin(dr) * np.cos(t))
    l2 = l1 + np.arctan2(np.sin(t) * np.sin(dr) * np.cos(p1), np.cos(dr) - np.sin(p1) * np.sin(p2))
    return np.degrees(p2), np.degrees(l2)


def bearing(lat, lon, lat2, lon2):
    p1, p2, dl = math.radians(lat), math.radians(lat2), math.radians(lon2 - lon)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360


def main():
    A = args()
    W, H = A.width, A.height
    half_az = A.x_range * A.deg_per_unit + 1
    # bounding box of every ray
    corners = [dest(A.lat, A.lon, A.az + s * half_az, A.max_km * 1000) for s in (-1, 0, 1)]
    lats = [A.lat] + [c[0] for c in corners]; lons = [A.lon] + [c[1] for c in corners]
    dem = DEM(min(lats) - 0.02, max(lats) + 0.02, min(lons) - 0.02, max(lons) + 0.02, A.zoom)
    hs = blur(dem.h, A.smooth)
    gy, gx = np.gradient(hs, dem.mpp)            # gy: +down the image = southward

    if A.ground is not None:
        ground = A.ground
    else:   # summits are easy to miss by a pixel; take the highest nearby cell so the hill's own flank stays out of view
        x, y = dem.px(A.lat, A.lon); r = max(1, int(round(100 / dem.mpp)))
        ground = float(dem.h[int(round(y)) - r:int(round(y)) + r + 1, int(round(x)) - r:int(round(x)) + r + 1].max())
    eye = ground + A.eye
    print(f"observer {A.lat:.5f},{A.lon:.5f}  ground {ground:.0f} m, eye {eye:.0f} m", file=sys.stderr)

    # rays: one per column, sampled every ~half a DEM pixel
    step = max(10.0, dem.mpp * 0.5)
    d = np.arange(300.0, A.max_km * 1000, step)
    xs = (np.arange(W) + 0.5) / W * 2 * A.x_range - A.x_range          # screen x of each column
    azs = A.az + xs * A.deg_per_unit
    drop = d ** 2 / (2 * R_EARTH) * (1 - A.refraction)

    ang = np.empty((W, d.size), np.float32)
    plat = np.empty((W, d.size)); plon = np.empty((W, d.size))
    for c in range(W):
        la, lo = dest(A.lat, A.lon, azs[c], d)
        plat[c], plon[c] = la, lo
        ang[c] = np.arctan2(dem.sample(dem.h, la, lo) - eye - drop, d)
    cmax = np.maximum.accumulate(ang, axis=1)                # horizon angle when looking past distance d

    # vertical mapping: a ray at angle θ lands at screen y = (θ - θ0)·k above the scene horizon
    i_base = np.searchsorted(d, A.base_km * 1000)
    theta0 = float(np.median(cmax[:, i_base]))                # the near forest edge ≈ scene horizon
    top = float(cmax[:, -1].max())
    k = A.summit_y / (top - theta0)
    print(f"θ0 {math.degrees(theta0):.3f}°, summit {math.degrees(top):.3f}°  →  {k * math.pi / 180:.4f} units/deg "
          f"vertical vs {1 / A.deg_per_unit:.4f} horizontal (×{k * math.pi / 180 * A.deg_per_unit:.2f})",
          file=sys.stderr)

    ys = A.y_lo + (np.arange(H) + 0.5) / H * (A.y_hi - A.y_lo)       # row 0 = bottom
    thetas = theta0 + ys / k
    depth = np.zeros((H, W)); elev = np.zeros((H, W)); nr = np.zeros((H, W)); nu = np.zeros((H, W))
    cover = np.zeros((H, W), bool)
    for c in range(W):
        idx = np.searchsorted(cmax[c], thetas)               # first sample whose horizon reaches θ
        hit = idx < d.size
        ii = np.minimum(idx, d.size - 1)
        # refine between samples so contours are smooth
        a1 = ang[c, ii]; a0 = ang[c, np.maximum(ii - 1, 0)]
        f = np.clip((thetas - a0) / np.maximum(a1 - a0, 1e-9), 0, 1)
        dd = d[ii] - step * (1 - f)
        la = plat[c, ii]; lo = plon[c, ii]
        depth[:, c] = np.where(hit, dd, 0); cover[:, c] = hit
        elev[:, c] = dem.sample(hs, la, lo)
        gxs = dem.sample(gx, la, lo); gys = -dem.sample(gy, la, lo)    # east, north gradients
        n = np.stack([-gxs, -gys, np.ones_like(gxs)], -1); n /= np.linalg.norm(n, axis=-1, keepdims=True)
        t = math.radians(azs[c])
        right = np.array([math.cos(t), -math.sin(t), 0.0])
        nr[:, c] = n @ right; nu[:, c] = n[:, 2]

    # ink: a pixel whose neighbour above is much farther away (or sky) is on a ridge's silhouette
    ink = np.zeros((H, W))
    for o in (1, 2):
        above = np.vstack([depth[o:], np.zeros((o, W))])
        jump = cover & ((~np.vstack([cover[o:], np.zeros((o, W), bool)])) | (above > depth * 1.18 + 600))
        ink = np.maximum(ink, jump * (1.0 if o == 1 else 0.55))
    ink = np.clip(blur(ink, 0.7) * 1.6, 0, 1)

    # fill the sky with the values of the skyline below so texture filtering stays clean at the edge
    for c in range(W):
        col = np.nonzero(cover[:, c])[0]
        if col.size:
            t = col.max()
            for arr in (depth, elev, nr, nu):
                arr[t + 1:, c] = arr[t, c]

    enc = lambda v, lo, hi: np.clip(np.round((v - lo) / (hi - lo) * 254 + 1), 1, 255)
    dlog = enc(np.log(np.maximum(depth, 300) / 300), 0, math.log(1000))
    imgA = np.stack([dlog, enc(elev, 900, 3300), cover * 255.0], -1)
    imgB = np.stack([np.clip(np.round(127.5 + 127.5 * nr), 0, 255), np.clip(np.round(127.5 + 127.5 * nu), 0, 255),
                     np.round(ink * 255)], -1)
    pngs = []
    for im in (imgA, imgB):
        b = io.BytesIO(); Image.fromarray(im[::-1].astype(np.uint8), "RGB").save(b, "PNG", optimize=True)
        pngs.append(base64.b64encode(b.getvalue()).decode())

    # where the summits land (for checking against a photo)
    marks = {}
    for name, (la, lo) in PEAKS.items():
        b = bearing(A.lat, A.lon, la, lo)
        x = ((b - A.az + 180) % 360 - 180) / A.deg_per_unit
        if abs(x) < A.x_range:
            c = int((x + A.x_range) / (2 * A.x_range) * W)
            col = np.nonzero(cover[:, c])[0]
            marks[name] = (round(x, 3), round(float(ys[col.max()]), 3) if col.size else None)
            print(f"  {name:14s} bearing {b:6.2f}°  screen x {x:+.3f}  skyline y {marks[name][1]}", file=sys.stderr)

    meta = dict(lat=A.lat, lon=A.lon, az=A.az, degPerUnit=A.deg_per_unit, vex=round(k * math.pi / 180 * A.deg_per_unit, 3),
                xRange=A.x_range, yLo=A.y_lo, yHi=A.y_hi, eLo=900, eHi=3300, dLogMax=round(math.log(1000), 5), w=W, h=H,
                peaks=marks)
    js = ("const SISTERS_DEM = " + json.dumps(meta, separators=(",", ":"))[:-1]
          + f',"a":"data:image/png;base64,{pngs[0]}","b":"data:image/png;base64,{pngs[1]}"}};')
    print(f"textures: {len(pngs[0]) // 1024} KB + {len(pngs[1]) // 1024} KB base64", file=sys.stderr)

    if A.preview:
        L = np.array([-0.55, 0.65, 0.52]); L /= np.linalg.norm(L)
        nt = np.sqrt(np.clip(1 - nr ** 2 - nu ** 2, 0, 1))
        lam = np.clip(nr * L[0] + nu * L[1] + nt * L[2], 0, 1)
        toon = np.where(lam > 0.62, 1.0, np.where(lam > 0.3, 0.72, 0.48))
        e = np.clip((elev - 1100) / 2057, 0, 1)
        base = np.where(e[..., None] > 0.42, [0.55, 0.53, 0.6], [0.18, 0.3, 0.26])
        base = np.where((e > 0.62)[..., None], [0.97, 0.98, 1.0], base)
        haze = (1 - np.exp(-depth / 60000))[..., None]
        col = base * toon[..., None] * (1 - haze * 0.6) + np.array([0.62, 0.72, 0.86]) * haze * 0.6
        col = col * (1 - ink[..., None] * 0.7)
        sky = np.array([0.62, 0.74, 0.9])
        col = np.where(cover[..., None], col, sky)
        Image.fromarray((np.clip(col[::-1], 0, 1) * 255).astype(np.uint8)).save(A.preview)
        print(f"preview → {A.preview}", file=sys.stderr)

    if not A.no_inject:
        html = open(A.html, encoding="utf-8").read()
        pat = re.compile(r"(// SISTERS_DEM:BEGIN[^\n]*\n).*?(\n// SISTERS_DEM:END)", re.S)
        if not pat.search(html):
            sys.exit("index.html has no // SISTERS_DEM:BEGIN … // SISTERS_DEM:END block")
        html = pat.sub(lambda m: m.group(1) + js + m.group(2), html, count=1)
        with open(A.html + ".part", "w", encoding="utf-8") as o:
            o.write(html)
        os.replace(A.html + ".part", A.html)
        print(f"injected into {A.html}", file=sys.stderr)


if __name__ == "__main__":
    main()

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
  texture C (RGB)  R = cast shadow from the key light (1 = lit), ray-traced over the DEM
                   G = fine curvature, B = broad curvature (0.5 flat, >0.5 convex crest, <0.5 gully)

All three are written as PNGs and injected into index.html between the SISTERS_DEM markers.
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
    a.add_argument("--projection", choices=("flat", "panorama"), default="flat",
                   help="flat: parallel (orthographic) rays, so every mountain keeps its true width whatever its "
                        "distance; panorama: a perspective view from the observer")
    a.add_argument("--km-per-unit", type=float, default=6.8,
                   help="flat: km across the view per screen-height unit (smaller = wider mountains)")
    a.add_argument("--center-km", type=float, default=0.29,
                   help="flat: sideways offset of the screen centre from the observer, km (+ = right)")
    a.add_argument("--look-down-deg", type=float, default=1.43,
                   help="flat: tilt the parallel rays down by this much, as if seen from higher up "
                        "(atan(extra height / distance), e.g. 1.43 ≈ 1000 m higher looking at peaks 40 km away)")
    a.add_argument("--deg-per-unit", type=float, default=10.5,
                   help="panorama: degrees of azimuth per screen-height unit (smaller = more zoomed in)")
    a.add_argument("--summit-y", type=float, default=0.215,
                   help="screen height (above the scene horizon) for the highest visible summit; "
                        "sets the vertical exaggeration")
    a.add_argument("--ground", type=float, help="observer ground elevation, m (default: highest DEM cell within ~100 m)")
    a.add_argument("--base-km", type=float, default=22.0,
                   help="terrain nearer than this sits at or below the scene horizon")
    a.add_argument("--width", type=int, default=2560)
    a.add_argument("--height", type=int, default=360)
    a.add_argument("--x-range", type=float, default=1.1, help="texture covers screen x in ±this")
    a.add_argument("--y-lo", type=float, default=-0.04, help="texture bottom, screen units from the horizon")
    a.add_argument("--y-hi", type=float, default=0.30, help="texture top")
    a.add_argument("--zoom", type=int, default=13, help="DEM tile zoom (13 ≈ 14 m/px here)")
    a.add_argument("--max-km", type=float, default=95.0)
    a.add_argument("--refraction", type=float, default=0.13)
    a.add_argument("--light", default="-0.8,0.36,0.48",
                   help="key light in view space: right, up, toward the camera (the shader reads it from the bake)")
    a.add_argument("--shadow-km", type=float, default=12.0, help="how far cast-shadow rays look for occluders")
    a.add_argument("--smooth", type=float, default=2.0, help="DEM blur (px) before normals: simpler cartoon forms")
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


def laplacian(a, mpp):
    p = np.pad(a, 1, mode="edge")
    return (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4 * a) / mpp ** 2


def main():
    A = args()
    W, H = A.width, A.height
    flat = A.projection == "flat"
    xs = (np.arange(W) + 0.5) / W * 2 * A.x_range - A.x_range          # screen x of each column
    if flat:   # parallel rays along A.az, each starting beside the observer
        side = (A.center_km + xs * A.km_per_unit) * 1000                 # metres to the right of the observer
        olat, olon = dest(A.lat, A.lon, A.az + 90, side)
        azs = np.full(W, A.az)
    else:      # a fan of rays from the observer
        olat, olon = np.full(W, A.lat), np.full(W, A.lon)
        azs = A.az + xs * A.deg_per_unit
    # bounding box of every ray (plus room for the shadow rays)
    ends = [dest(olat[c], olon[c], azs[c], A.max_km * 1000) for c in (0, W // 2, W - 1)]
    lats = [A.lat, olat[0], olat[-1]] + [e[0] for e in ends]; lons = [A.lon, olon[0], olon[-1]] + [e[1] for e in ends]
    pad = A.shadow_km / 80 + 0.02
    dem = DEM(min(lats) - pad, max(lats) + pad, min(lons) - pad, max(lons) + pad, A.zoom)
    hs = blur(dem.h, A.smooth)                     # smooth forms for the toon light bands
    gy, gx = np.gradient(hs, dem.mpp)              # gy: +down the image = southward
    lapF = laplacian(blur(dem.h, A.smooth * 0.5), dem.mpp)    # gullies & crests
    lapB = laplacian(blur(dem.h, A.smooth * 3.0), dem.mpp)    # big bowls & ridges (ambient occlusion)

    if A.ground is not None:
        ground = A.ground
    else:   # summits are easy to miss by a pixel; take the highest nearby cell so the hill's own flank stays out of view
        x, y = dem.px(A.lat, A.lon); r = max(1, int(round(100 / dem.mpp)))
        ground = float(dem.h[int(round(y)) - r:int(round(y)) + r + 1, int(round(x)) - r:int(round(x)) + r + 1].max())
    eye = ground + A.eye
    print(f"observer {A.lat:.5f},{A.lon:.5f}  ground {ground:.0f} m, eye {eye:.0f} m", file=sys.stderr)

    # the key light, given in view space (right, up, toward the camera) to match the shader, turned into a world sun
    Lv = np.array([float(v) for v in A.light.split(",")]); Lv /= np.linalg.norm(Lv)
    t0 = math.radians(A.az)
    Lw = Lv[0] * np.array([math.cos(t0), -math.sin(t0), 0]) + Lv[1] * np.array([0, 0, 1.0]) \
        - Lv[2] * np.array([math.sin(t0), math.cos(t0), 0])
    sun_el = math.asin(Lw[2]); sun_h = Lw[:2] / np.linalg.norm(Lw[:2])     # east, north
    print(f"key light: azimuth {math.degrees(math.atan2(sun_h[0], sun_h[1])) % 360:.0f}°, "
          f"elevation {math.degrees(sun_el):.0f}°", file=sys.stderr)
    ss = 20.0 * 1.06 ** np.arange(200); ss = ss[ss < A.shadow_km * 1000]

    # rays: one per column, sampled every ~half a DEM pixel
    step = max(5.0, dem.mpp * 0.5)
    d = np.arange(300.0, A.max_km * 1000, step)
    drop = d ** 2 / (2 * R_EARTH) * (1 - A.refraction)
    ang = np.empty((W, d.size), np.float32)
    cos_p, sin_p = math.cos(math.radians(A.look_down_deg)), math.sin(math.radians(A.look_down_deg))
    for c in range(W):
        la, lo = dest(olat[c], olon[c], azs[c], d)
        z = dem.sample(dem.h, la, lo) - drop                 # height, dropped by the earth's curve
        # flat: height along the screen's up axis, tilted down by look-down (m); panorama: view angle (rad)
        ang[c] = z * cos_p + d * sin_p if flat else np.arctan2(z - eye, d)
    cmax = np.maximum.accumulate(ang, axis=1)                # skyline height/angle when looking past distance d

    # vertical mapping: a ray at height/angle θ lands at screen y = (θ - θ0)·k above the scene horizon
    i_base = np.searchsorted(d, A.base_km * 1000)
    theta0 = float(np.median(cmax[:, i_base]))                # the near forest edge ≈ scene horizon
    top = float(cmax[:, -1].max())
    k = A.summit_y / (top - theta0)
    vex = k * A.km_per_unit * 1000 if flat else k * math.pi / 180 * A.deg_per_unit
    if flat:
        print(f"flat: horizon {theta0:.0f} m, summit {top:.0f} m, {A.km_per_unit} km/unit  →  vertical ×{vex:.2f}",
              file=sys.stderr)
    else:
        print(f"θ0 {math.degrees(theta0):.3f}°, summit {math.degrees(top):.3f}°  →  {k * math.pi / 180:.4f} units/deg "
              f"vertical vs {1 / A.deg_per_unit:.4f} horizontal (×{vex:.2f})", file=sys.stderr)

    ys = A.y_lo + (np.arange(H) + 0.5) / H * (A.y_hi - A.y_lo)       # row 0 = bottom
    thetas = theta0 + ys / k
    Z = lambda: np.zeros((H, W))
    depth, elev, nr, nu, shad, cF, cB = Z(), Z(), Z(), Z(), Z(), Z(), Z()
    cover = np.zeros((H, W), bool)
    lat_m = 1 / R_EARTH * 180 / math.pi
    for c in range(W):
        idx = np.searchsorted(cmax[c], thetas)               # first sample whose horizon reaches θ
        hit = idx < d.size
        ii = np.minimum(idx, d.size - 1)
        a1 = ang[c, ii]; a0 = ang[c, np.maximum(ii - 1, 0)]  # refine between samples so contours are smooth
        f = np.clip((thetas - a0) / np.maximum(a1 - a0, 1e-9), 0, 1)
        dd = d[ii] - step * (1 - f)
        la, lo = dest(olat[c], olon[c], azs[c], dd)
        depth[:, c] = np.where(hit, dd, 0); cover[:, c] = hit
        elev[:, c] = dem.sample(hs, la, lo)
        gxs = dem.sample(gx, la, lo); gys = -dem.sample(gy, la, lo)    # east, north gradients
        n = np.stack([-gxs, -gys, np.ones_like(gxs)], -1); n /= np.linalg.norm(n, axis=-1, keepdims=True)
        t = math.radians(azs[c])
        nr[:, c] = n @ np.array([math.cos(t), -math.sin(t), 0.0]); nu[:, c] = n[:, 2]
        cF[:, c] = dem.sample(lapF, la, lo); cB[:, c] = dem.sample(lapB, la, lo)
        # cast shadows: march from the hit toward the sun; soft edge grows with the distance to the occluder
        rows = np.nonzero(hit)[0]
        if rows.size:
            h0 = dem.sample(dem.h, la[rows], lo[rows]) + 4.0
            sla = la[rows, None] + sun_h[1] * ss[None] * lat_m
            slo = lo[rows, None] + sun_h[0] * ss[None] * lat_m / np.cos(np.radians(la[rows, None]))
            clear = h0[:, None] + ss[None] * math.tan(sun_el) - dem.sample(dem.h, sla, slo)
            shad[rows, c] = np.clip(np.min(clear / (ss[None] * 0.035 + 8.0), axis=1), 0, 1)

    # ink: a pixel whose neighbour above is much farther away (or sky) is on a ridge's silhouette
    ink = np.zeros((H, W))
    for o in (1, 2):
        above = np.vstack([depth[o:], np.zeros((o, W))])
        jump = cover & ((~np.vstack([cover[o:], np.zeros((o, W), bool)])) | (above > depth * 1.18 + 600))
        ink = np.maximum(ink, jump * (1.0 if o == 1 else 0.55))
    ink = np.clip(blur(ink, 0.7) * 1.6, 0, 1)

    # curvature → 0..1 around 0.5 (above 0.5 = convex crest, below = gully), scaled to this view
    cvx = lambda lap: np.clip(0.5 - 0.5 * lap / np.percentile(np.abs(lap[cover]), 97), 0, 1)
    cF, cB = cvx(cF), cvx(cB)

    # fill the sky with the values of the skyline below so texture filtering stays clean at the edge
    for c in range(W):
        col = np.nonzero(cover[:, c])[0]
        if col.size:
            t = col.max()
            for arr in (depth, elev, nr, nu, shad, cF, cB):
                arr[t + 1:, c] = arr[t, c]

    enc = lambda v, lo, hi: np.clip(np.round((v - lo) / (hi - lo) * 254 + 1), 1, 255)
    b8 = lambda v: np.clip(np.round(v * 255), 0, 255)
    dlog = enc(np.log(np.maximum(depth, 300) / 300), 0, math.log(1000))
    imgA = np.stack([dlog, enc(elev, 900, 3300), cover * 255.0], -1)
    imgB = np.stack([b8(0.5 + 0.5 * nr), b8(0.5 + 0.5 * nu), b8(ink)], -1)
    q = lambda v: np.round(b8(v) / 8) * 8                     # 32 levels is plenty and compresses far better
    imgC = np.stack([b8(shad), np.clip(q(cF), 0, 255), np.clip(q(cB), 0, 255)], -1)
    pngs = []
    for im in (imgA, imgB, imgC):
        b = io.BytesIO(); Image.fromarray(im[::-1].astype(np.uint8), "RGB").save(b, "PNG", optimize=True)
        pngs.append(base64.b64encode(b.getvalue()).decode())

    # where the summits land (for checking against a photo)
    marks = {}
    t0 = math.radians(A.az)
    for name, (la, lo) in PEAKS.items():
        b = bearing(A.lat, A.lon, la, lo)
        if flat:   # sideways distance from the observer's line of sight, along the screen's right axis
            east = math.radians(lo - A.lon) * R_EARTH * math.cos(math.radians(A.lat))
            north = math.radians(la - A.lat) * R_EARTH
            x = ((east * math.cos(t0) - north * math.sin(t0)) / 1000 - A.center_km) / A.km_per_unit
        else:
            x = ((b - A.az + 180) % 360 - 180) / A.deg_per_unit
        if abs(x) < A.x_range:
            c = int((x + A.x_range) / (2 * A.x_range) * W)
            col = np.nonzero(cover[:, c])[0]
            marks[name] = (round(x, 3), round(float(ys[col.max()]), 3) if col.size else None)
            print(f"  {name:14s} bearing {b:6.2f}°  screen x {x:+.3f}  skyline y {marks[name][1]}", file=sys.stderr)

    meta = dict(lat=A.lat, lon=A.lon, az=A.az, projection=A.projection,
                **(dict(kmPerUnit=A.km_per_unit, centerKm=A.center_km, lookDownDeg=A.look_down_deg) if flat else dict(degPerUnit=A.deg_per_unit)),
                vex=round(vex, 3),
                xRange=A.x_range, yLo=A.y_lo, yHi=A.y_hi, eLo=900, eHi=3300, dLogMax=round(math.log(1000), 5), w=W, h=H,
                light=[round(float(v), 4) for v in Lv], peaks=marks)
    js = ("const SISTERS_DEM = " + json.dumps(meta, separators=(",", ":"))[:-1]
          + "".join(f',"{key}":"data:image/png;base64,{png}"' for key, png in zip("abc", pngs)) + "};")
    print("textures: " + " + ".join(f"{len(p) // 1024} KB" for p in pngs) + " base64", file=sys.stderr)

    if A.preview:
        nt = np.sqrt(np.clip(1 - nr ** 2 - nu ** 2, 0, 1))
        lam = np.clip(nr * Lv[0] + nu * Lv[1] + nt * Lv[2], 0, 1) * np.where(shad > 0.5, 1.0, 0.35)
        toon = np.where(lam > 0.62, 1.0, np.where(lam > 0.3, 0.72, 0.48)) * (0.8 + 0.4 * cF)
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

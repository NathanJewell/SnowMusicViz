import json, glob, os, numpy as np
from anareal import beatR2
ref = json.load(open("ref.json"))
V = ["pulse", "surge", "push", "twinkle", "bright", "spawned", "glowMul"]
def stats(d):
    out = {}
    for f in sorted(glob.glob(d + "/*.json")):
        n = os.path.basename(f)[:-5]; r = json.load(open(f)); c = r["cols"]
        R = np.array([[x if isinstance(x, (int, float)) else 0 for x in row] for row in r["rows"]], float); t = R[:, 0]; m = t > 8
        lo = np.array(ref[n]["low"]); lo = lo[lo > 8]; ioi = np.minimum(np.diff(lo, prepend=-9), np.diff(lo, append=99)); tight = lo[ioi < 0.2]
        for v in V:
            x = R[m, c.index(v)]
            if v == "spawned": x = np.convolve(x, np.ones(5), "same")
            rng = np.percentile(x, 99) - np.percentile(x, 1)
            if rng < 1e-6: out.setdefault(v, []).append((np.nan,) * 4); continue
            sat = np.mean(x >= np.percentile(x, 1) + 0.97 * rng)
            xs = x; tt = t[m]
            rise = []
            for o in tight:
                i = np.searchsorted(tt, o)
                if 3 <= i < len(xs) - 12: rise.append((xs[i:i + 12].max() - xs[i - 3:i + 1].min()) / rng)
            out.setdefault(v, []).append((beatR2(tt, x, ref[n]["beats"]), (np.percentile(x, 90) - np.percentile(x, 10)) / rng, sat, np.mean(rise) if rise else np.nan))
    return {k: np.nanmedian(np.array(v, float), axis=0) for k, v in out.items()}
tags = sorted(set(os.path.basename(p)[6:] for p in glob.glob("g_old_*")))
print("per genre: old preset+engine → new.  R2 = beat-locked rhythm, spread = p10–p90 of range, sat = time saturated, tight = rise at low onsets <200 ms apart")
for tag in tags:
    a, b = stats("g_old_" + tag), stats("g_new_" + tag)
    print(f"\n== {tag}")
    for v in V:
        if v in a and v in b:
            fa, fb = a[v], b[v]; f = lambda x: "  -  " if not np.isfinite(x) else f"{x:5.2f}"
            print(f"  {v:8s} R2 {f(fa[0])}→{f(fb[0])}   spread {f(fa[1])}→{f(fb[1])}   sat {f(fa[2])}→{f(fb[2])}   tight {f(fa[3])}→{f(fb[3])}")

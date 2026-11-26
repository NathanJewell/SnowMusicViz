import json, glob, os, sys, numpy as np
if __name__ != "__main__": outdir = None
else: outdir = sys.argv[1]
ref = json.load(open("ref.json")); only = sys.argv[2:] if __name__ == "__main__" else None
EVS = ["beat","kick","bassHit","snare","hat","bar","drop"]
def flick(x):
    x = x - x.mean(); X = np.abs(np.fft.rfft(x))**2; f = np.fft.rfftfreq(len(x), 0.01)
    return X[f > 12].sum() / (X[f > 0.2].sum() + 1e-12)
def beatR2(t, x, beats, nb=16):
    b = np.asarray(beats)
    if len(b) < 8: return np.nan
    i = np.searchsorted(b, t) - 1; ok = (i >= 0) & (i < len(b) - 1); t, x, i = t[ok], x[ok], i[ok]
    ph = ((t - b[i]) / (b[i+1] - b[i]) * nb).astype(int) % nb
    # fold over 1 beat: mean per phase bin, R^2 of that model (on a 2 s detrended signal)
    k = 200; xs = x - np.convolve(x, np.ones(k)/k, "same")
    m = np.array([xs[ph == j].mean() if (ph == j).any() else 0 for j in range(nb)])
    return 1 - np.var(xs - m[ph]) / (np.var(xs) + 1e-12)
def grid_frac(times, beats, tol=0.035):
    b = np.asarray(beats); 
    if len(b) < 4 or len(times) == 0: return np.nan, np.nan
    g = np.sort(np.concatenate([b, (b[:-1] + b[1:]) / 2, b[:-1]*0.75 + b[1:]*0.25, b[:-1]*0.25 + b[1:]*0.75]))
    tt = np.asarray(times); tt = tt[(tt > b[0]) & (tt < b[-1])]
    if not len(tt): return np.nan, np.nan
    d = np.min(np.abs(tt[:, None] - g[None, :]), axis=1)
    chance = min(1, 2 * tol / np.median(np.diff(g)))
    return (d < tol).mean(), chance
def main():
    res = {}; evres = {}; tempo = []
    for f in sorted(glob.glob(f"{outdir}/*.json")):
        n = os.path.basename(f)[:-5]
        if n.startswith("SYN") or (only and n not in only): continue
        r = json.load(open(f)); sc = r["srcCols"]; A = np.array(r["srcRows"], float); t = A[:, 0]; ns = len(sc)
        m = t > 8   # skip warm-up
        for j, k in enumerate(sc):
            raw, nrm = A[m, 1 + j], A[m, 1 + ns + j]
            d = res.setdefault(k, {"flick": [], "flickN": [], "r2": [], "pin": [], "spread": [], "rawspread": []})
            if np.std(nrm) < 1e-6: continue
            d["flick"].append(flick(raw)); d["flickN"].append(flick(nrm)); d["r2"].append(beatR2(t[m], nrm, ref[n]["beats"]))
            d["pin"].append(np.mean((nrm >= 0.98) | (nrm <= 0.02))); d["spread"].append(np.percentile(nrm, 90) - np.percentile(nrm, 10))
            d["rawspread"].append(np.percentile(raw, 90) - np.percentile(raw, 10))
        ev = {}
        for e in r["events"]: ev.setdefault(e[0], []).append(e[1])
        dur = t[-1] - 8
        for k in EVS:
            tt = np.array([x for x in ev.get(k, []) if x > 8])
            g, ch = grid_frac(tt, ref[n]["beats"]); lo = np.array(ref[n]["low"])
            prec = np.mean([np.min(np.abs(lo - x)) < 0.05 for x in tt]) if len(tt) and len(lo) else np.nan
            evres.setdefault(k, []).append((len(tt) / dur, g, ch, prec))
        bpm = [row[r["cols"].index("bpm")] for row in r["rows"]][-1]; rt = ref[n]["tempo"]
        fold = lambda b: b * 2 ** np.round(np.log2(rt / b)) if b > 0 else 0
        tempo.append((n, round(bpm, 1), round(rt, 1), bool(bpm > 0 and abs(fold(bpm) - rt) / rt < 0.04)))
    print(f"{'source':8s} {'flickRaw':>8s} {'flickN':>7s} {'beatR2':>7s} {'pinned':>7s} {'spread':>7s} {'rawSprd':>7s}")
    for k, d in res.items():
        if not d["flick"]: continue
        md = lambda v: np.nanmedian(v)
        print(f"{k:8s} {md(d['flick']):8.3f} {md(d['flickN']):7.3f} {md(d['r2']):7.3f} {md(d['pin']):7.2f} {md(d['spread']):7.2f} {md(d['rawspread']):7.2f}")
    print(f"\n{'event':8s} {'rate/s':>7s} {'onGrid':>7s} {'chance':>7s} {'lowPrec':>7s}")
    for k, v in evres.items():
        v = np.array(v, float)
        if np.nansum(v[:, 0]) == 0: continue
        print(f"{k:8s} {np.nanmedian(v[:,0]):7.2f} {np.nanmedian(v[:,1]):7.2f} {np.nanmedian(v[:,2]):7.2f} {np.nanmedian(v[:,3]):7.2f}")
    ok = sum(x[3] for x in tempo); print(f"\ntempo within 4% (octave-folded) of librosa: {ok}/{len(tempo)}")
    print("misses:", [x[:3] for x in tempo if not x[3]])
if __name__ == '__main__': main()

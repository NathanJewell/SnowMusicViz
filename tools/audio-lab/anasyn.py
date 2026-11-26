import json, sys, numpy as np
out = sys.argv[1]; gt = json.load(open("SYN_rates.gt.json")); r = json.load(open(f"{out}/SYN_rates.json"))
cols = r["cols"]; rows = np.array([[x if isinstance(x,(int,float)) else 0 for x in row] for row in r["rows"]], float)
src = np.array(r["srcRows"], float); sc = r["srcCols"]; n = len(sc)
t = src[:,0]; RAW = {k: src[:,1+i] for i,k in enumerate(sc)}; NRM = {k: src[:,1+n+i] for i,k in enumerate(sc)}
ev = {}; [ev.setdefault(e[0], []).append(e[1]) for e in r["events"]]
ev = {k: np.array(v) for k, v in ev.items()}
def match(det, ref, lo=-0.02, hi=0.07):
    det = np.asarray(det); used = np.zeros(len(det), bool); tp = 0
    for x in ref:
        c = np.where((det - x >= lo) & (det - x <= hi) & ~used)[0]
        if len(c): used[c[0]] = True; tp += 1
    return tp, len(ref), len(det)
def depth(sig, times, ioi):
    d = []
    for x in times:
        m = (t >= x) & (t < x + ioi); m0 = (t >= x - 0.02) & (t < x + 0.01)
        if m.sum() < 2: continue
        seg = sig[m]; d.append(seg.max() - min(seg[-3:].min(), sig[m0].min() if m0.any() else 9))
    return np.mean(d) if d else np.nan
want = ["kick","bassHit","bass","bassP","bandA"]
print(f"{'section':28s} {'kick R/P':>9s} {'bassHit':>10s} | depth per hit: " + " ".join(f"{k:>6s}r/n" for k in want))
for t0, t1, name, s16 in gt["sections"]:
    sel = lambda a: np.array([x for x in a if t0 + 0.5 <= x < t1 - 0.3])
    kt = sel(gt["kick"]); bt = sel(gt["bass"]); kd = sel(ev.get("kick", []))
    ref = kt if len(kt) else bt
    tp, nr, nd = match(kd, kt) if len(kt) else (0, 0, len(kd))
    bd = sel(ev.get("bassHit", [])); lowref = np.unique(np.round(np.concatenate([kt, bt]), 3)) if len(kt)+len(bt) else []
    btp, bnr, bnd = match(bd, lowref)
    ioi = np.median(np.diff(ref)) if len(ref) > 2 else 0.2
    deps = []
    for k in want:
        deps.append(f"{depth(RAW[k], ref, ioi):5.2f}/{depth(NRM[k], ref, ioi):4.2f}")
    rp = f"{tp}/{nr} {nd}" if nr else f"-- {nd}"
    bp = f"{btp}/{bnr} {bnd}"
    print(f"{name:28s} {rp:>9s} {bp:>10s} | " + " ".join(f"{d:>10s}" for d in deps))

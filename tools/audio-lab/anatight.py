import json, glob, os, sys, numpy as np
outdir = sys.argv[1]; ref = json.load(open("ref.json")); srcs = sys.argv[2].split(",") if len(sys.argv) > 2 else ["bass","bassP","bandA","kick"]
bins = [(0, 0.16), (0.16, 0.25), (0.25, 0.4), (0.4, 9)]
acc = {(s, b): [] for s in srcs for b in bins}; rec = {b: [] for b in bins}
for f in sorted(glob.glob(f"{outdir}/*.json")):
    n = os.path.basename(f)[:-5]
    if n.startswith("SYN"): continue
    r = json.load(open(f)); sc = r["srcCols"]; A = np.array(r["srcRows"], float); t = A[:, 0]; ns = len(sc)
    lo = np.array(ref[n]["low"]); lo = lo[lo > 8]
    if len(lo) < 10: continue
    ioi_prev = np.diff(lo, prepend=-9); ioi_next = np.diff(lo, append=999); ioi = np.minimum(ioi_prev, ioi_next)
    kick = np.array([e[1] for e in r["events"] if e[0] in ("kick", "lowHit", "bassHit")])
    for b in bins:
        sel = lo[(ioi >= b[0]) & (ioi < b[1])]
        if len(sel) < 5: continue
        rec[b].append(np.mean([len(kick) and np.min(np.abs(kick - x)) < 0.06 for x in sel]))
        for s in srcs:
            if s not in sc: continue
            x = A[:, 1 + ns + sc.index(s)]
            d = []
            for o in sel:
                w = int(round(min(0.1, ioi_next[lo == o][0] if (lo == o).any() else 0.1) * 100))
                i = int(round(o * 100)); 
                if i - 3 < 0 or i + w >= len(x): continue
                d.append(x[i:i + max(3, w)].max() - x[i - 3:i + 1].min())
            acc[(s, b)].append(np.mean(d))
print("low-onset spacing bins:", [f"{a*1000:.0f}-{b*1000 if b<9 else 'inf'}ms" for a, b in bins])
print("detected as low event (recall):", [f"{np.mean(rec[b]):.2f}" if rec[b] else "-" for b in bins])
for s in srcs: print(f"{s:7s} rise at onset (normalized):", [f"{np.mean(acc[(s,b)]):.3f}" if acc[(s,b)] else "-" for b in bins])

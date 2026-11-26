import json, glob, os, sys, numpy as np
sys.argv += [] ; outdir = sys.argv[1]; ref = json.load(open("ref.json"))
from anareal import beatR2, grid_frac  # reuse
GROUPS = {
 "EDM/House": ["AO_rest033-kay_grove_-_", "Raving_Energy", "Exit_the_Premises", "Electro_Sketch", "Club_Diver"],
 "Techno":    ["AO_dig017_tromenia_ep", "AO_tkep017", "Ouroboros", "Industrial_Cinematic"],
 "DnB/Dubstep": ["AO_Dee3-TheDnb-trax", "AO_Hfr011-mizukisLastCh", "Breaktime", "Basic_Implosion"],
 "HipHop/Trap": ["AO_ariesbeatschilltrap", "Hitman", "Cool_Vibes", "Sneaky_Snitch"],
 "Pop/Funk":  ["Daily_Beetle", "Pamgaea", "Funkorama"],
 "Rock":      ["Severe_Tire_Damage", "Big_Rock", "Volatile_Reaction"],
 "Jazz":      ["Hep_Cats", "Bossa_Antigua", "Local_Forecast_-_Elevator", "Groove_Grove"],
 "Ambient/Classical": ["Dreamer", "Darkling", "Night_Vigil", "Gymnopedie_No_1", "Movement_Proposition"],
}
EV = ["beat","kick","bassHit","snare","hat","bar"]; LV = ["bass","bassP","midP","trebP","loud","mid","treble","change","build","bandA"]
for g, songs in GROUPS.items():
    stat = {}
    for n in songs:
        f = f"{outdir}/{n}.json"
        if not os.path.exists(f): continue
        r = json.load(open(f)); sc = r["srcCols"]; A = np.array(r["srcRows"], float); t = A[:, 0]; ns = len(sc); m = t > 8
        b = np.array(ref[n]["beats"]); b = b[b > 8]
        ev = {}; [ev.setdefault(e[0], []).append(e[1]) for e in r["events"] if e[1] > 8]
        for k in EV:
            tt = np.array(ev.get(k, [])); dur = t[-1] - 8
            cov = np.mean([len(tt) > 0 and np.min(np.abs(tt - x)) < 0.07 for x in b]) if len(b) else np.nan
            gf, ch = grid_frac(tt, ref[n]["beats"])
            r2 = beatR2(t[m], A[m, 1 + ns + sc.index(k)], ref[n]["beats"]) if k in sc else np.nan
            stat.setdefault(k, []).append((len(tt) / dur, cov, (gf - ch) / (1 - ch) if gf == gf else np.nan, r2))
        for k in LV:
            x = A[m, 1 + ns + sc.index(k)]
            stat.setdefault(k, []).append((np.nan, np.nan, np.nan, beatR2(t[m], x, ref[n]["beats"])))
    print(f"\n== {g}  ({len(songs)} songs)   rate/s  beatCov  gridSkill  beatR2")
    rows = sorted(stat.items(), key=lambda kv: -np.nanmedian(np.array(kv[1])[:, 3]))
    for k, v in rows:
        v = np.array(v, float); md = lambda c: np.nanmedian(v[:, c]) if np.isfinite(v[:, c]).any() else np.nan
        print(f"   {k:8s} {md(0):6.2f} {md(1):8.2f} {md(2):9.2f} {md(3):8.3f}")

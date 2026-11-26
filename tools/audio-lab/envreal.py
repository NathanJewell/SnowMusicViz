import json, glob, os, numpy as np, soundfile as sf, scipy.signal as ss
ref = json.load(open("ref.json")); res = {}
def flick(x):
    x = x - x.mean(); X = np.abs(np.fft.rfft(x))**2; f = np.fft.rfftfreq(len(x), 0.01); return X[f > 12].sum()/X[f > 0.2].sum()
for f in sorted(glob.glob("wav/*.wav"))[::2]:
    n = os.path.basename(f)[:-4]
    if n.startswith("SYN"): continue
    y, sr = sf.read(f); hop = int(sr*0.01); y = y[:sr*60]
    sos = ss.butter(4, 150, "low", fs=sr, output="sos"); yl = ss.sosfilt(sos, y)
    N = 2048; w = np.blackman(N); fr = np.fft.rfftfreq(N, 1/sr); m = (fr >= 35) & (fr <= 150)
    E = {"fft2048": [], "lpRMS512": [], "lpRMS1024": []}
    for e in range(2048, len(y), hop):
        X = np.abs(np.fft.rfft(y[e-N:e]*w))**2; E["fft2048"].append(10*np.log10(X[m].mean()+1e-14))
        E["lpRMS512"].append(10*np.log10(np.mean(yl[e-512:e]**2)+1e-14)); E["lpRMS1024"].append(10*np.log10(np.mean(yl[e-1024:e]**2)+1e-14))
    lo = np.array(ref[n]["low"]); lo = lo[(lo > 1) & (lo < 59)]; ioi = np.minimum(np.diff(lo, prepend=-9), np.diff(lo, append=99))
    for k, v in E.items():
        v = np.maximum(np.array(v), np.max(v) - 50); t = (np.arange(len(v))*hop + 2048)/sr
        def dep(sel):
            d = []
            for o in sel:
                i = int(o*100) - 2; 
                if i < 4 or i + 8 >= len(v): continue
                d.append(v[i:i+8].max() - v[i-4:i+1].min())
            return np.mean(d) if d else np.nan
        r = res.setdefault(k, {"fl": [], "tight": [], "wide": []})
        r["fl"].append(flick(v)); r["tight"].append(dep(lo[ioi < 0.18])); r["wide"].append(dep(lo[ioi > 0.35]))
for k, r in res.items(): print(f"{k:10s} flicker>12Hz {np.median(r['fl']):.3f}  onset rise tight(<180ms) {np.nanmedian(r['tight']):5.1f} dB  wide(>350ms) {np.nanmedian(r['wide']):5.1f} dB")

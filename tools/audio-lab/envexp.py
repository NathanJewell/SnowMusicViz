import json, numpy as np, soundfile as sf, scipy.signal as ss
y, sr = sf.read("wav/SYN_rates.wav"); gt = json.load(open("SYN_rates.gt.json")); hop = int(sr*0.01)
def fftband(N, lo=35, hi=110):
    w = np.blackman(N); fr = np.fft.rfftfreq(N, 1/sr); m = (fr >= lo) & (fr <= hi); out = []
    for e in range(N, len(y), hop):
        X = np.abs(np.fft.rfft(y[e-N:e]*w))**2; out.append(10*np.log10(X[m].mean()+1e-14))
    return np.array(out), N
sos = ss.butter(4, 150, "low", fs=sr, output="sos"); yl = ss.sosfilt(sos, y)
def rms(W):
    out = [10*np.log10(np.mean(yl[e-W:e]**2)+1e-14) for e in range(W, len(y), hop)]; return np.array(out), W
cands = {"fft2048": fftband(2048), "fft1024": fftband(1024), "lpRMS1024": rms(1024), "lpRMS512": rms(512)}
def depth(sig, N, times, ioi):
    t = (np.arange(len(sig))*hop + N)/sr; d = []
    for x in times:
        m = (t >= x) & (t < x + ioi)
        if m.sum() < 2: continue
        d.append(sig[m].max() - sig[m][-2:].min())
    return np.median(d)
print(f"{'section':26s}" + "".join(f"{k:>11s}" for k in cands))
for t0, t1, name, s16 in gt["sections"]:
    ref = [x for x in (gt["kick"] if "kick" in name or "mix" in name else gt["bass"]) if t0+0.5 <= x < t1-0.3]
    ioi = np.median(np.diff(ref))
    print(f"{name:26s}" + "".join(f"{depth(s, N, ref, ioi):9.1f}dB" for s, N in cands.values()))

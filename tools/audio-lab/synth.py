import numpy as np, soundfile as sf, json
SR = 44100; rng = np.random.default_rng(1)
def lp(x, fc):
    a = np.exp(-2*np.pi*fc/SR); y = np.empty_like(x); s = 0.0
    for i, v in enumerate(x): s = (1-a)*v + a*s; y[i] = s
    return y
def kick(dur=0.35, tau=0.07):
    t = np.arange(int(dur*SR))/SR; f = 45 + 110*np.exp(-t/0.03)
    return np.sin(2*np.pi*np.cumsum(f)/SR) * np.exp(-t/tau) * 0.9
def bassnote(f0, dur, legato=False):
    n = int(dur*SR); t = np.arange(n)/SR
    saw = 2*((t*f0) % 1) - 1
    env = np.minimum(1, t/0.004)
    if not legato:
        g = 0.65*dur; env *= np.where(t < g, 1, np.exp(-(t-g)/0.012))
    return lp(saw, 280) * env * 0.55
NOISE = rng.standard_normal(SR*2)
def snare():
    n = int(0.18*SR); t = np.arange(n)/SR; x = NOISE[:n] - lp(NOISE[:n], 900); x = lp(x, 6000)
    return (x*1.6 + np.sin(2*np.pi*190*t)*0.5) * np.exp(-t/0.05) * 0.5
def hat(): n = int(0.04*SR); t = np.arange(n)/SR; x = NOISE[5000:5000+n] - lp(NOISE[5000:5000+n], 7000); return x*np.exp(-t/0.012)*0.5
SECT = 8.0
sections = []  # (name, bpm, pattern dict)
def P(**k): return k
plan = [
 ("kick 1/4 @100 (600ms)", 100, P(kick=[0,4,8,12])),
 ("kick 1/4 @128 (469ms)", 128, P(kick=[0,4,8,12])),
 ("kick 1/8 @128 (234ms)", 128, P(kick=list(range(0,16,2)))),
 ("kick 1/4 @174 (345ms)", 174, P(kick=[0,4,8,12])),
 ("kick 1/8 @174 (172ms)", 174, P(kick=list(range(0,16,2)))),
 ("kick 1/16 @128 (117ms)", 128, P(kick=list(range(16)))),
 ("bass 1/8 @128 (234ms)", 128, P(bass=list(range(0,16,2)))),
 ("bass 1/16 @128 (117ms)", 128, P(bass=list(range(16)))),
 ("bass 1/16 @174 (86ms)", 174, P(bass=list(range(16)))),
 ("bass legato 1/16 @128", 128, P(bass=list(range(16)), legato=True)),
 ("mix house @128", 128, P(kick=[0,4,8,12], bass=[2,3,6,7,10,11,14,15], snare=[4,12], hat=list(range(0,16,2)))),
 ("mix dnb @174", 174, P(kick=[0,10], bass=list(range(0,16,2)), snare=[4,12], hat=list(range(16)))),
 ("mix trap 808 @140", 140, P(kick=[0,3,6,10,11], bass=[0,3,6,10,11], snare=[8], hat=list(range(16)), b808=True)),
]
total = int(SECT*len(plan)*SR) + SR; y = np.zeros(total)
gt = {"kick":[], "bass":[], "snare":[], "hat":[], "sections":[]}
notes = [41.2, 55.0, 49.0, 61.7, 36.7, 46.2]
for si, (name, bpm, pat) in enumerate(plan):
    t0 = si*SECT; gt["sections"].append([t0, t0+SECT, name, 60/bpm/4])
    s16 = 60/bpm/4; nbars = int(SECT / (16*s16))
    t_end = t0 + SECT
    bar = 0; ni = 0
    while True:
        tb = t0 + bar*16*s16
        if tb + 16*s16 > t_end + 1e-6: break
        for step in range(16):
            ts = tb + step*s16; i = int(ts*SR)
            def add(x, g=1.0):
                j = min(len(y), i+len(x)); y[i:j] += g*x[:j-i]
            if step in pat.get("kick", []):
                add(kick(0.35 if s16 > 0.1 else s16*1.1, 0.07 if s16 > 0.1 else 0.035)); gt["kick"].append(ts)
            if step in pat.get("bass", []):
                if pat.get("b808"):
                    tt = np.arange(int(s16*2.6*SR))/SR; f = notes[ni%6]*(1+0.6*np.exp(-tt/0.02))
                    add(np.tanh(1.5*np.sin(2*np.pi*np.cumsum(f)/SR))*np.exp(-tt/0.35)*0.5)
                else:
                    add(bassnote(notes[ni % 6]*(2 if pat.get("legato") else 1), s16*(1.0 if pat.get("legato") else 1.0), pat.get("legato", False)))
                gt["bass"].append(ts); ni += 1
            if step in pat.get("snare", []): add(snare()); gt["snare"].append(ts)
            if step in pat.get("hat", []): add(hat(), 0.6 if step % 2 else 1.0); gt["hat"].append(ts)
        bar += 1
y = y / np.max(np.abs(y)) * 0.8
sf.write("wav/SYN_rates.wav", y, SR, subtype="PCM_16"); json.dump(gt, open("SYN_rates.gt.json", "w"))
print("ok", len(y)/SR, {k: len(v) for k, v in gt.items()})

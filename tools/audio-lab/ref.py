import glob, json, os, numpy as np, librosa
out = {}
for f in sorted(glob.glob("wav/*.wav")):
    n = os.path.basename(f)[:-4]
    if n.startswith("SYN"): continue
    y, sr = librosa.load(f, sr=22050)
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="time")
    # low-band onsets (≤150 Hz) as a reference for "bass hits" (kick or bass note)
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=220))
    fr = librosa.fft_frequencies(sr=sr, n_fft=2048); lo = S[(fr > 30) & (fr < 150)]
    oenv = librosa.onset.onset_strength(S=librosa.amplitude_to_db(lo), sr=sr, hop_length=220)
    lon = librosa.onset.onset_detect(onset_envelope=oenv, sr=sr, hop_length=220, units="time", delta=0.1, wait=4)
    allon = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    out[n] = {"tempo": float(np.atleast_1d(tempo)[0]), "beats": beats.tolist(), "low": lon.tolist(), "on": allon.tolist()}
    print(n, round(out[n]["tempo"], 1), len(beats), len(lon))
json.dump(out, open("ref.json", "w"))

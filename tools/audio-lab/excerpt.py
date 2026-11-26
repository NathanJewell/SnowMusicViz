import sys, os, glob, numpy as np, librosa, soundfile as sf
src, dst = sys.argv[1], sys.argv[2]
for f in sorted(glob.glob(src + "/*.mp3")):
    name = os.path.splitext(os.path.basename(f))[0].replace(" ", "_")
    out = f"{dst}/{name}.wav"
    if os.path.exists(out): continue
    dur = librosa.get_duration(path=f)
    off = min(max(0, dur * 0.25), max(0, dur - 90))
    y, sr = librosa.load(f, sr=44100, mono=True, offset=off, duration=90)
    sf.write(out, y, sr, subtype="PCM_16"); print(name, round(dur), round(off), len(y)/sr)

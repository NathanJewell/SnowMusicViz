# Audio lab — measuring the visualizer's audio engine
Runs index.html's own __offlineAnalyze in headless Chromium on real songs + synthetic ground truth.
Setup: uv venv venv && VIRTUAL_ENV=$PWD/venv uv pip install numpy scipy librosa soundfile playwright
       ./fetch_songs.sh ; venv/bin/python synth.py ; venv/bin/python ref.py
harness.py INDEX OUT wav/*.wav (GENRE="Rock" applies a preset) · anasyn.py (synthetic recall/depth vs spacing)
anareal.py (flicker, beat-R², pinning, grid) · anatight.py (tight low onsets) · anchor.py (best pulse source per genre)
genre_runs.sh + genre_eval.py (old vs new presets)

Findings (Nov 2026), before → after:
- 8th-note kicks @128 BPM recall 16/29 → 22/29; real-song low onsets <160 ms apart caught 19% → 75%
- 117/86 ms and legato bass lines: invisible → new "Bass hit" event 56/59, 72/74, 58/59
- levels pinned at 0/1 after auto-scale 30–54% → 8–15%; preset effects saturated 16–26% → 1–7%
- speed base beat-R² techno/DnB/rock 0.09/0.06/0.02 → 0.43/0.29/0.21
Causes: kick classifier clustered on dB jump (shrinks when hits are close) against old sparse kicks;
fixed envelope decay + cascaded smoothers blurred hits <200 ms apart; min/max auto-scale drift collapsed.
Noise isn't the limit (level flicker ≤0.01); a time-domain low envelope doubled flicker for +1 dB, not adopted.
Anchors: beat clock most rhythmic; kicks precise but mark only ~30–45% of beats (accents); bass hits cover
70–96% of beats (weak in rock/classical); snare & hat most precise events.

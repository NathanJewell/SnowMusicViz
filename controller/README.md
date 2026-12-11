# Snowfall LED controller (ESP32)

Firmware for the **DOMRAEM WLED LED strip controller** (ESP32, USB-C, Mic Sync, 16 A fuse, level shifter) that
drives WS2812B / SK6812 (RGB) / WS2811 pixels from its built-in microphone, the way the 💡 LED strip scene of
`index.html` does: snow drifting along the strip, sparkles on the hits, a level meter, a breathing wash, chases.

It is a lean port of the music visualiser's audio engine (kick / bass-hit / snare / hat detection, tempo and beat
clock, bars, drops, auto-levelled bands) and of the LED strip scene, with the routing tuned for music ("EDM / House"
layering: speed ← beat, flake width ← bass hits, shockwave ← kick, bursts ← snare, twinkle ← hats, brightness ←
loudness, turbulence ← energy rising, flash and hue jump ← drops).

## The simulator is the firmware

The 📟 **ESP32 controller** scene in `index.html` shows this firmware's output. It does not imitate it:
`snowfall_server.py` compiles `lib/SnowCore` — the same source files the firmware uses, with the same flags
(`lib/SnowCore/library.json`) and the same `float` — into a native library and runs it as the device does:

```
device                                        snowfall_server.py (sim/ctlsim.py + sim/snowsim.cpp)
I2S mic, 22.05 kHz ──► Analyzer::process()    source tab's audio, resampled to 22.05 kHz ──► Analyzer::process()
            every 256 samples (core 0)                    every 256 samples
Effects::render() + limitPower() at 60 fps    Effects::render() + limitPower() at 60 fps
            ──► RMT ──► LEDs (core 1)                     ──► WebSocket ──► 📟 displays
```

So a look, a layout and a song give the same LED bytes in the browser as on the strip (`test/sim_test.py` checks
the server's build against the natively built test, frame by frame, byte for byte). The scene also prints how long
the device's code takes per frame — timed on the computer, so the absolute figures are the PC's; the device prints
its own every 10 s on the serial port (see *Performance*).

It needs `g++` or `clang++` on the computer running the server (it builds on first start and after any change to the
controller's sources). Without one, the scene says so and everything else works as before. It only runs while a
display shows the 📟 scene, and the source tab only uploads audio (~90 kB/s, localhost) while it does.

## Hardware

From DOMRAEM's manual for its WLED controllers with a microphone (`src/config.h`):

| What | GPIO |
|---|---|
| LED data (level-shifted) | 16 (GPIO2 is the second output) |
| Button | 0 (also BOOT) · external button terminal: 33 |
| I2S mic SD / WS / SCK | 26 / 5 / 21 |

The mic's slot (left/right) is found automatically. If your board's silkscreen or manual differs, edit
`src/config.h`. RGBW strips (SK6812 RGBW) are not supported; set `COLOR_ORDER` for WS2811 strings that are RGB.

## Build and flash

Needs [PlatformIO](https://platformio.org/install/cli) (`pipx install platformio`, or the VS Code extension).

```sh
cd controller
pio run -t upload          # USB-C; if it won't connect, hold the button while plugging in, then release
pio device monitor         # 115200 baud: `help`, and a timing report every 10 s
```

This replaces WLED on the controller. To go back, flash WLED again from <https://install.wled.me>.

## Setup and controls

Over the serial monitor (settings are kept in flash):

```
leds 150                   number of LEDs
layout strip | ring | matrix 16
look 0..7  ·  looks        Snowfall, Snow drift, Sparkle on hits, Level meter, Soft wash, Rainbow chase, Aurora, Rave storm
bright 60                  % (overall)
power 2000                 mA budget: frames are scaled down to stay under it — set it to what your supply delivers
cycle 5                    move to the next look every 5 minutes (0 = off)
gain 6  ·  gate -66        level sensitivity (dB) · quieter than this (dBFS) counts as silence
status  ·  stats off  ·  reset
```

The 📟 scene shows the exact commands for whatever you set up there, so you can try a setup on screen and copy it.

Button: **short press** next look · **hold 1 s** next brightness step (10 → 25 → 40 → 60 → 80 → 100 %) ·
**hold 4 s** auto-cycle looks on/off (the strip blinks green / red).

## Performance

Sized for the ESP32 (240 MHz, single-precision FPU, no SIMD), so it runs in real time with plenty to spare:

- **Audio (core 0)**: 512-point FFT every 256 samples = 86 frames/s, 11.6 ms apart. Per frame: one radix-2 FFT, ~30
  `log10`s over 32 log-spaced bands, a few hundred multiply-adds. Every 0.33 s a tempo estimate (autocorrelation of
  5.9 s of onset envelope over 62 lags ≈ 30k multiply-adds). Where the browser keeps sorted histories, this keeps
  running estimates (EMAs, streaming quantiles); the one sort left (the kick / bass-note split) runs only on kick
  candidates, over ≤ 24 values.
- **LEDs (core 1)**: ≤ 160 flakes, each a Gaussian dab from a lookup table; O(LEDs) passes for trails and output.
  The RMT peripheral sends the frame while the next one is rendered (double buffer). The wire itself is the limit
  for long strips: 30 µs per LED, so 60 fps up to ~540 LEDs; up to 1024 LEDs are supported.
- **No heap allocation** after start-up, no `double` anywhere in the core (`-Wdouble-promotion`), Wi-Fi and
  Bluetooth never started (no radio noise in the mic, both cores free). Long uptimes are safe: the analysis clock
  rebases every 1000 s and the effect clock counts integer milliseconds.

On the device, every 10 s the serial port prints a line like this one (the figures here are illustrative — this
firmware has not yet been timed on the hardware):

```
60.0 fps · analysis 86.1 frames/s, 610 µs avg, 900 max (budget 11610) · effects 450 µs avg, 700 max · send 1820 µs · power ×1.00 · 124.0 BPM · live -38 dBFS · mic slot 0 · free heap 210000
```

Analysis frames/s below 86 would mean the audio task is falling behind (it isn't expected to be close).

## Tests

```sh
test/run_tests.sh
```

- `test/host_test.cpp` synthesises the visualiser's 124 BPM test beat (kick, snare, hats, a rolling bassline,
  breakdowns) and checks the analysis: no hits in room noise, tempo locked within ~5 s, kicks / snares / beats /
  bars / drops counted right. It also times the core.
- `test/sim_test.py` builds the simulator the way the server does and checks it renders every LED frame of that run
  byte-identical to the native build.
- `test/check_sync.py` checks `index.html`'s list of looks against the firmware's.

## Files

```
platformio.ini            the firmware build
src/config.h              pins and defaults
src/main.cpp              device glue: I2S mic, RMT LED output, button, serial, settings, timing report
lib/SnowCore/             the shared core: analyzer.cpp (music analysis), effects.cpp (looks, routing, patterns)
sim/snowsim.cpp           C API over the core for the simulator
sim/ctlsim.py             builds it and runs it inside snowfall_server.py
test/                     the checks above
```

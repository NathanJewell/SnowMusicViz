// Hardware and defaults for the DOMRAEM ESP32 WLED LED strip controller (USB-C, Mic Sync, 16 A fuse,
// level shifter). Pins are the ones DOMRAEM's manual gives for WLED; if yours differ, change them here.
// Everything under "Defaults" can also be changed at run time (button / serial) and is kept in flash.
#pragma once

// ---- pins
#define LED_PIN        16      // main LED data output (through the on-board level shifter); GPIO2 is the second output
#define BUTTON_PIN     0       // the on-board button (it is also the BOOT button: don't hold it while powering up)
#define BUTTON2_PIN    33      // the external push-button terminal; -1 if unused
#define MIC_SD_PIN     26      // built-in I2S microphone: data
#define MIC_WS_PIN     5       //                          word select (LRCLK)
#define MIC_SCK_PIN    21      //                          bit clock

// Which I2S slot the mic talks in depends on how its L/R pin is strapped. AUTO listens to both and follows the
// one with signal; set MIC_LEFT / MIC_RIGHT to pin it.
#define MIC_AUTO  0
#define MIC_LEFT  1
#define MIC_RIGHT 2
#define MIC_CHANNEL    MIC_AUTO

// ---- LEDs
// Byte order the chips expect: WS2812B / SK6812 (RGB) are GRB; WS2811 strings are often RGB. (RGBW strips: not supported.)
#define ORDER_GRB 0
#define ORDER_RGB 1
#define ORDER_BRG 2
#define COLOR_ORDER    ORDER_GRB
#define FPS_MAX        60      // frames per second (long strips go slower: each LED takes 30 µs on the wire)

// ---- defaults (first boot, or after `reset`)
#define DEFAULT_LEDS     60
#define DEFAULT_LAYOUT   0     // 0 strip, 1 ring, 2 serpentine matrix
#define DEFAULT_COLS     16    // matrix width
#define DEFAULT_LOOK     0     // 0 Snowfall, 1 Snow drift, 2 Sparkle on hits, 3 Level meter, 4 Soft wash, 5 Rainbow chase, 6 Aurora, 7 Rave storm
#define DEFAULT_BRIGHT   60    // %
#define DEFAULT_CYCLE    0     // minutes between automatic look changes, 0 = off
#define DEFAULT_GAIN     0     // dB, sensitivity of the levels
#define DEFAULT_GATE     -66   // dBFS: quieter than this counts as silence
// Current budget for the LEDs, in mA: the frame is scaled down to stay under it. Set it to what your 5 V supply
// can deliver (minus ~200 mA for the controller). 60 LEDs at full white draw ~3.6 A.
#define DEFAULT_MAX_MA   2000

#define STATS_EVERY_MS   10000 // timing report on the serial port (115200 baud); `stats off` silences it

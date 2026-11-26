CEILING SNOWFALL / YULE LOG

Just the visuals:  double-click index.html (Chrome or Edge).

Phone remote:
  1. Keep index.html and snowfall_server.py in the same folder.
  2. In a terminal, in that folder:  python3 snowfall_server.py   (on Windows: py snowfall_server.py)
  3. On the laptop, open  http://localhost:8000  (use this address. The mic only works on localhost).
  4. Click 📱 Remote and scan the QR code with your phone (same Wi-Fi).
     If the phone can't connect, allow Python through the laptop's firewall.

System audio (🔊 System audio button):
  With snowfall_server.py running and the page opened from http://localhost:8000, the button listens
  to everything this computer is playing (Spotify, YouTube, any app). The server records the default
  output's monitor with parec (PulseAudio/PipeWire) or pw-record and streams it to the page; nothing
  is played back, so there's no echo. It follows whatever output is set as default.
  Without the server (double-clicked index.html, or no parec/pw-record) it falls back to the browser's
  share dialog: pick a tab and tick "Share tab audio" (whole-system audio there is Windows/ChromeOS only).

Motion (side panel):
  The field no longer rotates. Wind comes in gusts that sweep across the screen in the wind
  direction (Gustiness; the "Wind gusts" route triggers them from the music). Speed, wind,
  turbulence, size and density wander slowly on their own (Base drift, Drift timescale).
  Rain and leaves are sparse most of the time with short denser spells (Sporadic rain & leaves).
  "Density surge" (formerly spawn burst) makes a patch of the field denser instead of firing a burst
  of new particles; size / lifetime / spread are under "Density surges".

Second window on the laptop: 📱 Remote → "Open control window" (works without the server).

Saving setups:
  Presets → Saved → "📁 Save to file…" writes the current settings to a named .json file
  (Chrome/Edge let you pick the folder; other browsers put it in Downloads).
  "📂 Open file…" loads one back and also adds it to the quick list (Shift+1–9).

Seasons tree (🌳):
  A floating, abstract ponderosa pine (on a drifting island of basalt and cinder) in front of the Three
  Sisters, seen through a window, moving from golden autumn sun
  through wind and falling leaves and rain (first third) into ever-heavier snow (last two thirds)
  over a set period ("Sun → winter over"). It starts realistic and turns dreamlike near the end
  (aurora, stars, iridescent frost and snow, stronger music reaction).
  The transition bar scrubs the timeline; the status bar shows time through the period and the
  valley temperature.
  It starts as a golden broadleaf: as it drops its leaves its twigs pull in, and in the autumn rain its
  bare limbs fold up into the trunk while a pine sprouts whorl by whorl, all pine by first snow.
  The pine's shape keeps changing over the period: a young upswept cone grows tall, sheds its lower limbs and
  flattens into an old-growth crown, bows under snow, then breaks into slowly counter-rotating floating
  tiers and trunk drums in the dreamlike end. "Tree shape" picks the seed; "Canopy fullness" thins it. A wandering temperature decides rain vs snow and builds or melts the snow on
  the ground, the branches and the mountains (about 12 °C colder at the summits).

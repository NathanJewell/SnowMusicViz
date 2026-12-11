CEILING SNOWFALL / YULE LOG

Just the visuals:  double-click index.html (Chrome or Edge).

THE NODE (several screens, one music source, a phone remote)
  Keep index.html and snowfall_server.py in the same folder and run, in that folder:
      python3 snowfall_server.py        (on Windows: py snowfall_server.py)
  It prints the addresses to open. Three kinds of page, all from the same index.html:

  🎤 Source   http://localhost:8000/#source      on the computer running the server (the mic only works
              on localhost). Pick Mic / Line-in (or Tab / System audio, a file, or the test beat). This tab
              analyses the music once and streams the result to every display, so every screen reacts to
              the same beats. It is also a full control panel, and runs the seasons-tree clock. It keeps
              working in a background tab while it is capturing audio.
              🔊 System audio records whatever this computer is playing through the server (Linux: needs
              parec or pw-record; the server says at start-up whether it found one). Without the server it
              falls back to sharing a browser tab's audio.
              ⏩ Lookahead (Audio analysis → "Lookahead", System audio only; needs pactl, parec and pacat): the
              server holds this computer's sound back by the window (2–10 s) and the source analyses it right
              away, so it knows what is coming. Every display (and the meters) shows the analysis with the same
              delay, in step with the held-back sound. Options: beat grid fitted to the whole window (beats start
              with the first drum hit and stop with the last), hit pulses that last until the next hit, drops and
              breakdowns on cue, and two new effect sources: "Kick approaching" / "Drop approaching".
              "Sync trim" fine-tunes pictures against sound. While it runs, the computer's output is routed
              through a "Snowfall-lookahead" sink; stopping the audio (or the server) puts it back. Switching it
              on leaves the sound silent for one window while the hold fills; switching it off skips what was held.
  🖥 Display  http://<computer's IP>:8000/        any number of them, on any device on the same Wi-Fi.
              Each one renders one scene. Optional: …/#scene=leds&name=Porch starts it on a scene with a name.
  📱 Control  http://<computer's IP>:8000/#remote   phone / tablet (📱 Remote on a display shows a QR code).

  The control panel (and the source tab) has:
    • Displays: every screen that has connected, online or not. Per display: which scene it shows, rename,
      🔦 flash its name on its screen, ▤ show/hide its panel, ⛶ fullscreen, ⚙ its own projector settings
      (mirroring, edge fade, render scale), ✕ forget an offline one, ✎ edit the scene it shows.
    • Scene tabs: each scene has its OWN settings (look, motion, effect routing, presets…). Pick a tab to
      edit that scene; the green number is how many displays show it. Every display showing that scene
      follows the edits live, while the other scenes keep running with theirs.
    • "Edits also go to": switch on other scenes and whatever you change on this tab is copied to them too.
    • Audio analysis / custom bands are shared settings used by the source.
  Live update: when index.html (or a .js / .css next to it) changes, every open page reloads itself within
  a couple of seconds, keeping its scene and name. A page that is capturing audio (the source tab, a display
  using its own mic) shows a bar instead and reloads when the audio stops. A display that was fullscreen asks
  for a click to go back. After a server restart, pages reload if anything changed while it was down. If
  snowfall_server.py itself changes, the control panel says to restart it. "🔄 Reload pages" on the control
  panel pushes a reload to every other page by hand.
  Everything (scene settings, analysis settings, the display list) is kept by the server in
  snowfall_state.json, so it survives restarts and is the same on every device.
  If other devices can't connect, allow Python through the computer's firewall.
  Without a source tab a display can still use its own mic (it then feeds the others), or auto-pulse.

Second window on the same computer without the server: 📱 Remote → "Open control window".

Motion (side panel):
  The field no longer rotates. Wind comes in gusts that sweep across the screen in the wind
  direction (Gustiness; the "Wind gusts" route triggers them from the music). Speed, wind,
  turbulence, size and density wander slowly on their own (Base drift, Drift timescale).
  Rain and leaves are sparse most of the time with short denser spells (Sporadic rain & leaves).
  "Density surge" (formerly spawn burst) makes a patch of the field denser instead of firing a burst
  of new particles; size / lifetime / spread are under "Density surges".

💡 LED strip scene:
  Renders 1–1024 WS2812B pixels as a strip, a vertical strip, a ring or a serpentine matrix, each LED
  drawn as a 5050 package with a diffuse glow. By default it is PAIRED with the ❄ Snowfall settings: its
  colours, hue shifts, motion mode (fall / ceiling / vortex), speed, wind, twinkle, shockwaves, flashes,
  bursts and audio routing all come from the snow, so a strip next to the snowfall moves with it.
  Patterns: snow drift (flakes travel the strip the way they move in the snow's mode), sparkle (glints on
  the hits), level meter (a spectrum on a matrix), glow (a breathing colour wash).
  Choose "Own settings" under "Pairs with" to give the strip its own colours, motion and routing.

📟 ESP32 controller scene:
  The output of the LED controller firmware in controller/ (for the DOMRAEM ESP32 WLED controller with a mic).
  It is the firmware's own C++: snowfall_server.py compiles it (needs g++ or clang++) and runs it on the source
  tab's audio exactly as the device runs it on its microphone, so what this scene shows is what the strip will
  show. The settings are the device's (LED count, layout, look, brightness, power budget, mic sensitivity), the
  panel lists the matching serial commands, and it shows how long the device's code takes per frame.
  Flashing and setting up the controller: controller/README.md.

Looks (Presets → Looks):
  Every scene has its own looks; keys 1–9 pick them for the scene on show. A look sets the whole picture
  (the scene's controls, motion incl. gustiness and base drift, depth blur, line weight, colour) from a
  clean slate. Snow looks also bring a light routing of their own; the other scenes' looks keep whatever
  effect routing is set (e.g. a "Tuned for music" one). Tree looks leave the season length alone, and LED
  looks never change the strip's LED count or layout.

Saving setups:
  Presets → Saved → "📁 Save to file…" writes the current scene's settings to a named .json file
  (Chrome/Edge let you pick the folder; other browsers put it in Downloads).
  "📂 Open file…" loads one back (onto the scene it was saved from) and adds it to the quick list (Shift+1–9).

Seasons tree (🌳):
  A floating, abstract ponderosa pine (on a drifting island of basalt and cinder) in front of the Three
  Sisters, seen through a window, moving from golden autumn sun
  through wind and falling leaves and rain (first third) into ever-heavier snow (last two thirds)
  over a set period ("Sun → winter over"). It starts realistic and turns dreamlike near the end
  (aurora, stars, iridescent frost and snow, stronger music reaction).
  In the last third it gets weird: brief glitches at first (about one every 25 s), then more and longer ones,
  until in the last quarter they run all the time and it ends as a trip rather than a view: liquid warping,
  chromatic split, kaleidoscope, hue drift and neon colour remaps, ghost trails, neon bark and needles, plasma
  skies, contour lines over the land, the old autumn tree flashing back, and the Snowfall scene's crystal flakes
  (ceiling / vortex, in neon) taking over from the snow. The pine changes shape every few seconds (twisting,
  stretching, writhing, splitting into tiers, pulses running up the crown) and the snow cover, snowline and frost
  come and go in seconds. These are paced in real seconds, not by "Sun → winter over", so a long period still
  gets fast changes at the end, and every display showing the tree glitches together.
  The transition bar scrubs the timeline; the status bar shows time through the period and the
  valley temperature.
  It starts as a golden broadleaf: as it drops its leaves its twigs pull in, and in the autumn rain its
  bare limbs fold up into the trunk while a pine sprouts whorl by whorl, all pine by first snow.
  The pine's shape keeps changing over the period: a young upswept cone grows tall, sheds its lower limbs and
  flattens into an old-growth crown, bows under snow, then breaks into slowly counter-rotating floating
  tiers and trunk drums in the dreamlike end. "Tree shape" picks the seed; "Canopy fullness" thins it. A wandering temperature decides rain vs snow and builds or melts the snow on
  the ground, the branches and the mountains (about 12 °C colder at the summits).
  With a source tab open, every display showing the tree follows the same clock.
  Weather episodes (longer periods): from about 20 min up (full strength from ~45 min) shorter weather plays over
  the season arc, timed in real minutes so a longer period gets more of it, and concentrated in the middle half:
  3–14 min regimes (warm spells / chinook thaws that melt the ridges out, dry high pressure with precipitation
  near zero, valley-fog inversions with sun and melt on the ridges, cold snaps, storm cycles, windstorms that
  strip snow off the summits) and 0.4–2.5 min flickers (sun breaks, squalls, calms, gusts, lulls). The current
  one is named after the season in the status bar. The default 15 min period has none.

Seasons ceiling (🌤):
  A ceiling companion to the Seasons tree, meant for a separate screen or tab (e.g. a projector on the
  ceiling while another display shows the tree). It is always PAIRED with 🌳 Seasons tree: the same moment of
  the same season on the one shared clock (run by the source tab while any display shows the tree or the
  ceiling), and the tree's settings — "Sun → winter over", weather amount, dreaminess, tree shape (seed), motion,
  colour and audio routing — so both screens rain, snow, drop leaves, glitch and go neon together.
  What differs is the view and the engine: you are lying on your back in a clearing looking straight up, and
  the weather is drawn with the Snowfall scene's ceiling mode, so leaves, rain streaks and flakes rush toward
  you out of a sky lit by the season (cloud deck, low autumn sun, stars and aurora in the dreamlike end, plasma
  skies and the crystal-flake vortex in the trippy end). The tree's timeline bar shows on both tabs.
  Its own settings only frame the view: Sky overhead (0 = particles only), Treetops (a ring of pine and
  broadleaf crowns seen from below, golden in autumn, bare and snow-laden later), Particle amount, Particle
  size and Depth blur, plus six looks (keys 1–6). Edge fade and the other projector settings apply as usual.

REAL-TERRAIN THREE SISTERS for the Seasons tree scene

What it is
  The mountains behind the tree are now rendered from real elevation data instead of hand-drawn cones.
  sisters_viewshed.py casts a ray through every pixel of the view from a GPS point (default: the summit
  of Pilot Butte, Bend, 44.0583 N 121.2817 W, looking west at 281°) over AWS Terrain Tiles (~14 m DEM),
  with earth curvature and refraction. It keeps distance, true elevation, surface normal, silhouette
  ink lines, cast shadows (ray-traced toward the key light) and fine/broad curvature per pixel. The shader then cartoonises that live: three flat toon light tones with cool shadows,
  ink lines where nearer ridges overlap farther ones, cast shadows, gully shading and sunlit rock ribs,
  lava-flow strata on the rock; snow that fills gullies, is scoured off crests, shades blue in its gullies,
  gets bright wind-carved crests, an inked snowline and a little sparkle, forest → red cinder → grey andesite by true altitude
  (treeline ≈ 2000 m), snow from the season model at the true elevation, and haze by true distance.
  Peaks land at their real bearings: Broken Top 274.8°, South Sister 277.5°, Middle 284.3°, North 287.3°.
  Heights are exaggerated ×2 vertically (storybook scale; --summit-y sets it).

Install into your live index.html (keeps all your other edits, makes .bak-sisters / .bak-window first)
  cp sisters_viewshed.py install_sisters_dem.py install_window_frame.py sisters_dem.js ../snowfall-music/
  cd ../snowfall-music && python3 install_sisters_dem.py && python3 install_window_frame.py
  (No numpy? It injects the pre-baked Pilot Butte view from sisters_dem.js. Running it again upgrades an
  earlier install in place.)

Window frame (install_window_frame.py)
  Slimmer frame (~40% of the old wood area) in detailed wood: grain along each member, mitred top corners,
  butt joints, warped growth rings, pores and knots, a moulded inner edge (putty bead, ogee, groove),
  a sill with a lit top, nose and shadow, and a varnish sheen. Frost, drops and snow drifts are untouched.

Re-render from another viewpoint (needs: pip install numpy pillow)
  python3 sisters_viewshed.py --lat 44.0582 --lon -121.3153            # e.g. Drake Park
  python3 sisters_viewshed.py --az 279 --deg-per-unit 9 --preview p.png  # framing; preview image
  Tiles are cached in ./dem_cache.

index-preview.html is a full working copy made from an older index.html. Use it to look, not to replace your file.

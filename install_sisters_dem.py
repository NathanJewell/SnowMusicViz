#!/usr/bin/env python3
"""
Install the real-terrain Three Sisters into index.html, then bake the terrain.

Applies only the Sisters changes, by anchoring on stable lines, so it works on an index.html that has
other edits too. Safe to run again: an earlier install is upgraded in place (baked data kept), then it re-bakes.

    python3 install_sisters_dem.py                 # patches ./index.html, then runs sisters_viewshed.py
    python3 install_sisters_dem.py path/to/index.html --no-bake

Without numpy/pillow it injects the pre-baked sisters_dem.js (the view from Pilot Butte) instead of re-rendering.

A copy of the original is saved as index.html.bak-sisters first.
"""
import os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))

UNIFORMS = """// real skyline rendered from a DEM (sisters_viewshed.py): A = log distance, elevation, coverage; B = normal (right, up), ink
uniform sampler2D uDemA, uDemB, uDemC;   // C = cast shadow, fine & broad curvature
uniform vec3 uDemLight;           // key light in view space (the baker traced its shadows with the same one)
uniform float uDemOn;
uniform vec4 uDemMap;             // x range (±), y lo, y hi (screen units from the horizon), log-distance max
"""

DEM_BRANCH = """  if (uDemOn > 0.5) {
    // the real view from Pilot Butte, cartoonised: flat toon light bands, ray-traced cast shadows, ink on ridge
    // silhouettes, forest → volcanic rock at the true treeline, snow by true altitude, haze by true distance
    vec2 tc = vec2((mx + uDemMap.x) / (2.0 * uDemMap.x), 1.0 - (uv.y - hz - uDemMap.y) / (uDemMap.z - uDemMap.y));
    vec4 dA = texture(uDemA, tc), dB = texture(uDemB, tc), dC = texture(uDemC, tc);
    inM = smoothstep(0.3, 0.7, dA.b) * step(0.0, tc.y);
    if (inM > 0.0) {
      float km = 0.3 * exp((dA.r * 255.0 - 1.0) / 254.0 * uDemMap.w);
      float elev = mix(900.0, 3300.0, (dA.g * 255.0 - 1.0) / 254.0);
      float e = (elev - 1100.0) / 2057.0;                                                     // 0 Bend … 1 South Sister summit
      vec2 nn = dB.rg * 2.0 - 1.0; vec3 n = vec3(nn, sqrt(max(0.0, 1.0 - dot(nn, nn))));
      float ws = mix(0.006, 0.07, uDream);                                                 // narrow = crisp cartoon edges
      float sunlit = smoothstep(0.47 - ws, 0.53 + ws, dC.r);                                    // ray-traced cast shadow
      float crest = dC.g * 2.0 - 1.0, bowl = dC.b * 2.0 - 1.0;                                // >0 convex crest, <0 gully / bowl
      float nl = dot(n, uDemLight), lam = mix(min(nl, 0.12), nl, sunlit);
      float b01 = 0.55 * smoothstep(0.24 - ws, 0.24 + ws, lam) + 0.45 * smoothstep(0.58 - ws, 0.58 + ws, lam);   // three flat tones
      vec3 tone = mix(vec3(0.44, 0.46, 0.84), vec3(1.04, 1.0, 0.94), b01) * (0.55 + 0.45 * b01);          // cool, blue-violet shadows
      float ao = clamp(0.88 + 0.3 * bowl + 0.12 * crest, 0.6, 1.12);                          // bowls and gullies hold shade
      float grain = vn(vec2(mx * 160.0, uv.y * 90.0));
      float tl = smoothstep(0.4, 0.44, e + (grain - 0.5) * 0.06);                             // treeline ≈ 2000 m
      vec3 forest = mix(vec3(0.07, 0.20, 0.15), uGround * 0.45, 0.25) * (0.94 + 0.12 * vn(vec2(mx * 300.0, uv.y * 220.0)));
      float strata = vn(vec2(elev * 0.045, mx * 2.5)) * 0.6 + vn(vec2(elev * 0.12, mx * 9.0)) * 0.4;   // lava-flow layering
      vec3 rock = mix(vec3(0.47, 0.32, 0.31), vec3(0.35, 0.33, 0.43), smoothstep(0.75, 0.95, e)) * (0.94 + 0.12 * strata);
      vec3 base = mix(forest, rock, tl) * tone * ao;
      base += rock * 0.18 * smoothstep(0.1, 0.5, crest) * b01 * tl;                           // sunlit rock ribs
      // snow: lies deepest in gullies, is scoured off crests and steep faces, gets patchy through the trees
      float streak = fbm(vec2(mx * 38.0, uv.y * 5.0));
      float depth = bandAt(e) * mix(0.55, 1.0, tl) + (n.y - 0.78) * 0.6 + (streak - 0.5) * 0.25
                  - crest * 0.28 - bowl * 0.12 + (grain - 0.5) * 0.05;
      float snow = smoothstep(0.505 - 0.2 * ws, 0.515 + 0.2 * ws, depth);
      snow *= mix(smoothstep(0.3, 0.6, vn(vec2(mx * 420.0, uv.y * 300.0)) + 0.4 * snow * bandAt(e)), 1.0, tl);
      vec3 snowLit = mix(vec3(1.0, 1.02, 1.08), uSunCol, 0.2 * uSun) * 1.1;
      vec3 snowMid = vec3(0.80, 0.85, 1.0), snowSh = vec3(0.50, 0.58, 0.88) * mix(1.0, 0.85, 1.0 - sunlit);
      vec3 sc = mix(mix(snowSh, snowMid, smoothstep(0.0, 0.55, b01)), snowLit, smoothstep(0.55, 1.0, b01));
      sc *= mix(vec3(0.78, 0.84, 1.0), vec3(1.0), clamp(0.55 + bowl * 0.8 + crest * 0.5, 0.0, 1.0));   // blue gullies
      sc *= 1.0 - 0.03 * vn(vec2(mx * 240.0, uv.y * 16.0)) * (1.0 - b01);                     // wind flutings down the slope
      sc += snowLit * 0.16 * smoothstep(0.12, 0.45, crest) * b01;                             // bright wind-carved crests
      float glint = step(0.996, h21(floor(gl_FragCoord.xy * 0.5))) * (0.5 + 0.5 * sin(uTime * 2.5 + h21(floor(gl_FragCoord.xy * 0.5) + 3.0) * 40.0));
      sc += glint * 0.5 * b01 * uSun;                                                         // sparkle on the sunny snow
      vec3 mcol = mix(base, sc * mix(1.0, ao, 0.5), snow);
      float edge = 1.0 - smoothstep(0.0, 1.5 * fwidth(depth) + 1e-4, abs(depth - 0.51));
      mcol *= 1.0 - 0.38 * edge * tl;                                                         // inked snowline
      float crestInk = 1.0 - smoothstep(0.0, 1.3 * fwidth(crest) + 1e-4, abs(crest - 0.62));
      mcol *= 1.0 - 0.3 * crestInk * tl;                                                    // pen strokes along the sharpest crests
      mcol += uSunCol * 0.15 * uSun * snow * b01 * smoothstep(0.3, 1.0, e);                  // alpenglow on the lit snowfields
      float hz2 = 1.0 - exp(-km / 55.0);                                                      // farther ridges fade into the sky
      mcol = mix(mcol, uSkyHor, clamp(0.04 + 0.26 * hz2 + 0.15 * uFog - 0.06 * snow - 0.1 * snow * uFog, 0.0, 0.85)   /* snowfields cut through storm haze */);
      vec3 inkC = mix(mcol * 0.3, uSkyTop * 0.35, 0.25);
      vec2 tx = 1.0 / vec2(textureSize(uDemB, 0));
      float inkW = max(dB.b, 0.8 * max(max(texture(uDemB, tc + vec2(0.0, tx.y)).b, texture(uDemB, tc - vec2(0.0, tx.y)).b),
                                       max(texture(uDemB, tc + vec2(tx.x, 0.0)).b, texture(uDemB, tc - vec2(tx.x, 0.0)).b)));
      mcol = mix(mcol, inkC, min(1.0, inkW * 1.15) * (1.0 - 0.3 * hz2) * (1.0 - 0.35 * uDream));   // bold storybook outlines
      col = mix(col, mcol, inM);
    }
"""

DEM_JS = """/* ---------- The Three Sisters from real terrain ----------
   Baked by sisters_viewshed.py: rays cast over a real elevation model from Pilot Butte (44.0583 N, 121.2817 W),
   with earth curvature and refraction, plus cast shadows and curvature. The shader turns it into the cartoon range. Re-run that script to
   change the viewpoint; it rewrites the block between the markers. */
// SISTERS_DEM:BEGIN
const SISTERS_DEM = null;
// SISTERS_DEM:END
const DEM = { ready: false, a: null, b: null, c: null };
if (SISTERS_DEM) {
  const load = (src, key) => {
    const img = new Image();
    img.onload = () => {
      const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);          // the channels are data, not colour
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, img);
      gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.BROWSER_DEFAULT_WEBGL);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.bindTexture(gl.TEXTURE_2D, null);
      DEM[key] = t; DEM.ready = !!(DEM.a && DEM.b && DEM.c);
    };
    img.src = src;
  };
  load(SISTERS_DEM.a, "a"); load(SISTERS_DEM.b, "b"); if (SISTERS_DEM.c) load(SISTERS_DEM.c, "c");
}
"""

BIND = """  // samplers always point at units 1–3 (never unit 0, which may hold the frame being drawn into)
  gl.uniform1f(u.uDemOn, DEM.ready ? 1 : 0);
  if (DEM.ready) {
    gl.uniform4f(u.uDemMap, SISTERS_DEM.xRange, SISTERS_DEM.yLo, SISTERS_DEM.yHi, SISTERS_DEM.dLogMax);
    gl.uniform3fv(u.uDemLight, SISTERS_DEM.light || [-0.8, 0.36, 0.48]);
  }
  gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, DEM.a); gl.uniform1i(u.uDemA, 1);
  gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, DEM.b); gl.uniform1i(u.uDemB, 2);
  gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, DEM.c); gl.uniform1i(u.uDemC, 3);
  gl.activeTexture(gl.TEXTURE0);
"""


def upgrade(s):
    """Replace the pieces of an earlier install with the current ones; None if nothing changes."""
    t = s
    t = re.sub(r"// real skyline rendered from a DEM.*?uniform vec4 uDemMap;[^\n]*\n", lambda m: UNIFORMS, t, count=1, flags=re.S)
    t = re.sub(r"  if \(uDemOn > 0\.5\) \{\n.*?(?=  \} else \{\n  float ridge = sisters\(mx\))", lambda m: DEM_BRANCH, t, count=1, flags=re.S)
    js = re.search(r"// SISTERS_DEM:BEGIN[^\n]*\n.*?\n// SISTERS_DEM:END", t, re.S).group(0)     # keep the baked data
    t = re.sub(r"/\* ---------- The Three Sisters from real terrain.*?(?=const TREE = \{ seed: null,)",
               lambda m: re.sub(r"// SISTERS_DEM:BEGIN[^\n]*\n.*?\n// SISTERS_DEM:END", lambda _: js, DEM_JS, flags=re.S), t, count=1, flags=re.S)
    t = re.sub(r"  // samplers always point at units.*?  gl\.activeTexture\(gl\.TEXTURE0\);\n", lambda m: BIND, t, count=1, flags=re.S)
    return None if t == s else t


def write(html, s):
    shutil.copy2(html, html + ".bak-sisters")
    with open(html + ".part", "w", encoding="utf-8") as o:
        o.write(s)
    os.replace(html + ".part", html)


def once(s, old, new, what):
    n = s.count(old)
    if n != 1:
        sys.exit(f"can't place the {what}: expected 1 match, found {n}. index.html changed too much here; "
                 f"apply by hand (see the -dem copy).")
    return s.replace(old, new)


def install(html):
    s = open(html, encoding="utf-8").read()
    if "uDemOn" in s:
        s = upgrade(s)
        if s is None:
            print("shader/JS already up to date")
            return
        write(html, s)
        print(f"upgraded the Sisters shader/JS in {html} (backup: {html}.bak-sisters)")
        return
    # 1. uniforms, right after the snow-band uniform
    line = next(l for l in s.split("\n") if l.startswith("uniform float uBands[6];"))
    s = once(s, line + "\n", line + "\n" + UNIFORMS, "uniforms")
    # 2. the cartoon DEM branch, with the old procedural cones kept as the fallback
    s = once(s, "  float mx = p.x, ridge = sisters(mx), top = hz + ridge;\n  float inM = smoothstep(top + 0.0025, top - 0.0025, uv.y);\n  if (inM > 0.0) {\n",
             "  float mx = p.x, inM;\n" + DEM_BRANCH + "  } else {\n  float ridge = sisters(mx), top = hz + ridge;\n"
             "  inM = smoothstep(top + 0.0025, top - 0.0025, uv.y);\n  if (inM > 0.0) {\n", "mountain branch")
    s = once(s, "    col = mix(col, mcol, inM);\n  }\n  // clouds pass over the sky",
             "    col = mix(col, mcol, inM);\n  }\n  }\n  // clouds pass over the sky", "end of the fallback branch")
    # 3. lower the procedural foothills so the real near ridges show
    s = once(s, "  float h2 = hz + 0.012 + 0.03 * fbm(vec2(p.x * 3.0 + 11.0, 4.0)) + 0.006 * vn(vec2(p.x * 120.0, 1.0));",
             "  float h2 = hz + mix(1.0, 0.5, uDemOn) * (0.012 + 0.03 * fbm(vec2(p.x * 3.0 + 11.0, 4.0))) + 0.006 * vn(vec2(p.x * 120.0, 1.0));   // lower when the real ridges are drawn",
             "foothills line")
    # 4. data block + texture loader before the tree code, and the bindings in the sky draw
    s = once(s, "\nconst TREE = { seed: null,", "\n" + DEM_JS + "const TREE = { seed: null,", "texture loader")
    s = once(s, '  if (u["uBands[0]"]) gl.uniform1fv(u["uBands[0]"], sea.bands);\n',
             '  if (u["uBands[0]"]) gl.uniform1fv(u["uBands[0]"], sea.bands);\n' + BIND, "texture bindings")
    write(html, s)
    print(f"installed into {html} (backup: {html}.bak-sisters)")


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    html = os.path.abspath(a[0] if a else os.path.join(HERE, "index.html"))
    install(html)
    if "--no-bake" in sys.argv:
        sys.exit()
    try:
        import numpy, PIL  # noqa: F401  — needed only to re-render the terrain
        subprocess.run([sys.executable, os.path.join(HERE, "sisters_viewshed.py"), "--html", html], check=True)
    except ImportError:
        # no numpy/pillow: use the pre-baked view from Pilot Butte that ships next to this script
        import re
        js = open(os.path.join(HERE, "sisters_dem.js"), encoding="utf-8").read().strip()
        s = open(html, encoding="utf-8").read()
        s = re.sub(r"(// SISTERS_DEM:BEGIN[^\n]*\n).*?(\n// SISTERS_DEM:END)", lambda m: m.group(1) + js + m.group(2), s, count=1, flags=re.S)
        with open(html + ".part", "w", encoding="utf-8") as o:
            o.write(s)
        os.replace(html + ".part", html)
        print("numpy/pillow not found: used the pre-baked sisters_dem.js (Pilot Butte)")

#!/usr/bin/env python3
"""
Slimmer, detailed wooden window frame for the Seasons tree scene (FS_WINDOW in index.html).

Replaces only the frame proportions and the wood shading; the frost, raindrops, snow drifts and whatever
colour/alpha line your version ends the wood block with are kept. Makes index.html.bak-window first.

    python3 install_window_frame.py [path/to/index.html]
"""
import os, re, shutil, sys

# half-widths in screen-height units (screen height = 2): outer frame, sill, mullions, transom
GEOM = "float A = uAspect, F = 0.055, FB = 0.11, mx = A * 0.40, mw = 0.016, my = 0.42, mh = 0.014;"

WOOD = """  if (wood > 0.0) {
    // which member: the bars run through each other, the sill runs full width, the top corners are mitred
    float eX = A - abs(p.x), eT = 1.0 - p.y, eB = p.y + 1.0;
    bool bar = dOut > 0.0, sill = !bar && eB < FB;
    bool vert = bar ? abs(abs(p.x) - mx) < mw : (!sill && eX < eT);
    float mid = bar ? (vert ? 1.0 + sign(p.x) : 4.0) : sill ? 5.0 : vert ? 7.0 + sign(p.x) : 9.0;
    vec2 g = (vert ? p.yx : p) + mid * vec2(3.7, 1.37);                    // g.x along the grain, g.y across it
    // flat-sawn grain: growth rings warped into long flames, fine pores, the odd knot
    float warp = vn(vec2(g.x * 1.4, g.y * 7.0)) * 1.3 + vn(vec2(g.x * 4.5, g.y * 22.0)) * 0.3;
    float kcell = floor(g.x * 1.1); vec2 kc = vec2((kcell + 0.5 + (h21(vec2(kcell, mid)) - 0.5) * 0.5) / 1.1, g.y);
    float kr = length((g - vec2(kc.x, g.y + (h21(vec2(mid, kcell)) - 0.5) * 0.02)) * vec2(0.45, 1.0));
    float knot = step(0.62, h21(vec2(kcell, mid + 9.0))) * smoothstep(0.012, 0.004, kr);
    warp += step(0.62, h21(vec2(kcell, mid + 9.0))) * 0.9 * exp(-kr * kr * 9000.0);   // rings bend around the knot
    float rings = fract(g.y * 48.0 + warp * 2.6);
    float late = smoothstep(0.5, 0.92, rings) * (0.7 + 0.3 * vn(vec2(g.x * 9.0, g.y * 40.0)));
    float pores = vn(vec2(g.x * 30.0, g.y * 420.0));
    vec3 w = mix(vec3(0.50, 0.29, 0.13), vec3(0.24, 0.12, 0.05), clamp(late * 0.8 + (pores - 0.5) * 0.35, 0.0, 1.0));
    w = mix(w, vec3(0.13, 0.06, 0.025), knot * (0.6 + 0.4 * sin(kr * 900.0)));
    // moulding, measured from the glass: putty bead, rounded ogee that catches the light, a cut groove, flat face
    float t = -d, ogee = sin(clamp((t - 0.004) / 0.011, 0.0, 1.0) * 3.1416);
    float shade = 0.82 + 0.4 * ogee * (vert ? 0.85 : 1.0) - 0.35 * smoothstep(0.003, 0.0, abs(t - 0.019));
    w = mix(w, vec3(0.16, 0.14, 0.12), smoothstep(0.0045, 0.003, t));         // glazing putty
    w += uOut * 0.22 * exp(-t * 70.0);                                      // daylight spilling round the edge
    if (sill) {                                                             // sill: lit top, rounded nose, shadow, apron
      float s = (-1.0 + FB) - p.y;
      shade += 0.28 * smoothstep(0.035, 0.03, s) * step(0.0045, t) - 0.4 * smoothstep(0.03, 0.04, s) * smoothstep(0.06, 0.04, s);
      shade += 0.3 * smoothstep(0.004, 0.0, abs(s - 0.033));
    }
    // joints: mitres at the top corners, sill/stile and bar/frame butt joints, transom against the mullions
    float seam = !bar && !sill ? smoothstep(aa * 1.5, 0.0, abs(eX - eT) * 0.7071) : 0.0;
    seam = max(seam, !bar && eX < F ? smoothstep(aa * 1.5, 0.0, abs(eB - FB)) : 0.0);
    seam = max(seam, bar ? smoothstep(aa * 1.5, 0.0, abs(dOut)) : 0.0);
    seam = max(seam, bar && !vert ? smoothstep(aa * 1.5, 0.0, abs(abs(abs(p.x) - mx) - mw)) : 0.0);
    shade *= 1.0 - 0.6 * seam;
    float sheen = smoothstep(0.55, 1.0, vn(vec2(g.x * 0.6, mid))) * (0.08 + 0.1 * ogee);   // varnish
    w = w * shade * mix(vec3(1.0), uRoom, 0.25) + uRoom * sheen;
    w *= 0.55 + 0.45 * smoothstep(-1.0, 0.2, -p.y);                        // the lamp is low in the room
"""

html = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"))
s = open(html, encoding="utf-8").read()
i = s.find("const FS_WINDOW = `"); j = s.find("`;", i)
if i < 0:
    sys.exit("no FS_WINDOW shader in " + html)
w = s[i:j]
w, n1 = re.subn(r"float A = uAspect, F = [\d.]+, FB = [\d.]+, mx = A \* [\d.]+, mw = [\d.]+, my = [\d.]+, mh = [\d.]+;", GEOM, w)
# the wood block: from its opening line up to (not including) the line that writes col/a
w, n2 = re.subn(r"  if \(wood > 0\.0\) \{\n.*?(?=\n    col = [^\n]*a = wood;)", lambda m: WOOD.rstrip("\n"), w, count=1, flags=re.S)
if n1 != 1 or n2 != 1:
    sys.exit(f"FS_WINDOW has changed too much to patch safely (geometry {n1}, wood block {n2}); nothing written")
shutil.copy2(html, html + ".bak-window")
with open(html + ".part", "w", encoding="utf-8") as o:
    o.write(s[:i] + w + s[j:])
os.replace(html + ".part", html)
print(f"new window frame installed in {html} (backup: {html}.bak-window)")

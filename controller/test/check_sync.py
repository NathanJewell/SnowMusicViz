#!/usr/bin/env python3
"""index.html lists the firmware's looks for the 📟 scene's menu; check it matches LOOKS in effects.cpp."""
import os, re, sys
root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
cpp = open(os.path.join(root, "lib", "SnowCore", "src", "effects.cpp")).read()
fw = re.findall(r'^\s*\{ "([^"]+)",\s+PAT_', cpp, re.M)
html = open(os.path.join(root, "..", "index.html")).read()
m = re.search(r"const CTL_LOOKS = \[([^\]]*)\]", html)
page = re.findall(r'"([^"]+)"', m.group(1)) if m else []
print("firmware looks:", fw)
print("index.html    :", page)
sys.exit(0 if fw and fw == page else 1)

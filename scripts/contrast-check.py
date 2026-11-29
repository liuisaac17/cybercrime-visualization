"""Audit every token pair in the stylesheet against WCAG 2.2 AA (one theme: light).

  python scripts/contrast-check.py frontend/app.css
"""
import re
import sys
from pathlib import Path

css = Path(sys.argv[1]).read_text(encoding="utf-8")


def lum(hexv):
    h = hexv.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    rgb = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def ratio(a, b):
    x, y = lum(a), lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def tokens(block):
    return dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})", block))


root = css[css.index(":root {"):]
light = tokens(root[:root.index("}")])

TEXT = ["ink", "ink-2", "muted", "link", "up", "down", "select-ink"]
UI = ["edge", "axis", "focus",
      "k-actor", "k-victim", "k-indicator", "k-wallet", "k-cve", "k-tool", "k-report", "k-place", "k-official",
      "seq-4", "seq-5", "seq-6",
      "s-news", "s-research", "s-social", "s-linkedin", "s-digest"]
# seq-1..3 (the pale end of the ramp) and rule/grid (hairlines) are exempt by design; see docs/accessibility.md
BACKS = ["page", "surface", "well"]

fails = []
for name, t in (("LIGHT", light),):
    print(f"===== {name}")
    for group, need in ((TEXT, 4.5), (UI, 3.0)):
        for tok in group:
            if tok not in t:
                print(f"  {tok:<12} MISSING")
                continue
            worst, wb = 99, None
            for b in BACKS:
                if b not in t:
                    continue
                r = ratio(t[tok], t[b])
                if r < worst:
                    worst, wb = r, b
            ok = worst >= need
            if not ok:
                fails.append((name, tok, t[tok], wb, round(worst, 2), need))
            print(f"  {tok:<12} {t[tok]}  worst {worst:5.2f}:1 on --{wb:<8} need {need}  {'ok' if ok else 'FAIL'}")
    print()

print("=" * 60)
if fails:
    print(f"{len(fails)} FAILURES:")
    for f in fails:
        print(f"  {f[0]:<6} --{f[1]:<12} {f[2]}  {f[4]}:1 on --{f[3]} (need {f[5]})")
else:
    print("all token pairs pass")

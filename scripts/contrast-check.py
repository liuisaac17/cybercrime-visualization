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
BACKS = ["page", "surface", "well"]   # v14: well is #FBEFEF (table headers, hovers), page #FFF5F5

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

# explicit pairs (fg, bg, need): the v12 dark rail, the orange call-to-action, the focus ring
print("===== PAIRS")
PAIRS = [
    ("side-ink", "side-bg", 4.5), ("side-muted", "side-bg", 4.5),
    ("cta-ink", "cta", 4.5), ("cta-ink", "cta-hover", 4.5),                          # v14 crimson buttons: white on #DC2626 and on #7F1D1D
    ("tint-ink", "tint", 4.5), ("rose-900", "rose-100", 4.5), ("rose-900", "surface", 4.5),   # secondary buttons, the promo banner, the sidebar's current item
    ("tint-ink", "well", 4.5), ("tint-ink", "rose-300", 4.5),                       # link-like buttons on hover; secondary buttons on hover
    ("ink", "seg-track", 4.5), ("seg-on-ink", "seg-on", 4.5), ("ink", "rose-100", 4.5),   # segmented control: idle and pressed
    ("seg-on", "seg-track", 3.0), ("seg-on", "surface", 3.0),                       # the pressed segment against its track and against white
    ("sw-off-edge", "surface", 3.0), ("sw-off-edge", "page", 3.0),   # switch, off: the track's border against what it sits on (not against its own fill)
    ("rose-600", "surface", 3.0), ("rose-600", "page", 3.0),                       # switch, on: the track
    ("#5b5050", "#ffffff", 4.5), ("rose-600", "#ffffff", 4.5),                     # the x (off) and the tick (on) on the white knob
    ("#ffffff", "rose-600", 3.0),                                                  # the white knob against the on track
    ("input-edge", "surface", 3.0), ("input-edge", "page", 3.0),                   # input boundaries
    ("ink", "select-wash", 4.5), ("link", "select-wash", 4.5),                     # callouts and notices (wash block)
    ("#C3C8CE", "#111418", 4.5), ("#C3C8CE", "#262B31", 4.5), ("#ffffff", "#262B31", 4.5),   # v14 rail: labels, hover, white on hover
    ("rose-900", "rose-100", 4.5), ("#ffffff", "rose-600", 4.5), ("#ffffff", "#111418", 4.5),  # current item, red count, white on the rail
    ("muted", "#ffffff", 4.5), ("ink", "#F6EDED", 4.5),                                       # notifications text; the search field
    ("cta", "side-bg", 3.0), ("focus", "page", 3.0), ("#ffffff", "side-bg", 3.0),
    ("side-ink", "side-hover", 4.5),                       # rail link on hover
    ("#ffffff", "ink", 4.5), ("ink", "surface", 4.5),     # pressed tabs and presets; body text on panels
    ("focus", "surface", 3.0), ("focus", "well", 3.0),
    ("select", "side-bg", 3.0), ("edge", "side-bg", 3.0),
    ("ink", "select-wash", 4.5), ("select-ink", "select-wash", 4.5), ("muted", "select-wash", 4.5),   # v13 notes: wash block with a bold lead
    ("axis", "surface", 3.0),                                                                          # chart marks on the white graph canvas
]


def val(x):
    return x if x.startswith("#") else light.get(x)


for fg, bg, need in PAIRS:
    a, b = val(fg), val(bg)
    if a is None or b is None:
        fails.append(("PAIR", fg, str(a), bg, 0, need))
        print(f"  {fg:<10} on {bg:<10} MISSING")
        continue
    r = ratio(a, b)
    ok = r >= need
    if not ok:
        fails.append(("PAIR", fg, a, bg, round(r, 2), need))
    print(f"  {fg:<10} {a} on {bg:<10} {b}  {r:5.2f}:1 need {need}  {'ok' if ok else 'FAIL'}")
print()

# v14 Liquid Glass: text on glass, worst case = the glass composited over the darkest thing that can sit behind it
print("===== GLASS (fill composited over the worst backdrop; the sheen only adds white, so it is left out)")


def over(fg, a, bg):
    f = [int(fg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    g = [int(bg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(x * a + y * (1 - a)):02x}" for x, y in zip(f, g))


GLASS = []
for back in ("#0b0d10", "#5E1515", "#000000"):
    solid = over("#ffffff", .80, back)        # --lg-fill-solid: popovers, search results, tooltips, dialogs, the context bar
    for fgname in ("ink", "ink-2", "muted", "link"):
        GLASS.append((f"{fgname} on solid glass over {back}", val(fgname), solid, 4.5))
dock = over("#FFF5F5", .12, "#9B2626")        # the hero dock: --lg-rose-fill over the lightest corner of the crimson gradient
GLASS.append(("#FFF5F5 on rose glass over #9B2626", "#FFF5F5", dock, 4.5))
GLASS.append(("#FFF5F5 on rose glass over #5E1515", "#FFF5F5", over("#FFF5F5", .12, "#5E1515"), 4.5))
GLASS.append(("#7F1D1D on pressed dock #FFF5F5", "#7F1D1D", "#FFF5F5", 4.5))
for name, a, b2, need in GLASS:
    r = ratio(a, b2)
    ok = r >= need
    if not ok:
        fails.append(("GLASS", name, a, b2, round(r, 2), need))
    print(f"  {name:<44} {a} on {b2}  {r:5.2f}:1 need {need}  {'ok' if ok else 'FAIL'}")
print()

# v15: a switch that is off dims its label and the sentence it governs (opacity .66); composite over the real backgrounds
print("===== DIMMED SWITCH TEXT (opacity .66 over the background it sits on)")
DIM = []
for fgname in ("ink",):      # every dimmed label and sentence is ink (.switch-line > .muted and .bulk-note are --ink / --ink-2 = ink)
    for back in ("select-wash", "#ffffff", "page"):
        bgv = val(back)
        DIM.append((f"{fgname} at .66 on {back}", over(val(fgname), .66, bgv), bgv, 4.5))
for name, a, b2, need in DIM:
    r = ratio(a, b2)
    ok = r >= need
    if not ok:
        fails.append(("DIM", name, a, b2, round(r, 2), need))
    print(f"  {name:<44} {a} on {b2}  {r:5.2f}:1 need {need}  {'ok' if ok else 'FAIL'}")
print()

print("=" * 60)
if fails:
    print(f"{len(fails)} FAILURES:")
    for f in fails:
        print(f"  {f[0]:<6} --{f[1]:<12} {f[2]}  {f[4]}:1 on --{f[3]} (need {f[5]})")
else:
    print("all token pairs pass")
sys.exit(1 if fails else 0)

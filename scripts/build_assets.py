#!/usr/bin/env python3
"""Generate the SVG artwork that README.md embeds, into assets/.

    pip install fonttools brotli
    python3 scripts/build_assets.py

GitHub strips CSS from READMEs, so the page's look (sky, hills, serif
headlines, pills, cards) lives in these images. Each SVG embeds only the
glyphs it uses from Instrument Serif and Inter (both SIL OFL 1.1), because an
SVG shown through <img> cannot load external fonts. The fonts are downloaded
once into a cache directory outside the repo.

Edit the content tables near the bottom (STATS, COVERS, ...) and re-run.
"""
from __future__ import annotations

import base64
import io
import math
import os
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"
CACHE = Path(os.environ.get("README_FONT_CACHE", Path.home() / ".cache" / "readme-assets" / "fonts"))

GF = "https://github.com/google/fonts/raw/main/ofl"
FONT_SOURCES = {
    "InstrumentSerif-Regular.ttf": f"{GF}/instrumentserif/InstrumentSerif-Regular.ttf",
    "Inter-VF.ttf": f"{GF}/inter/Inter%5Bopsz%2Cwght%5D.ttf",
}

# ---------------------------------------------------------------- palette
INK = "#0b1220"
BLUE_DEEP = "#0d2bb0"
BLUE = "#1a44e8"
BLUE_SOFT = "#cfdcff"
WHITE = "#ffffff"
LIME = "#c8f08a"

# ---------------------------------------------------------------- fonts


def _fetch(name: str) -> Path:
    path = CACHE / name
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"downloading {name}")
        with urllib.request.urlopen(FONT_SOURCES[name]) as r:
            path.write_bytes(r.read())
    return path


def _inter(weight: int) -> Path:
    path = CACHE / f"Inter-{weight}.ttf"
    if not path.exists():
        vf = TTFont(_fetch("Inter-VF.ttf"))
        instancer.instantiateVariableFont(vf, {"wght": weight, "opsz": 14}, inplace=True)
        vf.save(path)
    return path


class Face:
    def __init__(self, path: Path, family: str, weight: int, fallback: str):
        self.path, self.family, self.weight, self.fallback = path, family, weight, fallback
        font = TTFont(path)
        self.upm = font["head"].unitsPerEm
        self.cmap = font.getBestCmap()
        self.hmtx = font["hmtx"]

    def width(self, text: str, size: float, tracking: float = 0.0) -> float:
        adv = 0
        for ch in text:
            glyph = self.cmap.get(ord(ch))
            if glyph is None:
                raise ValueError(f"{self.path.name} has no glyph for {ch!r}")
            adv += self.hmtx[glyph][0]
        return adv * size / self.upm + tracking * len(text)

    def woff2(self, chars: set[str]) -> str:
        font = TTFont(self.path)
        opts = subset.Options()
        opts.flavor = "woff2"
        opts.layout_features = ["kern", "liga"]
        opts.hinting = False
        opts.desubroutinize = True
        opts.name_IDs = []
        opts.notdef_outline = True
        sub = subset.Subsetter(opts)
        sub.populate(text="".join(sorted(chars)))
        sub.subset(font)
        buf = io.BytesIO()
        font.flavor = "woff2"
        font.save(buf)
        return base64.b64encode(buf.getvalue()).decode()


FACES: dict[str, Face] = {}


def faces() -> dict[str, Face]:
    if not FACES:
        serif_fb = "Georgia,'Times New Roman',serif"
        sans_fb = "-apple-system,'Segoe UI',Helvetica,Arial,sans-serif"
        FACES["serif"] = Face(_fetch("InstrumentSerif-Regular.ttf"), "YkSerif", 400, serif_fb)
        FACES["sans"] = Face(_inter(400), "YkSans", 400, sans_fb)
        FACES["bold"] = Face(_inter(600), "YkSans", 600, sans_fb)
    return FACES


def wrap(font: str, text: str, size: float, max_w: float) -> list[str]:
    face = faces()[font]
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and face.width(trial, size) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- svg doc


def n(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


class Svg:
    def __init__(self, w: int, h: int, label: str):
        self.w, self.h, self.label = w, h, label
        self.defs: list[str] = []
        self.body: list[str] = []
        self.css: list[str] = []
        self.used: dict[str, set[str]] = {}

    def add(self, markup: str) -> None:
        self.body.append(markup)

    def text(self, x, y, s, font="sans", size=14.0, fill=WHITE, anchor="start",
             tracking=0.0, opacity=1.0) -> float:
        face = faces()[font]
        self.used.setdefault(font, set()).update(s)
        attrs = [f'x="{n(x)}"', f'y="{n(y)}"', f'class="{font}"', f'font-size="{n(size)}"', f'fill="{fill}"']
        if anchor != "start":
            attrs.append(f'text-anchor="{anchor}"')
        if tracking:
            attrs.append(f'letter-spacing="{n(tracking)}"')
        if opacity != 1:
            attrs.append(f'opacity="{opacity}"')
        self.add(f"<text {' '.join(attrs)}>{escape(s)}</text>")
        return face.width(s, size, tracking)

    def pill(self, x, y, label, *, h=26.0, size=10.5, fill, color, stroke=None, dot=None,
             anchor="start", tracking=0.9, font="bold") -> float:
        """Rounded label. x is the left edge, or the centre when anchor='middle'."""
        tw = faces()[font].width(label, size, tracking) - tracking
        pad = h * 0.48
        lead = (h - 8) if dot else 0
        w = tw + pad * 2 + lead
        left = x - w / 2 if anchor == "middle" else x
        border = f' stroke="{stroke}"' if stroke else ""
        self.add(f'<rect x="{n(left)}" y="{n(y)}" width="{n(w)}" height="{n(h)}" rx="{n(h / 2)}" fill="{fill}"{border}/>')
        tx = left + pad
        if dot:
            r = (h - 10) / 2
            cx = left + 5 + r
            self.add(f'<circle cx="{n(cx)}" cy="{n(y + h / 2)}" r="{n(r)}" fill="{dot[0]}"/>')
            self.add(f'<circle cx="{n(cx)}" cy="{n(y + h / 2)}" r="{n(r * 0.36)}" fill="{dot[1]}"/>')
            tx = cx + r + 7
            w = (tx - left) + tw + pad
            # redraw with the corrected width
            self.body[-3] = (f'<rect x="{n(left)}" y="{n(y)}" width="{n(w)}" height="{n(h)}" '
                             f'rx="{n(h / 2)}" fill="{fill}"{border}/>')
        self.text(tx, y + h / 2 + size * 0.36, label, font=font, size=size, fill=color, tracking=tracking)
        return w

    def render(self) -> str:
        font_css = []
        for key, chars in sorted(self.used.items()):
            face = faces()[key]
            data = face.woff2(chars)
            font_css.append(
                f"@font-face{{font-family:{face.family};font-weight:{face.weight};"
                f"src:url(data:font/woff2;base64,{data}) format('woff2')}}"
                f".{key}{{font-family:{face.family},{face.fallback};font-weight:{face.weight}}}"
            )
        style = "".join(font_css + self.css)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
            f'width="{self.w}" height="{self.h}" role="img" aria-label="{escape(self.label)}">'
            f"<title>{escape(self.label)}</title><style>{style}</style>"
            f"<defs>{''.join(self.defs)}</defs>{''.join(self.body)}</svg>\n"
        )

    def save(self, name: str) -> None:
        OUT.mkdir(exist_ok=True)
        (OUT / name).write_text(self.render(), encoding="utf-8")
        print(f"  assets/{name}")


# ---------------------------------------------------------------- scenery


def smooth(points: list[tuple[float, float]]) -> str:
    """Catmull-Rom spline through the points, as cubic Bezier segments."""
    d = f"M{n(points[0][0])} {n(points[0][1])}"
    for i in range(len(points) - 1):
        p0 = points[max(i - 1, 0)]
        p1, p2 = points[i], points[i + 1]
        p3 = points[min(i + 2, len(points) - 1)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f"C{n(c1[0])} {n(c1[1])} {n(c2[0])} {n(c2[1])} {n(p2[0])} {n(p2[1])}"
    return d


def ridge(w: float, y: float, amp: float, seed: float, step: float = 60) -> list[tuple[float, float]]:
    pts = []
    x = -60.0
    while x <= w + 60:
        t = x / w * math.tau
        dy = math.sin(t * 0.9 + seed) + 0.55 * math.sin(t * 1.9 + seed * 2.3) + 0.3 * math.sin(t * 3.3 + seed * 0.7)
        pts.append((x, y - amp * dy / 1.85))
        x += step
    return pts


GREENS = [  # far -> near: (top, bottom, highlight)
    ("#86c94a", "#2f7d22", "#eefab8"),
    ("#6fba3a", "#216d1c", "#e2f6a2"),
    ("#4f9f2b", "#0f4713", "#d6f090"),
]


def grass_filter(svg: Svg, fid: str, scale: float = 14, seed: int = 7) -> None:
    """Turns smooth hill shapes into furry, speckled grass."""
    svg.defs.append(
        f'<filter id="{fid}" x="-5%" y="-40%" width="110%" height="180%" color-interpolation-filters="sRGB">'
        f'<feTurbulence type="fractalNoise" baseFrequency="0.62 0.11" numOctaves="3" seed="{seed}" result="n"/>'
        f'<feDisplacementMap in="SourceGraphic" in2="n" scale="{n(scale)}" xChannelSelector="B" yChannelSelector="R" result="s"/>'
        '<feColorMatrix in="n" type="matrix" values="0 0 0 0 0.02  0 0 0 0 0.2  0 0 0 0 0.03  1.7 0 0 0 -0.78" result="shade"/>'
        '<feColorMatrix in="n" type="matrix" values="0 0 0 0 0.86  0 0 0 0 0.98  0 0 0 0 0.52  0 1.9 0 0 -1.02" result="light"/>'
        '<feComposite in="shade" in2="s" operator="in" result="a"/>'
        '<feComposite in="light" in2="s" operator="in" result="b"/>'
        '<feMerge><feMergeNode in="s"/><feMergeNode in="a"/><feMergeNode in="b"/></feMerge>'
        "</filter>"
    )


def hills(svg: Svg, layers: list[list[tuple[float, float]]], fid: str, tones=None, glow: float = 11,
          depth: float = 78) -> None:
    """Draw ridge lines (far to near) as grassy hills that fill down to the bottom edge."""
    tones = tones or GREENS[-len(layers):]
    for i, (pts, (top, bottom, hi)) in enumerate(zip(layers, tones)):
        gid = f"{fid}g{i}"
        ys = [p[1] for p in pts]
        svg.defs.append(
            f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="0" y1="{n(min(ys))}" x2="0" y2="{n(min(ys) + depth)}">'
            f'<stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient>'
        )
        line = smooth(pts)
        fill = f"{line}L{n(pts[-1][0])} {svg.h + 60}L{n(pts[0][0])} {svg.h + 60}Z"
        svg.add(
            f'<g filter="url(#{fid})"><path d="{fill}" fill="url(#{gid})"/>'
            f'<path d="{line}" fill="none" stroke="{hi}" stroke-width="{n(glow)}" stroke-opacity="0.55" '
            f'transform="translate(0 {n(glow * 0.55)})"/></g>'
        )


def frame(svg: Svg, cid: str, radius: float) -> tuple[str, str]:
    svg.defs.append(f'<clipPath id="{cid}"><rect width="{svg.w}" height="{svg.h}" rx="{n(radius)}"/></clipPath>')
    return f'<g clip-path="url(#{cid})">', "</g>"


def sky(svg: Svg, gid: str, stops: list[tuple[float, str]]) -> None:
    svg.defs.append(
        f'<linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">'
        + "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
        + "</linearGradient>"
    )
    svg.add(f'<rect width="{svg.w}" height="{svg.h}" fill="url(#{gid})"/>')


def arrow(x: float, y: float, size: float, color: str, width: float = 1.6) -> str:
    """Right arrow centred on (x, y)."""
    h = size / 2
    return (f'<path d="M{n(x - h)} {n(y)}H{n(x + h)}M{n(x + h - size * 0.38)} {n(y - size * 0.38)}'
            f'L{n(x + h)} {n(y)}L{n(x + h - size * 0.38)} {n(y + size * 0.38)}" fill="none" stroke="{color}" '
            f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>')


# ---------------------------------------------------------------- pieces

LANGS = ["Go", "Rust", "TypeScript", "Python", "Svelte", "Elixir"]


def hero() -> None:
    w, h = 880, 640
    s = Svg(w, h, "Yethikrishna R — systems that shouldn't be possible for one person, made real. "
                  "204+ repositories across 12+ languages.")
    opener, closer = frame(s, "clip", 22)
    s.add(opener)
    sky(s, "sky", [(0, "#1034dc"), (0.5, "#2152f0"), (0.82, "#4b7dfb"), (1, "#8fb4ff")])

    # soft drifting clouds (plain gradients, so the animation stays cheap)
    s.defs.append('<radialGradient id="puff"><stop offset="0" stop-color="#fff" stop-opacity="0.55"/>'
                  '<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>')
    s.css.append("@keyframes drift{from{transform:translateX(-28px)}to{transform:translateX(34px)}}"
                 ".c1{animation:drift 46s ease-in-out infinite alternate}"
                 ".c2{animation:drift 64s ease-in-out infinite alternate-reverse}"
                 "@media (prefers-reduced-motion:reduce){.c1,.c2{animation:none}}")
    s.add('<g class="c1" opacity="0.5"><ellipse cx="120" cy="330" rx="200" ry="46" fill="url(#puff)"/>'
          '<ellipse cx="60" cy="150" rx="150" ry="34" fill="url(#puff)"/></g>')
    s.add('<g class="c2" opacity="0.45"><ellipse cx="770" cy="300" rx="210" ry="50" fill="url(#puff)"/>'
          '<ellipse cx="830" cy="120" rx="140" ry="30" fill="url(#puff)"/></g>')

    # top bar
    s.add('<circle cx="46" cy="42" r="13" fill="#fff"/>'
          '<path d="M39.5 36.5 46 44 52.5 36.5M46 44v6" fill="none" stroke="#1a44e8" stroke-width="2.4" '
          'stroke-linecap="round" stroke-linejoin="round"/>')
    s.text(68, 47.5, "Yethikrishna R", font="bold", size=16, tracking=-0.2)
    s.text(w - 34, 47, "FOUNDER, MYND LABS  ·  KERALA, INDIA", font="bold", size=10.5, anchor="end",
           tracking=0.9, opacity=0.92)

    # headline block
    s.pill(w / 2, 96, "204+ REPOSITORIES  ·  12+ LANGUAGES", h=28, fill="#ffffff22", stroke="#ffffff66",
           color=WHITE, dot=(WHITE, BLUE), anchor="middle")
    s.text(w / 2, 190, "Systems that shouldn’t be", font="serif", size=66, anchor="middle", tracking=-1.6)
    s.text(w / 2, 254, "possible for one person", font="serif", size=66, anchor="middle", tracking=-1.6)
    s.text(w / 2, 292, "I build them anyway — then make them real, for real users.", size=15.5,
           anchor="middle", fill="#e3ebff")

    # call to action (the whole banner links to the portfolio)
    label = "Visit the portfolio"
    bw = faces()["bold"].width(label, 13.5) + 62
    bx = w / 2 - bw / 2
    s.add(f'<rect x="{n(bx)}" y="316" width="{n(bw)}" height="42" rx="4" fill="{INK}"/>')
    s.text(bx + 22, 342, label, font="bold", size=13.5)
    s.add(arrow(bx + bw - 26, 337, 12, WHITE))

    # app window peeking over the hills
    s.defs.append('<filter id="shadow" x="-10%" y="-10%" width="120%" height="130%">'
                  '<feDropShadow dx="0" dy="14" stdDeviation="18" flood-color="#06103f" flood-opacity="0.35"/></filter>')
    wx, wy, ww = 126, 392, 628
    s.add(f'<g filter="url(#shadow)"><rect x="{wx}" y="{wy}" width="{ww}" height="260" rx="10" fill="#fff"/></g>')
    s.add(f'<path d="M{wx + 10} {wy}h140v260h-150v-250a10 10 0 0 1 10-10z" fill="#f6f7f9"/>')
    s.add(f'<path d="M{wx + 150} {wy}v260M{wx + 150} {wy + 42}h{ww - 150}" stroke="#e7e9ee" fill="none"/>')
    s.text(wx + 16, wy + 27, "Yethikrishna", font="bold", size=13, fill=INK, tracking=-0.2)
    s.add(f'<rect x="{wx + 14}" y="{wy + 40}" width="122" height="22" rx="11" fill="#fff" stroke="#e1e4ea"/>'
          f'<circle cx="{wx + 27}" cy="{wy + 51}" r="3.6" fill="none" stroke="#9aa3af" stroke-width="1.2"/>')
    s.text(wx + 37, wy + 54.5, "Search", size=9.5, fill="#9aa3af")
    s.text(wx + 16, wy + 82, "OVERVIEW", font="bold", size=7.5, fill="#9aa3af", tracking=0.9)
    for i, item in enumerate(["Infrastructure", "MYND Ecosystem", "Deep Tech"]):
        yy = wy + 101 + i * 19
        s.add(f'<rect x="{wx + 16}" y="{yy - 8}" width="9" height="9" rx="2.5" fill="none" stroke="#6b7280" stroke-width="1.2"/>')
        s.text(wx + 33, yy, item, size=10, fill="#374151")
    mx = wx + 168
    x = mx
    x += s.text(x, wy + 27, "Projects  /  Infrastructure  /  ", size=10.5, fill="#9aa3af")
    s.text(x, wy + 27, "The Forge", font="bold", size=10.5, fill=INK)
    s.pill(wx + ww - 150, wy + 13, "AI AGENT ORCHESTRATION", h=18, size=7.5, fill="#eef2ff", color=BLUE, tracking=0.6)
    s.add(f'<rect x="{mx}" y="{wy + 54}" width="{ww - 186}" height="34" rx="8" fill="#fff" stroke="#e7e9ee"/>')
    s.text(mx + 14, wy + 75.5, "the-forge", font="bold", size=11.5, fill=INK)
    s.pill(mx + 78, wy + 62, "182K+ LINES OF GO", h=18, size=7.5, fill="#f1f3f5", color="#4b5563", tracking=0.6)
    s.pill(wx + ww - 122, wy + 61, "Built from scratch", h=20, size=8.5, fill=INK, color=WHITE, tracking=0)
    for i, (num, cap) in enumerate([("232", "packages"), ("164", "commands"), ("24/7", "agents")]):
        tx = mx + i * 150
        s.add(f'<rect x="{tx}" y="{wy + 98}" width="140" height="70" rx="8" fill="#fafbfc" stroke="#e7e9ee"/>')
        s.text(tx + 14, wy + 130, num, font="serif", size=26, fill=INK)
        s.text(tx + 14 + faces()["serif"].width(num, 26) + 7, wy + 130, cap, size=10, fill="#6b7280")

    # hills
    grass_filter(s, "grass", scale=16)
    hills(s, [
        [(-60, 520), (90, 492), (250, 516), (420, 534), (590, 500), (740, 474), (880, 490), (940, 484)],
        [(-60, 530), (120, 552), (300, 572), (470, 548), (640, 534), (800, 560), (940, 548)],
        [(-60, 606), (140, 584), (330, 600), (520, 618), (700, 598), (940, 574)],
    ], "grass")

    # language strip
    gap = (w - 150) / (len(LANGS) - 1)
    for i, lang in enumerate(LANGS):
        s.text(75 + i * gap, 617, lang, font="bold", size=16, anchor="middle", tracking=-0.2, fill="#0c3a10", opacity=0.55)
        s.text(75 + i * gap, 616, lang, font="bold", size=16, anchor="middle", tracking=-0.2)
    s.add(closer)
    s.save("hero.svg")


def header(slug: str, label: str, headline: str, side: str | None = None) -> None:
    for theme in ("light", "dark"):
        dark = theme == "dark"
        fg = "#f0f6fc" if dark else INK
        muted = "#9aa7b4" if dark else "#4b5563"
        w, h = 880, 112
        s = Svg(w, h, f"{label.title()} — {headline}")
        s.pill(1, 6, label, h=28, size=10.5,
               fill="#ffffff14" if dark else "#eceef2", stroke="#ffffff2e" if dark else None,
               color=fg, dot=(fg, "#0d1117" if dark else WHITE))
        s.text(0, 92, headline, font="serif", size=46, fill=fg, tracking=-0.9)
        if side:
            lines = wrap("sans", side, 14, 300)
            y0 = 92 - (len(lines) - 1) * 21
            for i, line in enumerate(lines):
                s.text(580, y0 + i * 21, line, size=14, fill=muted)
        s.save(f"head-{slug}-{theme}.svg")


def button(slug: str, label: str, primary: bool = False) -> None:
    size, h = 13.5, 38
    tw = faces()["bold"].width(label, size)
    w = math.ceil(tw + 58)
    s = Svg(w, h, label)
    if primary:
        s.add(f'<rect width="{w}" height="{h}" rx="{h / 2}" fill="{BLUE}"/>')
        fg = WHITE
    else:
        s.add(f'<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="{(h - 1) / 2}" fill="#fff" stroke="#cdd3dc"/>')
        fg = INK
    s.text(18, h / 2 + size * 0.36, label, font="bold", size=size, fill=fg, tracking=-0.1)
    s.add(arrow(w - 24, h / 2, 11, fg))
    s.save(f"btn-{slug}.svg")


STATS = [
    # (number, caption, columns)
    ("204", "Total repositories", 1),
    ("182K+", "Lines of production code (the-forge alone)", 1),
    ("12+", "Languages used in production", 2),
    ("232", "Internal packages designed & built", 1),
    ("164", "CLI commands implemented (the-forge)", 1),
    ("6", "Google products cloned from scratch", 1),
    ("7", "Interconnected AI platforms (MYND)", 1),
    ("2", "AI safety & cryptography frameworks", 1),
    ("24/7", "Autonomous agents in Humble", 1),
    ("4", "World’s-first projects", 1),
    ("Multiple", "SaaS products deployed to real users", 1),
]
ALL_LANGS = "Go · Rust · TypeScript · Python · Svelte · Vue · JS · Elixir · Java · HTML · Jupyter · Shell"


def scale() -> None:
    w, h = 880, 586
    s = Svg(w, h, "The scale, in numbers: " + "; ".join(f"{num} {cap}" for num, cap, _ in STATS)
            + f". Languages: {ALL_LANGS.replace(' · ', ', ')}.")
    opener, closer = frame(s, "clip", 22)
    s.add(opener)
    sky(s, "sky", [(0, "#0a2196"), (0.6, "#1338c4"), (1, "#2a5cf0")])
    s.defs.append('<pattern id="dots" width="22" height="22" patternUnits="userSpaceOnUse">'
                  '<circle cx="2" cy="2" r="1.1" fill="#fff" fill-opacity="0.09"/></pattern>')
    s.add(f'<rect width="{w}" height="{h}" fill="url(#dots)"/>')
    s.add('<circle cx="860" cy="20" r="150" fill="none" stroke="#fff" stroke-opacity="0.14"/>'
          '<circle cx="860" cy="20" r="230" fill="none" stroke="#fff" stroke-opacity="0.08"/>')

    s.pill(36, 34, "THE SCALE", h=28, fill="#ffffff1f", stroke="#ffffff55", color=WHITE, dot=(WHITE, BLUE_DEEP))
    s.text(36, 116, "The scale, in numbers", font="serif", size=50, tracking=-1)
    for i, line in enumerate(wrap("sans", "Every line of the early work was written by hand. AI acceleration came "
                                          "later, as a multiplier on existing craft.", 14, 300)):
        s.text(544, 78 + i * 21, line, size=14, fill=BLUE_SOFT)

    pad, gap, th = 36, 12, 104
    cw = (w - pad * 2 - gap * 3) / 4
    col = row = 0
    for num, cap, span in STATS:
        if col + span > 4:
            col, row = 0, row + 1
        x = pad + col * (cw + gap)
        y = 146 + row * (th + gap)
        tw = cw * span + gap * (span - 1)
        s.add(f'<rect x="{n(x)}" y="{n(y)}" width="{n(tw)}" height="{th}" rx="12" fill="#fff" fill-opacity="0.1" '
              'stroke="#fff" stroke-opacity="0.2"/>')
        s.text(x + 16, y + 50, num, font="serif", size=44, tracking=-0.8)
        if span == 1:
            for i, line in enumerate(wrap("sans", cap, 11.5, cw - 30)):
                s.text(x + 16, y + 71 + i * 15, line, size=11.5, fill=BLUE_SOFT)
        else:
            nx = x + 16 + faces()["serif"].width(num, 44, -0.8) + 14
            s.text(nx, y + 36, cap, font="bold", size=12.5)
            for i, line in enumerate(wrap("sans", ALL_LANGS, 11.5, tw - (nx - x) - 16)):
                s.text(nx, y + 56 + i * 16, line, size=11.5, fill=BLUE_SOFT)
        col += span

    grass_filter(s, "grass", scale=13, seed=4)
    hills(s, [
        [(-60, 552), (130, 530), (330, 548), (520, 560), (700, 536), (940, 522)],
        [(-60, 566), (180, 574), (400, 584), (620, 566), (940, 572)],
    ], "grass")
    s.add(closer)
    s.save("scale.svg")


COVERS = [
    # (slug, title, tag, subtitle, columns in its row)
    ("the-forge", "The Forge", "GO", "182K+ lines · 232 packages · 164 commands", 2),
    ("humble", "Humble", "TYPESCRIPT", "24/7 agents · 60+ skills · 3000+ integrations", 2),
    ("karma", "KARMA", "PYTHON", "Causal decision intelligence", 3),
    ("neuralshield", "NeuralShield AI", "PYTHON", "7-layer AI safety monitoring", 3),
    ("quantumcrypt", "QuantumCrypt AI", "PYTHON", "Post-quantum cryptography", 3),
    ("rbsp", "RBSP Framework", "PYTHON", "Search engine from scratch", 3),
    ("forge", "Forge", "RUST", "Code transformation engine", 3),
    ("indu", "INDU Foundation", "SVELTE / TS", "A programming language", 3),
    ("y0", "y0", "TS / PYTHON", "Full AI orchestration platform", 3),
    ("levelcode", "LevelCode", "TYPESCRIPT / BUN", "Open-source AI coding agent", 3),
    ("free-swarm", "Free Swarm", "ELECTRON / PYTHON", "Multi-agent coding orchestrator", 3),
    ("project-anvil", "Project Anvil", "TYPESCRIPT / NEXT.JS", "Six Google product clones · one auth system", 2),
    ("feen", "Feen", "NEXT.JS / PRISMA", "Secure API key sharing", 2),
]


def cover(index: int, slug: str, title: str, tag: str, sub: str, cols: int) -> None:
    big = cols == 2
    w, h = (400, 196) if big else (256, 160)
    k = 1.0 if big else 0.74
    s = Svg(w, h, f"{title} — {sub}")
    opener, closer = frame(s, "clip", 14)
    s.add(opener)
    s.defs.append('<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
                  '<stop offset="0" stop-color="#0a2196"/><stop offset="1" stop-color="#2050e6"/></linearGradient>'
                  '<pattern id="dots" width="18" height="18" patternUnits="userSpaceOnUse">'
                  '<circle cx="2" cy="2" r="1" fill="#fff" fill-opacity="0.1"/></pattern>')
    s.add(f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#dots)"/>')

    # thin decorative arcs, placed differently on every card
    rnd = lambda j: (math.sin(index * 12.9898 + j * 78.233) * 43758.5453) % 1  # noqa: E731
    cx, cy = w * (0.62 + 0.3 * rnd(1)), h * (0.02 + 0.25 * rnd(2))
    for j, r in enumerate((0.34, 0.52)):
        s.add(f'<circle cx="{n(cx)}" cy="{n(cy)}" r="{n(w * r * (0.8 + 0.4 * rnd(3 + j)))}" fill="none" '
              f'stroke="#fff" stroke-opacity="{0.2 - j * 0.08}"/>')
    s.add(f'<circle cx="{n(w * 0.1 * rnd(5))}" cy="{n(h * 0.95)}" r="{n(w * 0.3)}" fill="#fff" fill-opacity="0.05"/>')

    pad = 20 * k + 2
    s.pill(pad, pad - 2, tag, h=22 * k + 3, size=9.5 * k + 1.2, fill="#ffffff1f", stroke="#ffffff55", color=WHITE,
           tracking=0.8 * k)
    ty = h * (0.53 if big else 0.52)
    s.text(pad, ty, title, font="serif", size=44 if big else 30, tracking=-0.8 * k)
    s.text(pad, ty + (27 if big else 20), sub, size=12.5 if big else 10.5, fill=BLUE_SOFT)

    grass_filter(s, "grass", scale=9 if big else 7, seed=3 + index)
    base = h - (36 if big else 28)
    hills(s, [ridge(w, base, 12 * k + 2, index * 1.7), ridge(w, base + 16 * k, 9 * k, index * 2.9 + 1)],
          "grass", glow=6)
    s.add(closer)
    s.save(f"card-{slug}.svg")


JOURNEY = [
    ("2022", "First repo", 0.05),
    ("2023", "Building foundations", 0.12),
    ("2024", "Finding the path", 0.24),
    ("2025", "38 original projects", 0.56),
    ("2026", "204 repos and counting", 1.0),
]


def journey() -> None:
    w, h = 880, 400
    s = Svg(w, h, "The journey: " + "; ".join(f"{y} — {c}" for y, c, _ in JOURNEY))
    opener, closer = frame(s, "clip", 22)
    s.add(opener)
    sky(s, "sky", [(0, "#8cc4f2"), (0.55, "#c5e3fa"), (1, "#f0f8ff")])
    s.defs.append('<radialGradient id="puff"><stop offset="0" stop-color="#fff" stop-opacity="0.9"/>'
                  '<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>')
    s.add('<ellipse cx="700" cy="70" rx="230" ry="46" fill="url(#puff)"/>'
          '<ellipse cx="180" cy="250" rx="260" ry="52" fill="url(#puff)" opacity="0.7"/>')
    s.pill(36, 34, "THE JOURNEY", h=28, fill="#ffffffb3", color=INK, dot=(INK, WHITE))
    s.text(36, 116, "From first repo to 204", font="serif", size=50, fill=INK, tracking=-1)

    x0, x1, y_lo, y_hi = 86, 790, 300, 176
    pts = [(x0 + (x1 - x0) * i / (len(JOURNEY) - 1), y_lo - (y_lo - y_hi) * v) for i, (_, _, v) in enumerate(JOURNEY)]
    line = smooth(pts)
    s.defs.append('<linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1a44e8" '
                  'stop-opacity="0.28"/><stop offset="1" stop-color="#1a44e8" stop-opacity="0"/></linearGradient>')
    s.add(f'<path d="{line}L{n(x1)} 340L{n(x0)} 340Z" fill="url(#area)"/>')
    s.add(f'<path d="{line}" fill="none" stroke="{BLUE}" stroke-width="2.5" stroke-linecap="round"/>')
    for i, ((x, y), (year, cap, _)) in enumerate(zip(pts, JOURNEY)):
        last = i == len(JOURNEY) - 1
        s.add(f'<circle cx="{n(x)}" cy="{n(y)}" r="{7 if last else 5.5}" fill="#fff" stroke="{BLUE}" stroke-width="2.5"/>')
        if last:
            right = x + 34
            s.text(right, y - 20, year, font="serif", size=36, fill=INK, anchor="end", tracking=-0.5)
            cw = faces()["bold"].width(cap, 11.5) + 26
            s.add(f'<rect x="{n(right - cw)}" y="{n(y - 82)}" width="{n(cw)}" height="24" rx="12" fill="{INK}"/>')
            s.text(right - cw / 2, y - 65.8, cap, font="bold", size=11.5, anchor="middle")
        else:
            s.text(x, y - 34, year, font="serif", size=28, fill=INK, anchor="middle", tracking=-0.4)
            s.text(x, y - 17, cap, size=11.5, fill="#334155", anchor="middle")

    grass_filter(s, "grass", scale=14, seed=9)
    hills(s, [
        [(-60, 350), (130, 336), (320, 352), (520, 364), (720, 346), (940, 332)],
        [(-60, 372), (200, 384), (430, 392), (650, 374), (940, 380)],
    ], "grass")
    s.add(closer)
    s.save("journey.svg")


def philosophy() -> None:
    w, h = 880, 330
    s = Svg(w, h, "I don't stop at “it works” — I stop at “it's right.” Yethikrishna R, Kerala, India.")
    opener, closer = frame(s, "clip", 22)
    s.add(opener)
    sky(s, "sky", [(0, "#1034dc"), (0.55, "#2152f0"), (1, "#7fa8ff")])
    s.defs.append('<radialGradient id="puff"><stop offset="0" stop-color="#fff" stop-opacity="0.5"/>'
                  '<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>')
    s.add('<ellipse cx="150" cy="170" rx="220" ry="44" fill="url(#puff)" opacity="0.6"/>'
          '<ellipse cx="760" cy="90" rx="200" ry="40" fill="url(#puff)" opacity="0.5"/>')
    s.pill(w / 2, 40, "PHILOSOPHY", h=28, fill="#ffffff22", stroke="#ffffff66", color=WHITE,
           dot=(WHITE, BLUE), anchor="middle")
    s.text(w / 2, 128, "I don’t stop at “it works.”", font="serif", size=56, anchor="middle", tracking=-1.2)
    s.text(w / 2, 186, "I stop at “it’s right.”", font="serif", size=56, anchor="middle", tracking=-1.2)
    grass_filter(s, "grass", scale=16, seed=5)
    hills(s, [
        [(-60, 256), (110, 232), (290, 250), (470, 264), (650, 238), (800, 222), (940, 236)],
        [(-60, 268), (150, 284), (350, 296), (540, 272), (740, 268), (940, 286)],
        [(-60, 312), (200, 300), (430, 316), (660, 322), (940, 300)],
    ], "grass")
    sig = "Yethikrishna R  ·  Kerala, India"
    s.text(w / 2, 313, sig, font="bold", size=13.5, anchor="middle", fill="#0c3a10", opacity=0.6)
    s.text(w / 2, 312, sig, font="bold", size=13.5, anchor="middle")
    s.add(closer)
    s.save("philosophy.svg")


def main() -> None:
    for old in OUT.glob("*.svg"):
        old.unlink()
    hero()
    for slug, label, primary in [("portfolio", "Portfolio", True), ("github", "GitHub", False),
                                 ("wiki", "Mynd Labs knowledge base", False), ("site", "yethikrishna.is-a.dev", False),
                                 ("site-v2", "yethikrishna.is-a-good.dev", False), ("linkedin", "LinkedIn", False)]:
        button(slug, label, primary)
    header("about", "WHO I AM", "A builder from Kerala, India")
    header("work", "THE WORK", "Built from scratch, shipped for real",
           "Infrastructure, AI platforms, deep tech and products. Every architecture designed before it was coded.")
    header("stats", "GITHUB STATS", "Activity, in the open")
    header("stack", "STACK", "Whatever the project demands")
    scale()
    for i, c in enumerate(COVERS):
        cover(i, *c)
    journey()
    philosophy()


if __name__ == "__main__":
    main()

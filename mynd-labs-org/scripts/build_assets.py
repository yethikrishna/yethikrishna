#!/usr/bin/env python3
"""Generate the artwork that profile/README.md embeds, into profile/assets/.

    pip install fonttools uharfbuzz
    python3 scripts/build_assets.py

GitHub strips CSS from READMEs, so the organization page's look lives in SVG
images. They follow the Mynd Labs brand spec (https://myndlabs.tech/brand):
one base, one ink, one accent, Satoshi for display, mono for labels, a 32px
dot grid, hairline dividers, no gradients.

Every piece of text is drawn as vector outlines, shaped with HarfBuzz, so the
images render the same everywhere and no font file is embedded or committed.
Satoshi (ITF Free Font License) and Geist Mono (SIL OFL) are downloaded once
into a cache directory outside the repository.

Most panels are written twice, for GitHub's light and dark themes; the README
picks one with <picture>. Edit the copy near the bottom and re-run.
"""
from __future__ import annotations

import io
import math
import os
import random
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "profile" / "assets"
CACHE = Path(os.environ.get("README_FONT_CACHE", Path.home() / ".cache" / "readme-assets" / "mynd"))

SATOSHI_ZIP = "https://api.fontshare.com/v2/fonts/download/satoshi"
GEIST = "https://cdn.jsdelivr.net/npm/geist@1.9.2/dist/fonts/geist-mono/GeistMono-{w}.ttf"

W = 880  # every full-width panel is drawn 880 units wide


# ---------------------------------------------------------------- brand


@dataclass(frozen=True)
class Theme:
    name: str
    base: str       # ground
    ink: str        # text and lines
    dim: str        # secondary text
    accent: str     # volt, rationed
    on_accent: str  # text set on the accent


DARK = Theme("dark", "#0A0A0B", "#E8E8E3", "#7A7A74", "#C8FF3E", "#0A0A0B")
LIGHT = Theme("light", "#F2F1EC", "#161613", "#6E6E68", "#4E7600", "#F2F1EC")
THEMES = (LIGHT, DARK)

# The official monogram (https://myndlabs.tech/logos/mynd-monogram.svg), drawn in a 512 box.
MONOGRAM = ("M160 140C160 129 169 120 180 120L215 120C223 120 230 124 234 131L287 229L340 131C344 124 351 120 "
            "359 120L394 120C405 120 414 129 414 140L414 292C414 300 407 307 399 307C395 307 392 306 389 303L378 "
            "294L378 189L317 300C313 308 306 312 297 312L277 312C268 312 261 308 257 300L196 189L196 392C196 403 "
            "187 412 176 412L180 412C169 412 160 403 160 392Z")

# ---------------------------------------------------------------- fonts


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"downloading {dest.name}")
    with urllib.request.urlopen(url) as r:
        dest.write_bytes(r.read())


def _satoshi(weight: str) -> Path:
    path = CACHE / f"Satoshi-{weight}.otf"
    if not path.exists():
        archive = CACHE / "satoshi.zip"
        if not archive.exists():
            _download(SATOSHI_ZIP, archive)
        with zipfile.ZipFile(archive) as z:
            member = next(m for m in z.namelist() if m.endswith(f"OTF/Satoshi-{weight}.otf"))
            path.write_bytes(z.read(member))
    return path


def _geist(weight: str) -> Path:
    path = CACHE / f"GeistMono-{weight}.ttf"
    if not path.exists():
        _download(GEIST.format(w=weight), path)
    return path


class Face:
    def __init__(self, key: str, path: Path):
        self.key = key
        self.tt = TTFont(path)
        self.glyphs = self.tt.getGlyphSet()
        self.upm = self.tt["head"].unitsPerEm
        self.cap = getattr(self.tt["OS/2"], "sCapHeight", 0) or self.upm * 0.7
        self.hb = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
        self._shaped: dict[str, list[tuple[int, int]]] = {}
        self._paths: dict[int, str] = {}

    def shape(self, text: str) -> list[tuple[int, int]]:
        """[(glyph id, advance in font units)], with kerning and ligatures applied."""
        if text not in self._shaped:
            buf = hb.Buffer()
            buf.add_str(text)
            buf.guess_segment_properties()
            hb.shape(self.hb, buf, {"kern": True, "liga": True})
            run = [(i.codepoint, p.x_advance) for i, p in zip(buf.glyph_infos, buf.glyph_positions)]
            if any(gid == 0 for gid, _ in run):
                raise ValueError(f"{self.key} has no glyph for part of {text!r}")
            self._shaped[text] = run
        return self._shaped[text]

    def path(self, gid: int) -> str:
        if gid not in self._paths:
            pen = SVGPathPen(self.glyphs, ntos=lambda v: str(round(v)))
            self.glyphs[self.tt.getGlyphName(gid)].draw(pen)
            self._paths[gid] = pen.getCommands()
        return self._paths[gid]

    def width(self, text: str, size: float, track: float = 0.0) -> float:
        units = sum(a for _, a in self.shape(text))
        return (units / self.upm + track * max(len(text) - 1, 0)) * size


_FACES: dict[str, Face] = {}


def face(key: str) -> Face:
    if not _FACES:
        _FACES["black"] = Face("k", _satoshi("Black"))
        _FACES["bold"] = Face("b", _satoshi("Bold"))
        _FACES["medium"] = Face("m", _satoshi("Medium"))
        _FACES["regular"] = Face("r", _satoshi("Regular"))
        _FACES["mono"] = Face("n", _geist("Regular"))
        _FACES["monom"] = Face("o", _geist("Medium"))
    return _FACES[key]


def wrap(font: str, text: str, size: float, max_w: float, track: float = 0.0) -> list[str]:
    f = face(font)
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and f.width(trial, size, track) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- svg


def n(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


class Svg:
    def __init__(self, w: float, h: float, label: str, theme: Theme):
        self.w, self.h, self.title, self.t = w, h, label, theme
        self.defs: dict[str, str] = {}
        self.extra_defs: list[str] = []
        self.body: list[str] = []
        self.css: list[str] = []

    def add(self, markup: str) -> None:
        self.body.append(markup)

    # -- type ---------------------------------------------------------
    def text(self, x, y, s, font="regular", size=14.0, fill=None, anchor="start", track=0.0,
             opacity=1.0, outline: float | None = None) -> float:
        """Draw text as outlines. `track` is letter-spacing in em. `outline` strokes instead of filling."""
        f = face(font)
        k = size / f.upm
        width = f.width(s, size, track)
        x0 = x - width if anchor == "end" else x - width / 2 if anchor == "middle" else x
        uses, pen = [], 0.0
        for gid, adv in f.shape(s):
            d = f.path(gid)
            if d:
                gid_ref = f"{f.key}{gid}"
                self.defs[gid_ref] = d
                uses.append(f'<use href="#{gid_ref}"' + (f' x="{n(pen)}"' if pen else "") + "/>")
            pen += adv + track * f.upm
        color = fill or self.t.ink
        paint = (f'fill="none" stroke="{color}" stroke-width="{n(outline / k)}" stroke-linejoin="round"'
                 if outline else f'fill="{color}"')
        op = f' opacity="{opacity}"' if opacity != 1 else ""
        self.add(f'<g transform="translate({n(x0)} {n(y)}) scale({k:.5f} {-k:.5f})" {paint}{op}>{"".join(uses)}</g>')
        return width

    def label(self, x, y, s, fill=None, size=10.5, anchor="start", track=0.22, opacity=1.0, font="mono") -> float:
        """Uppercase, wide-tracked mono: the voice of the spec sheet."""
        return self.text(x, y, s.upper(), font=font, size=size, fill=fill or self.t.dim, anchor=anchor,
                         track=track, opacity=opacity)

    def para(self, x, y, s, max_w, font="regular", size=13.0, lead=1.5, fill=None, opacity=1.0, track=0.0) -> float:
        """Wrapped paragraph; returns the y of the line after the last one."""
        for line in wrap(font, s, size, max_w, track):
            self.text(x, y, line, font=font, size=size, fill=fill, opacity=opacity, track=track)
            y += size * lead
        return y

    # -- marks --------------------------------------------------------
    def hair(self, x1, y1, x2, y2, opacity=0.14, color=None, width=1.0) -> None:
        self.add(f'<path d="M{n(x1)} {n(y1)}L{n(x2)} {n(y2)}" stroke="{color or self.t.ink}" '
                 f'stroke-opacity="{opacity}" stroke-width="{n(width)}" fill="none"/>')

    def plus(self, x, y, size=5.0, opacity=0.4) -> None:
        self.add(f'<path d="M{n(x - size)} {n(y)}H{n(x + size)}M{n(x)} {n(y - size)}V{n(y + size)}" '
                 f'stroke="{self.t.ink}" stroke-opacity="{opacity}" fill="none"/>')

    def star(self, x, y, r=4.0, fill=None) -> None:
        q = r * 0.22
        self.add(f'<path d="M{n(x)} {n(y - r)}L{n(x + q)} {n(y - q)}L{n(x + r)} {n(y)}L{n(x + q)} {n(y + q)}'
                 f'L{n(x)} {n(y + r)}L{n(x - q)} {n(y + q)}L{n(x - r)} {n(y)}L{n(x - q)} {n(y - q)}Z" '
                 f'fill="{fill or self.t.accent}"/>')

    def arrow(self, x, y, size, color, width=1.4) -> None:
        h = size / 2
        self.add(f'<path d="M{n(x - h)} {n(y)}H{n(x + h)}M{n(x + h - size * 0.36)} {n(y - size * 0.36)}'
                 f'L{n(x + h)} {n(y)}L{n(x + h - size * 0.36)} {n(y + size * 0.36)}" fill="none" stroke="{color}" '
                 f'stroke-width="{width}" stroke-linecap="square"/>')

    def ground(self, grid: bool = True) -> None:
        """Base colour, 32px dot grid, hairline frame and registration marks."""
        t = self.t
        self.add(f'<rect width="{n(self.w)}" height="{n(self.h)}" fill="{t.base}"/>')
        if grid:
            self.extra_defs.append('<pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse" x="4" y="4">'
                                   f'<circle cx="16" cy="16" r="0.9" fill="{t.ink}" fill-opacity="0.16"/></pattern>')
            self.add(f'<rect width="{n(self.w)}" height="{n(self.h)}" fill="url(#grid)"/>')

    def frame(self, bottom: float | None = None) -> None:
        self.add(f'<rect x="0.5" y="0.5" width="{n(self.w - 1)}" height="{n(self.h - 1)}" fill="none" '
                 f'stroke="{self.t.ink}" stroke-opacity="0.18"/>')
        by = (bottom or self.h) - 16
        for x, y in ((16, 16), (self.w - 16, 16), (16, by), (self.w - 16, by)):
            self.plus(x, y)

    # -- output -------------------------------------------------------
    def render(self) -> str:
        glyphs = "".join(f'<path id="{gid}" d="{d}"/>' for gid, d in self.defs.items())
        style = f"<style>{''.join(self.css)}</style>" if self.css else ""
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n(self.w)} {n(self.h)}" width="{n(self.w)}" '
            f'height="{n(self.h)}" role="img" aria-label="{escape(self.title)}"><title>{escape(self.title)}</title>'
            f"{style}<defs>{glyphs}{''.join(self.extra_defs)}</defs>{''.join(self.body)}</svg>\n"
        )

    def save(self, name: str) -> None:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / name).write_text(self.render(), encoding="utf-8")
        print(f"  profile/assets/{name}")


def themed(build):
    """Run a panel builder once per theme."""
    for theme in THEMES:
        build(theme)


def constellation(s: Svg, box: tuple[float, float, float, float], count: int, seed: int, keep_clear=None) -> None:
    """The context graph: scattered nodes joined to their nearest neighbours by hairlines."""
    rnd = random.Random(seed)
    x0, y0, x1, y1 = box
    pts: list[tuple[float, float]] = []
    while len(pts) < count:
        p = (rnd.uniform(x0, x1), rnd.uniform(y0, y1))
        if keep_clear and keep_clear(*p):
            continue
        if all(math.dist(p, q) > 34 for q in pts):
            pts.append(p)
    lines = set()
    for i, p in enumerate(pts):
        near = sorted(range(len(pts)), key=lambda j: math.dist(p, pts[j]))[1:3]
        for j in near:
            if math.dist(p, pts[j]) < 150:
                lines.add((min(i, j), max(i, j)))
    d = "".join(f"M{n(pts[a][0])} {n(pts[a][1])}L{n(pts[b][0])} {n(pts[b][1])}" for a, b in sorted(lines))
    s.add(f'<path d="{d}" stroke="{s.t.ink}" stroke-opacity="0.16" fill="none"/>')
    s.add("".join(f'<circle cx="{n(x)}" cy="{n(y)}" r="1.5" fill="{s.t.ink}" fill-opacity="0.42"/>' for x, y in pts))
    s.css.append("@keyframes pulse{0%,100%{opacity:.25}50%{opacity:1}}"
                 ".p{animation:pulse 5s ease-in-out infinite}"
                 "@media (prefers-reduced-motion:reduce){.p,.q{animation:none}}")
    for i, idx in enumerate(rnd.sample(range(len(pts)), 5)):
        x, y = pts[idx]
        s.add(f'<circle class="p" style="animation-delay:{i * 1.1:.1f}s" cx="{n(x)}" cy="{n(y)}" r="2.6" '
              f'fill="{s.t.accent}"/>')


# ---------------------------------------------------------------- copy

LANES_STRIP = ["Intelligence", "Work", "Communication", "Finance", "Identity", "Infrastructure"]

STAGES = [
    ("Stage 1", "Where we are now", "The Wedge",
     "A single product solving one painful problem for one specific user, so well they come back and tell "
     "others. Y0, our cognitive runtime, is that wedge.",
     "Proof required",
     ["Retention — users come back", "Willingness to pay — revenue, not just usage",
      "An acquisition cost the business can sustain"]),
    ("Stage 2", "Earned by the wedge", "The Connected Platform",
     "The second product connects to the first through shared identity and shared context — and the "
     "connection must be noticed by the user, not just technically present.",
     "What it takes",
     ["A connection users actually feel", "Distribution from product one to product two",
      "Infrastructure built once, serving both"]),
    ("Stage 3", "Earned by the platform", "The Ecosystem",
     "Expansion into additional lanes — communication, finance, infrastructure — justified by the trust and "
     "distribution built in the earlier stages.",
     "What it takes",
     ["Trust accumulated across products", "Each new lane reinforced by the last",
      "Compounding loops, not parallel bets"]),
]

LAYERS = [  # top of the stack first
    ("L3", "Where work happens", "Experience Surfaces",
     "The products people actually touch — the workspace, the conversation, the invoice."),
    ("L2", "Reasoning + routing", "Mynd Runtime — Y0",
     "The cognitive engine. Y0 routes reasoning across the context graph. This is the wedge."),
    ("L1", "Shared memory", "Context Graph",
     "Documents, schedules, conversations and relationships, connected as one graph."),
    ("L0", "Permissions, audit, identity", "Identity Layer",
     "One login, one profile, one trust signal. Built first, audited hardest."),
]

LANES = [
    ("L1", "AI Layer", "Models, inference, fine-tuning, and the assistants built on top.",
     "Intense competition, real compute costs, hard differentiation."),
    ("L2", "Productivity", "Writing, organizing, planning — where work actually happens.",
     "Crowded, and habits are fragile. Genuine friction reduction wins."),
    ("L3", "Communication", "Messaging, voice, video, async collaboration.",
     "Severe cold-start problem. Network effects are real but hard to ignite."),
    ("L4", "Identity", "Single login, unified profile, a trust signal across products.",
     "Unglamorous but foundational. Carries the heaviest trust burden."),
    ("L5", "Financial Services", "Payments, invoicing, lending, and the money side of work.",
     "The most regulated lane. Compliance is a design constraint from day one."),
    ("L6", "Consumer Devices & Apps", "Hardware, OS surfaces, and consumer applications.",
     "Low hardware margins and long cycles; apps scale fast but churn fast."),
    ("L7", "Developer & Infrastructure", "APIs, developer tools, and cloud services.",
     "Developers evaluate reliability, docs, pricing, and commitment — ruthlessly."),
    ("L8", "Enterprise & Business Tools", "CRM, HR, analytics, workflow automation.",
     "Long sales cycles and high switching costs in both directions."),
]

HEADERS = [
    ("thesis", "01", "The thesis", "Every giant started narrow.", "The breadth came later. The focus came first."),
    ("sequence", "02", "The sequence", "Wedge. Platform. Ecosystem.", "Three stages, in order."),
    ("stack", "03", "The stack", "Four layers, one promise.", "Each one earning the layer above it."),
    ("map", "04", "The map", "Eight lanes, entered in sequence.", "A set of options, not a commitment."),
    ("github", "05", "On GitHub", "The work, in the open.", "What lives in this organization."),
    ("reading", "06", "Deep dives", "Under the hood, in writing.", "The story and the reasoning behind it."),
]

BUTTONS = [
    ("website", "myndlabs.tech", True),
    ("y0", "Y0 — the worker", False),
    ("wiki", "Knowledge base", False),
    ("founder", "The founder", False),
    ("domains", "Mynd Domains", False),
]

# ---------------------------------------------------------------- panels


def hero(t: Theme) -> None:
    h = 652
    s = Svg(W, h, "Mynd Labs — cognitive infrastructure. An ecosystem is earned, not declared. One connected "
                  "surface across intelligence, work, communication, and finance — built one retained user, one "
                  "trusted product, one compounding loop at a time.", t)
    s.ground()

    # context graph, kept away from the copy
    def copy_area(x, y):
        return y < 122 or y > 588 or (x < 724 and y < 372) or (x < 500 and y >= 372) or (x > 496 and y > 476)
    constellation(s, (20, 20, W - 20, 596), 30, seed=11, keep_clear=copy_area)

    # masthead
    s.add(f'<g transform="translate(34 27) scale(0.0586)" fill="{t.ink}"><path d="{MONOGRAM}"/>'
          '<circle cx="378" cy="392" r="25"/></g>')
    mw = s.text(64, 48, "Mynd", font="bold", size=23, track=-0.03)
    s.text(64 + mw + 2, 39, "®", font="bold", size=10, fill=t.accent)
    s.label(W - 36, 46, "github.com/Mynd-labs", anchor="end")
    s.hair(36, 72, W - 36, 72)
    s.label(36, 104, "Mynd Labs — Cognitive infrastructure")
    s.label(W - 36, 104, "Est. Bengaluru", anchor="end")

    # headline: two solid lines and one in outline, as on myndlabs.tech
    size = 660 / face("black").width("AN ECOSYSTEM", 1, -0.035)
    y = 104 + 34 + face("black").cap / face("black").upm * size
    for line, solid in (("AN ECOSYSTEM", True), ("IS EARNED,", True), ("NOT DECLARED", False)):
        if solid:
            s.text(34, y, line, font="black", size=size, track=-0.035)
        else:
            lw = s.text(34, y, line, font="black", size=size, track=-0.035, fill=t.ink, outline=1.5, opacity=0.5)
            s.text(34 + lw + 6, y - size * 0.46, "®", font="bold", size=size * 0.26, fill=t.dim)
        y += size * 0.94

    # index line and statement
    y0 = 428
    lw = s.label(36, y0, "[ 00 ]")
    s.hair(36 + lw + 14, y0 - 3.5, 300, y0 - 3.5, opacity=0.22)
    s.label(314, y0, "Index")
    s.para(36, y0 + 34, "One connected surface across intelligence, work, communication, and finance — built one "
                        "retained user, one trusted product, one compounding loop at a time.",
           416, font="regular", size=15.5, lead=1.52, opacity=0.74)

    # call to action (the whole banner links to myndlabs.tech)
    bw = face("monom").width("ENTER THE STORY", 10.5, 0.22) + 74
    s.add(f'<rect x="36" y="544" width="{n(bw)}" height="42" fill="{t.accent}"/>')
    s.label(58, 569, "Enter the story", fill=t.on_accent, font="monom")
    s.arrow(36 + bw - 28, 565, 11, t.on_accent)

    # three counts from the company's own description of itself
    cx = 520
    for i, (num, cap1, cap2) in enumerate((("8", "Lanes on", "the map"), ("4", "Layers,", "one promise"),
                                           ("1", "Product", "first"))):
        x = cx + i * 112
        s.hair(x, 500, x, 586, opacity=0.2)
        s.label(x + 14, 512, f"[ {'ABC'[i]} ]", size=9)
        s.text(x + 13, 562, num, font="black", size=40, track=-0.03)
        nw = face("black").width(num, 40) + 22
        s.label(x + nw + 2, 548, cap1, size=9, track=0.14)
        s.label(x + nw + 2, 562, cap2, size=9, track=0.14)

    # marquee
    s.add(f'<rect y="608" width="{W}" height="{h - 608}" fill="{t.base}"/>')
    s.hair(0, 608.5, W, 608.5, opacity=0.18)
    strip = Svg(0, 0, "", t)
    x = 0.0
    for word in LANES_STRIP:
        x += strip.label(x, 0, word, fill=t.ink, opacity=0.7) + 22
        strip.star(x, -3.6, 4)
        x += 22
    s.defs.update(strip.defs)
    run = "".join(strip.body)
    s.css.append(f"@keyframes slide{{to{{transform:translateX(-{n(x)}px)}}}}.q{{animation:slide 38s linear infinite}}")
    s.add(f'<g transform="translate(0 634)"><g class="q">{run}<g transform="translate({n(x)} 0)">{run}</g>'
          f'<g transform="translate({n(x * 2)} 0)">{run}</g></g></g>')
    s.frame(bottom=608)
    s.save(f"hero-{t.name}.svg")


def header(t: Theme, slug: str, index: str, label: str, line1: str, line2: str) -> None:
    s = Svg(W, 124, f"[ {index} ] {label} — {line1} {line2}", t)
    lw = s.label(1, 16, f"[ {index} ]")
    s.hair(lw + 16, 12.5, 286, 12.5, opacity=0.25)
    s.label(300, 16, label)
    s.text(-1, 68, line1, font="bold", size=40, track=-0.035)
    s.text(-1, 110, line2, font="bold", size=40, track=-0.035, fill=t.dim)
    s.save(f"head-{slug}-{t.name}.svg")


def sequence(t: Theme) -> None:
    h = 452
    s = Svg(W, h, "The sequence: " + " ".join(f"{st[0]}, {st[1].lower()}: {st[2]}. {st[3]} Proof required: "
                                              + "; ".join(st[5]) + "." for st in STAGES), t)
    s.ground()
    cols = [36, 316, 596]
    cw = 248
    # the rail: one earned stage, two still to earn
    s.hair(36, 60.5, W - 36, 60.5, opacity=0.3)
    s.add(f'<path d="M36 60.5H{cols[1]}" stroke="{t.accent}" stroke-width="2" fill="none"/>')
    s.css.append("@keyframes ring{0%{r:6px;opacity:.7}100%{r:16px;opacity:0}}"
                 ".g{animation:ring 2.6s ease-out infinite}@media (prefers-reduced-motion:reduce){.g{animation:none}}")
    for i, x in enumerate(cols):
        if i == 0:
            s.add(f'<circle class="g" cx="{x + 6}" cy="60.5" r="6" fill="none" stroke="{t.accent}" stroke-width="1.5"/>')
            s.add(f'<circle cx="{x + 6}" cy="60.5" r="6" fill="{t.accent}"/>')
        else:
            s.add(f'<circle cx="{x + 6}" cy="60.5" r="5.5" fill="{t.base}" stroke="{t.ink}" stroke-opacity="0.55"/>')
    for i, (stage, status, title, body, proof, items) in enumerate(STAGES):
        x = cols[i]
        if i:
            s.hair(x - 16, 96, x - 16, h - 36, opacity=0.14)
        s.label(x, 104, stage)
        s.label(x, 122, ("● " if i == 0 else "") + status, fill=t.accent if i == 0 else t.dim, font="monom")
        s.text(x - 1, 164, title, font="bold", size=24, track=-0.03)
        y = s.para(x, 192, body, cw, size=12.5, lead=1.52, opacity=0.72)
        y = max(y + 12, 300)
        s.hair(x, y - 6.5, x + cw, y - 6.5, opacity=0.14)
        s.label(x, y + 14, proof, size=9)
        y += 38
        for j, item in enumerate(items):
            s.label(x, y, f"{j + 1:02d}", size=9, fill=t.accent if i == 0 else t.dim, track=0.1)
            y = s.para(x + 26, y, item, cw - 26, size=12, lead=1.42, font="medium", opacity=0.9) + 6
    s.frame()
    s.save(f"sequence-{t.name}.svg")


def stack(t: Theme) -> None:
    h = 486
    s = Svg(W, h, "The stack, four layers: " + " ".join(f"{lv} {name} ({cap.lower()}): {body}"
                                                         for lv, cap, name, body in LAYERS)
            + " The login is not the integration. The shared context is the integration.", t)
    s.ground()
    # isometric plates, drawn bottom-up so the upper ones overlap
    cx, a, b, gap, thick = 222, 158, 50, 78, 12
    tops = [88 + i * gap for i in range(4)]  # centre y of each plate, top layer first
    for i in reversed(range(4)):
        cy = tops[i]
        hot = i == 1
        stroke = t.accent if hot else t.ink
        so = 1 if hot else 0.5
        top = f"M{cx - a} {cy}L{cx} {cy - b}L{cx + a} {cy}L{cx} {cy + b}Z"
        side = (f"M{cx - a} {cy}V{cy + thick}L{cx} {cy + b + thick}L{cx + a} {cy + thick}V{cy}"
                f"M{cx} {cy + b}V{cy + b + thick}")
        s.add(f'<path d="M{cx - a} {cy}L{cx} {cy - b}L{cx + a} {cy}V{cy + thick}L{cx} {cy + b + thick}'
              f'L{cx - a} {cy + thick}Z" fill="{t.base}"/>')
        if hot:
            s.add(f'<path d="{top}" fill="{t.accent}" fill-opacity="0.14"/>')
        s.add(f'<path d="{top}{side}" fill="none" stroke="{stroke}" stroke-opacity="{so}" stroke-linejoin="round"/>')
        # dotted surface: the plate's own context points
        rnd = random.Random(40 + i)
        dots = ""
        for _ in range(16):
            u, v = rnd.uniform(-0.8, 0.8), rnd.uniform(-0.8, 0.8)
            dots += (f'<circle cx="{n(cx + (u - v) * a / 2)}" cy="{n(cy + (u + v) * b / 2)}" r="1.2" '
                     f'fill="{stroke}" fill-opacity="{0.9 if hot else 0.4}"/>')
        s.add(dots)
        s.label(cx - a - 12, cy + 4, LAYERS[i][0], anchor="end", fill=t.accent if hot else t.dim, font="monom")
    # rows on the right, joined to their plate by a leader line
    rx, rw = 452, W - 36 - 452
    for i, (lv, cap, name, body) in enumerate(LAYERS):
        y = 46 + i * 96
        hot = i == 1
        s.hair(cx + a + 6, tops[i], rx - 16, tops[i], opacity=0.3, color=t.accent if hot else t.ink)
        s.hair(rx - 16, tops[i], rx - 16, y + 30, opacity=0.3, color=t.accent if hot else t.ink)
        if i:
            s.hair(rx, y - 18.5, W - 36, y - 18.5, opacity=0.14)
        s.label(rx, y, f"[ {lv} ]", fill=t.accent if hot else t.dim, font="monom")
        s.label(W - 36, y, cap, anchor="end", size=9)
        s.text(rx - 1, y + 30, name, font="bold", size=20, track=-0.03)
        s.para(rx, y + 50, body, rw, size=12.5, lead=1.45, opacity=0.72)
    # creed
    s.add(f'<rect y="{h - 54}" width="{W}" height="54" fill="{t.base}"/>')
    s.hair(0, h - 54.5, W, h - 54.5, opacity=0.18)
    s.label(W / 2, h - 23, "The login is not the integration. The shared context is the integration.",
            anchor="middle", fill=t.ink, size=10, track=0.18)
    s.frame()
    s.save(f"stack-{t.name}.svg")


def lanes(t: Theme) -> None:
    h = 472
    s = Svg(W, h, "The map, eight lanes: " + " ".join(f"{k} {name}: {body} {risk}" for k, name, body, risk in LANES), t)
    s.ground()
    x0, y0, cw, ch = 36, 36, 202, 200
    s.hair(x0, y0 + ch - 6.5, W - 36, y0 + ch - 6.5, opacity=0.14)
    for i, (key, name, body, risk) in enumerate(LANES):
        col, row = i % 4, i // 4
        x, y = x0 + col * cw, y0 + row * ch
        if col:
            s.hair(x, y + 2, x, y + ch - 14, opacity=0.14)
        px = x + (16 if col else 0)
        inner = cw - (16 if col else 0) - 16
        s.label(px, y + 20, f"[{key}]", font="monom")
        yy = y + 48
        for line in wrap("bold", name, 17, inner, -0.025):
            s.text(px - 0.5, yy, line, font="bold", size=17, track=-0.025)
            yy += 20
        yy = s.para(px, yy + 2, body, inner, size=12, lead=1.45, opacity=0.74)
        s.text(px, y + ch - 72, "↳", font="mono", size=10.5, fill=t.dim)
        s.para(px + 15, y + ch - 72, risk.upper(), inner - 15, font="mono", size=9, lead=1.5, fill=t.dim, track=0.07)
    s.frame()
    s.save(f"map-{t.name}.svg")


def belief(t: Theme) -> None:
    h = 340
    s = Svg(W, h, "The operating belief: we earn the right to be an ecosystem by being genuinely useful first — "
                  "measurably, repeatedly, to a specific person. Mynd Labs, built in the only order that works.", t)
    s.ground(grid=False)
    # terrain in wireframe: ridgelines receding to a horizon, one of them in the accent
    rows = 15
    for r in range(rows):
        depth = r / (rows - 1)            # 0 = horizon, 1 = foreground
        y_base = 196 + depth ** 1.7 * 150
        amp = 5 + depth ** 1.5 * 46
        pts = []
        for i in range(0, 45):
            x = -20 + i * 21
            u = x / W * math.tau
            dy = (math.sin(u * 1.1 + r * 0.55) + 0.6 * math.sin(u * 2.3 - r * 0.8 + 1.3)
                  + 0.3 * math.sin(u * 4.1 + r * 1.9))
            pts.append((x, y_base - amp * dy / 1.9))
        d = "M" + "L".join(f"{n(x)} {n(y)}" for x, y in pts)
        s.add(f'<path d="{d}L{W + 20} {h + 20}L-20 {h + 20}Z" fill="{t.base}"/>')
        if r == 9:
            route = d
        s.add(f'<path d="{d}" fill="none" stroke="{t.ink}" stroke-opacity="{round(0.12 + depth * 0.34, 2)}"/>')
    s.add(f'<path d="{route}" fill="none" stroke="{t.accent}" stroke-width="1.6"/>')
    s.label(W / 2, 50, "[ The operating belief ]", anchor="middle")
    s.text(W / 2, 100, "We earn the right to be an ecosystem", font="bold", size=33, anchor="middle", track=-0.035)
    s.text(W / 2, 140, "by being genuinely useful first.", font="bold", size=33, anchor="middle", track=-0.035,
           fill=t.dim)
    s.label(W / 2, 172, "Measurably, repeatedly, to a specific person.", anchor="middle", fill=t.ink, size=10)
    tag = "Mynd Labs — Built in the only order that works"
    tw = face("mono").width(tag.upper(), 9.5, 0.22)
    s.add(f'<rect x="{n(W / 2 - tw / 2 - 16)}" y="{h - 42}" width="{n(tw + 32)}" height="24" fill="{t.base}" '
          f'stroke="{t.ink}" stroke-opacity="0.2"/>')
    s.label(W / 2, h - 26.5, tag, anchor="middle", size=9.5, fill=t.ink)
    s.frame()
    s.save(f"belief-{t.name}.svg")


def button(slug: str, label: str, primary: bool) -> None:
    """Link buttons carry their own ground, so one version works on both GitHub themes."""
    t = DARK
    h = 40
    tw = face("monom").width(label.upper(), 10.5, 0.2)
    w = math.ceil(tw + 70)
    s = Svg(w, h, label, t)
    if primary:
        s.add(f'<rect width="{w}" height="{h}" fill="{t.accent}"/>')
        fg = t.on_accent
    else:
        s.add(f'<rect width="{w}" height="{h}" fill="{t.base}"/><rect x="0.5" y="0.5" width="{w - 1}" '
              f'height="{h - 1}" fill="none" stroke="{t.ink}" stroke-opacity="0.3"/>')
        fg = t.ink
    s.label(20, 24, label, fill=fg, font="monom", track=0.2)
    s.arrow(w - 26, 20, 10, fg)
    s.save(f"btn-{slug}.svg")


def main() -> None:
    if OUT.exists():
        for old in OUT.glob("*.svg"):
            old.unlink()
    themed(hero)
    for args in HEADERS:
        themed(lambda t, a=args: header(t, *a))
    themed(sequence)
    themed(stack)
    themed(lanes)
    themed(belief)
    for args in BUTTONS:
        button(*args)


if __name__ == "__main__":
    main()

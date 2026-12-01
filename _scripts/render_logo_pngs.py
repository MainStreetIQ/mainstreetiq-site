#!/usr/bin/env python3
"""Render the logo kit PNGs from their SVGs with headless Chromium.

The SVGs in assets/logos/ are the source of truth. Each PNG is rendered from its
own SVG at a fixed pixel size with a transparent background, with Outfit loaded
through @font-face so the SVG font stack never falls back to Helvetica.

logo-email-square.png has no SVG of its own: it is built here from the mark and
wordmark of logo-namemark-light.svg, centered, with no tagline.

Usage:
    python _scripts/render_logo_pngs.py --font-dir /path/to/outfit/ttfs [name ...]

With no names, every target below is rendered. Requires Playwright + Chromium.
"""
import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

LOGOS = Path(__file__).resolve().parent.parent / "assets" / "logos"

# name -> (width, height) in px. Every SVG target is 4x its viewBox.
TARGETS = {
    "logo-namemark-light": (1440, 224),
    "logo-namemark-dark": (1440, 224),
    "logo-wordmark-light": (1440, 160),
    "logo-wordmark-dark": (1440, 160),
    "logo-stacked-light": (1280, 880),
    "logo-stacked-dark": (1280, 880),
    "logo-email-square": (1280, 1280),
}

FONT_WEIGHTS = {300: "Light", 400: "Regular", 500: "Medium", 600: "SemiBold", 700: "Bold"}

# Namemark mark and wordmark, scaled for a 320x320 square. Mark geometry is the
# namemark's (circle r22, stroke 2, tail 8.4->19 from center, bar 2.8 x 51.6)
# scaled by 2.2; wordmark keeps the namemark's 0.25 letter-spacing ratio.
SQUARE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 320" fill="none">
  <g id="lockup">
    <circle cx="160" cy="100" r="48.4" stroke="#2B4E8C" stroke-width="4.4" fill="none"/>
    <line x1="178.48" y1="118.48" x2="201.8" y2="141.8" stroke="#2B4E8C" stroke-width="4.4" stroke-linecap="round"/>
    <rect x="156.92" y="43.24" width="6.16" height="113.52" fill="#5BB8FF"/>
    <text id="name" x="0" y="210" font-family="'Outfit','Helvetica Neue',Arial,sans-serif" font-size="22" font-weight="500" letter-spacing="5.5" fill="#2B4E8C">MAIN STREET IQ</text>
  </g>
</svg>"""

# Center the wordmark under the mark by its ink box (letter-spacing adds trailing
# space after the last glyph, so text-anchor=middle would sit off-center), then
# center the whole lockup in the square.
CENTER_SQUARE_JS = """() => {
  const svg = document.querySelector('svg');
  const name = svg.querySelector('#name');
  const n = name.getBBox();
  const spacing = parseFloat(name.getAttribute('letter-spacing'));
  const inkW = n.width - spacing;
  name.setAttribute('x', (160 - inkW / 2).toString());
  const g = svg.querySelector('#lockup');
  const b = g.getBBox();
  const dx = 160 - (b.x + (b.width - spacing) / 2);
  const dy = 160 - (b.y + b.height / 2);
  g.setAttribute('transform', `translate(${dx} ${dy})`);
}"""


def font_css(font_dir: Path) -> str:
    rules = []
    for weight, label in FONT_WEIGHTS.items():
        ttf = font_dir / f"Outfit-{label}.ttf"
        if not ttf.exists():
            sys.exit(f"missing font: {ttf}")
        rules.append(
            f"@font-face{{font-family:'Outfit';font-weight:{weight};"
            f"src:url('{ttf.as_uri()}') format('truetype');}}"
        )
    return "\n".join(rules)


def svg_source(name: str) -> str:
    if name == "logo-email-square":
        return SQUARE_SVG
    return (LOGOS / f"{name}.svg").read_text()


def render(page, name: str, size: tuple, css: str) -> None:
    w, h = size
    svg = svg_source(name).replace("<svg ", f'<svg width="{w}" height="{h}" ', 1)
    html = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        f"{css}\nhtml,body{{margin:0;padding:0;background:transparent;}}"
        "svg{display:block;}</style></head><body>"
        # Force each weight to load before measuring or painting.
        "<div style='position:absolute;left:-9999px;font-family:Outfit'>"
        "<span style='font-weight:400'>x</span><span style='font-weight:500'>x</span></div>"
        f"{svg}</body></html>"
    )
    page.set_viewport_size({"width": w, "height": h})
    page.set_content(html)
    page.evaluate("document.fonts.ready")
    for weight in (400, 500):
        if not page.evaluate(f"document.fonts.check('{weight} 20px Outfit')"):
            sys.exit(f"{name}: Outfit {weight} did not load")
    if name == "logo-email-square":
        page.evaluate(CENTER_SQUARE_JS)
    out = LOGOS / f"{name}.png"
    page.screenshot(path=str(out), omit_background=True, clip={"x": 0, "y": 0, "width": w, "height": h})
    if name == "logo-email-square":
        center_by_ink(out)
    print(f"rendered {out.name} {w}x{h}")


def center_by_ink(path: Path) -> None:
    """Shift the lockup by whole pixels so its visible ink sits dead center.

    getBBox measures font ascent/descent, not ink, so the JS pass leaves the
    lockup a few pixels off. A whole-pixel move is lossless.
    """
    from PIL import Image

    im = Image.open(path).convert("RGBA")
    box = im.getchannel("A").getbbox()
    ink = im.crop(box)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.paste(ink, ((im.width - ink.width) // 2, (im.height - ink.height) // 2))
    out.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--font-dir", required=True, type=Path, help="folder holding Outfit-{Light,Regular,Medium,SemiBold,Bold}.ttf")
    ap.add_argument("names", nargs="*", help="targets to render (default: all)")
    args = ap.parse_args()
    names = args.names or list(TARGETS)
    unknown = [n for n in names if n not in TARGETS]
    if unknown:
        sys.exit(f"unknown target(s): {', '.join(unknown)}")
    css = font_css(args.font_dir.expanduser().resolve())
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(device_scale_factor=1)
        for name in names:
            render(page, name, TARGETS[name], css)
        browser.close()


if __name__ == "__main__":
    main()

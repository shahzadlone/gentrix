"""Render the Gentrix identity from the original Weave paths.

Requires rsvg-convert on PATH. Run: uv run lab/weave.py
"""
# /// script
# dependencies = ["Pillow>=11", "fonttools[woff]>=4.55"]
# ///
from io import BytesIO
from math import pi
from pathlib import Path
from random import Random
from subprocess import check_output
from xml.etree import ElementTree

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont


DESIGN = Path(__file__).resolve().parents[1] / 'design'
OUT = DESIGN / 'marks'
MARK = ElementTree.parse(OUT / 'weave.svg').find('{*}path')
INK = MARK.get('stroke')
STRANDS = ['M' + p for p in MARK.get('d').split('M')[1:]]
BASE = f'<path stroke="{INK}" d="{MARK.get("d")}"/>'
DURATION = 50  # ms per frame


def artwork(name, phase=None):
    """Emit a CSS animation, or sample its same linear keyframes for a raster frame."""
    rules = []

    def track(prop, stops):
        if phase is None:
            key = f'w{len(rules)}'
            frames = ' '.join(f'{step}%{{{prop}:{v}}}' for step, v in stops)
            rules.append(f'@keyframes {key}{{{frames}}}')
            rules.append(f'.{key}{{animation:{key} {PERIODS[name] * DURATION}ms linear infinite}}')
            return f'class="{key}"'
        for (a, x), (b, y) in zip(stops, stops[1:]):
            if phase <= b:
                return f'{prop}="{x + (y - x) * (phase - a) / (b - a):.4f}"'

    if name == 'stitch':
        layers = [f'<g opacity=".22">{BASE}</g>']
        for i, strand in enumerate(STRANDS):
            start = 2 + 11 * i
            end = 56 + 4 * i
            length = [276, 98, 125][i]
            dash = track('stroke-dashoffset', [(0, length), (start, length), (end, 0), (84, 0), (100, -length)])
            layers.append(f'<path d="{strand}" stroke="{INK}" stroke-dasharray="{length} {length}" {dash}/>')
    elif name == 'signal':
        layers = [BASE]
        for size, color in [(90, '#1fd965'), (52, '#64ff9b'), (14, '#e4ffe9')]:
            dash = track('stroke-dashoffset', [(0, size + 6), (100, size - 434)])
            layers.append(f'<path d="{MARK.get("d")}" stroke="{color}" stroke-dasharray="{size} {440-size}" {dash}/>')
    else:
        layers = [f'<g transform="translate(14.4 14.4) scale(.7)">{BASE}</g>',
                  f'<circle cx="48" cy="48" r="44" stroke="{INK}" stroke-width="2" opacity=".23"/>']
        for radius, length, color, direction in [(44, 97, '#39e265', 1), (44, 10, '#ddffe8', 1), (38, 62, INK, -1)]:
            circumference = round(2*pi*radius, 4)
            dash = track('stroke-dashoffset', [(0, length), (100, length - direction * circumference)])
            layers.append(f'<circle r="{radius}" cx="48" cy="48" stroke="{color}" stroke-width="3" stroke-dasharray="{length} {circumference-length:.4f}" {dash}/>')
    style = ''
    if rules:
        css = '\n'.join(rules)
        style = '<style>\n@media (prefers-reduced-motion: no-preference) {\n' + css + '\n}\n</style>'
        # SVG renderers without CSS animation support must show the completed mark.
        if name != 'stitch':
            style = style.replace('<style>', '<style>\n@media (prefers-reduced-motion: reduce) { [class] { display:none } }')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96" width="144" height="144">\n'
            f'<title>Gentrix · Weave / {name.title()}</title>\n{style}\n'
            f'<g fill="none" stroke-width="{MARK.get("stroke-width")}" stroke-linejoin="round" stroke-linecap="round">\n'
            + '\n'.join(layers) + '\n</g>\n</svg>\n')


def render(svg, size):
    png = check_output(['rsvg-convert', '-w', str(size * 2)], input=svg.encode())
    return Image.open(BytesIO(png)).convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)


def gif(name, frames, transparent=False):
    # One shared palette prevents static text and fine edges from shimmering.
    swatches = Image.new('RGB', (256, 64))
    for i in range(4):
        sample = frames[i * len(frames) // 4].convert('RGB')
        if not transparent and i == 1:
            sample = sample.crop((0, 0, 240, 240))
        swatches.paste(sample.resize((64, 64), Image.Resampling.NEAREST), (64*i, 0))
    palette = swatches.quantize(127)
    indexed = []
    for frame in frames:
        page = frame.convert('RGB').quantize(palette=palette, dither=Image.Dither.NONE)
        if transparent:
            page.paste(255, mask=frame.getchannel('A').point(lambda a: 255 if a < 118 else 0))
        indexed.append(page)
    options = {'transparency': 255, 'disposal': 2} if transparent else {}
    indexed[0].save(OUT / f'{name}.gif', save_all=True, append_images=indexed[1:],
                    duration=DURATION, loop=0, optimize=False, **options)


def font(name, size):
    face = TTFont(DESIGN / 'fonts' / f'{name}.woff2')
    face.flavor = None
    data = BytesIO()
    face.save(data)
    data.seek(0)
    return ImageFont.truetype(data, size)


def banner():
    width, height = 1280, 338
    base = Image.new('RGB', (width, height), '#070a09')
    draw = ImageDraw.Draw(base)
    face = font('funnel-display', 145)
    origin = round((width - face.getlength('Gentrix') - 182) / 2)
    draw.text((origin + 182, 167), 'Gentrix', font=face, anchor='lm', fill='#f5faf7', stroke_width=1)
    mono = font('commit-mono', 15)
    rng = Random(301)
    count = 80
    streams = []
    for x in range(9, width, 21):
        power = min(1, max(0, (abs(x - width/2) - (width/2 - origin + 26)) / 210))
        if not power:
            continue
        offset = rng.randrange(22)
        for y in range(offset, height, 22):
            level = int(power * rng.randint(18, 64))
            draw.text((x, y), rng.choice('01:/+*GTX'), font=mono, fill=(6, 10+level, 9+level//2))
        streams.append((x, offset, rng.randrange(count), power*rng.uniform(.38, 1), rng.sample('01:/+*XGT<>', 9)))
    for x in (28, width - 28):
        for y in (27, height - 27):
            draw.line((x-5,y,x+5,y), fill='#529368')
            draw.line((x,y-5,x,y+5), fill='#529368')
    still = render((OUT / 'weave.svg').read_text(), 166)
    frames = []
    for step in range(count):
        page = base.copy()
        draw = ImageDraw.Draw(page)
        for x, offset, delay, strength, letters in streams:
            head = (step + delay) % count / count * 25 - 1
            for i, char in enumerate(letters):
                y = offset + (int(head)-i)*22
                if -20 < y < height:
                    level = int(strength * (1 - i/9)**2 * 195)
                    draw.rectangle((x, y, x+11, y+20), fill='#070a09')
                    draw.text((x, y), char, font=mono, fill=(6+level//7, 23+level, 14+level//2))
        if not step:
            poster = page.copy()
            poster.paste(still, (origin, 86), still)
            poster.save(OUT / 'gentrix.png', optimize=True)
        mark = render(artwork('signal', (step * 2 % count) * 100 / count), 166)
        page.paste(mark, (origin, 86), mark)
        frames.append(page)
    gif('gentrix', frames)


PERIODS = {'stitch': 56, 'signal': 40, 'orbit': 32}
if __name__ == '__main__':
    for name, length in PERIODS.items():
        (OUT / f'{name}.svg').write_text(artwork(name))
        # Start the transparent loop on a complete mark for static GIF viewers.
        offset = int(length * .75) if name == 'stitch' else 0
        frames = [render(artwork(name, (i + offset) % length * 100 / length), 144) for i in range(length)]
        gif(name, frames, True)
    render((OUT / 'weave.svg').read_text(), 512).save(OUT / 'weave.png')
    banner()

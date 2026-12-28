"""Pair results only after the separate shared-library processes have exited."""

import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont


def font(pattern, size):
    path = subprocess.check_output(['fc-match', '-f', '%{file}', pattern], text=True)
    return ImageFont.truetype(path, size)


def illustration(arms, dest):
    # Render literal rows from the two PTYs, without recomputing wraps from text.
    image = Image.new('RGB', (1060, 302), '#111925')
    draw = ImageDraw.Draw(image)
    heading = font('Noto Sans:style=Bold', 22)
    mono = font('Noto Sans Mono', 29)
    small = font('Noto Sans', 20)
    draw.line((529, 28, 529, 274), fill='#42566b', width=2)
    for left, key, title, color in [(40, 'release', '1.1.0   /   Published', '#ffac8c'),
                                     (570, 'fixed', '1.1.0   /   Patched', '#82ddc0')]:
        live = arms[key]['apps']['vim']
        x, y = live['cursor']
        draw.text((left, 24), title, fill=color, font=heading)
        for row, text in enumerate(live['physical_after']):
            for col, ch in enumerate(text):
                sx, sy = left + col * 19, 78 + 44 * row
                fg = '#e5eaf1'
                if ch == '!':
                    draw.rounded_rectangle((sx, sy, sx + 19, sy + 40), radius=3, fill=color)
                    fg = '#111925'
                draw.text((sx + 10, sy + 21), ch, font=mono, fill=fg, anchor='mm')
        note = 'Appended' if live['appended'] else 'Overwrote'
        draw.text((left, 235), f'{note} at row {y + 1}, column {x + 1}', fill='#b8c7d9', font=small)
    image.save(dest, lossless=True)


def main(work, out):
    arms = {}
    for arm in ('original', 'release', 'fixed'):
        data = json.loads((work / f'{arm}-home/{arm}.json').read_text())
        data['library_sha256'] = hashlib.sha256((work / arm / 'lib/libghostty-vt.so').read_bytes()).hexdigest()
        arms[arm] = data
    assert [a['version'] for a in arms.values()] == ['1.0.2', '1.1.0', '1.1.0']
    for name in ('vim', 'less'):
        apps = [a['apps'][name] for a in arms.values()]
        assert all(a['text_restored'] and a['physical_before'] == apps[0]['physical_before'] for a in apps)
        assert all(a['frames'] == apps[0]['frames'] for a in apps)
    meta = dict(platform=platform.machine(), python=platform.python_version(),
                vim=subprocess.check_output(['vim', '--version'], text=True).splitlines()[:2],
                less=subprocess.check_output(['less', '--version'], text=True).splitlines()[0],
                patch_sha256=hashlib.sha256(Path(__file__).with_name('saved-cursor.patch').read_bytes()).hexdigest())
    (out / 'results.json').write_text(json.dumps(dict(meta=meta, **arms), indent=2, ensure_ascii=False) + '\n')
    (out / 'images').mkdir()
    illustration(arms, out / 'images/vim.webp')
    fixed = arms['fixed']
    assert fixed['frontier']['appended'] == fixed['frontier']['cursor_match'] == fixed['frontier']['widened'] == 48
    for name, group in fixed['challenges'].items():
        assert group['restored'] == group['cell_ok'] == group['wide_ok'] == 48, (name, group)
        if name == 'blank_gap':
            assert group['failed_widths'] == fixed['boundaries']['primary_gap_text_mismatch']
        else:
            assert group['next_ok'] == 48, (name, group)
    assert fixed['wrapped']['same_text'] and fixed['overflow']['nonempty_suffix']
    assert all(r['appended'] and r['widened'] for r in [fixed['wrapped'], fixed['overflow'], *fixed['apps'].values()])
    print(out / 'results.json')


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))

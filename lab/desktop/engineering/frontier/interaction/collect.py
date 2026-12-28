"""Retain both independent runs. Verify the published frames against the receipt."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

from PIL import Image


def load(root):
    result = json.loads((root / 'results.json').read_text())
    g = result['graphics']
    for arm in ('hardware', 'software'):
        with Image.open(root / 'images' / (arm + '-grid.webp')) as image:
            assert list(image.size) == g['size']
            assert sha256(image.crop(g['region']).tobytes()).hexdigest() == g['sha256']['grid']
    for run in g['runs']:
        for frame in run['captures']:
            assert frame['changed'] == 0 and g['sha256'][frame['view']].startswith(frame['hash'])
        if run['device']:
            assert sum(run['gfx_ns']) > 0
    return result


if __name__ == '__main__':
    if not __debug__:
        sys.exit('assertions required')
    first, second, dest = map(Path, sys.argv[1:])
    assert not first.samefile(second)
    result, replay = load(first), load(second)
    assert result['graphics']['sha256'] == replay['graphics']['sha256']
    result['repeat'] = replay
    dest.mkdir()
    shutil.copytree(first / 'images', dest / 'images')
    (dest / 'results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')

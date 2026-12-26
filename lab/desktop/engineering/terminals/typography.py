"""Offscreen raster facts. The report matches each probe to measured terminal columns."""
import json
import subprocess as sp

from measure import CLUSTERS


def collect():
    lines = sp.check_output(['glyphs', *CLUSTERS.values()], text=True).splitlines()
    records = {}
    for key, line in zip(list(CLUSTERS) * 4, lines, strict=True):
        size, cell, advance, without, missing, family, ink, *numbers = line.split('\t')
        assert int(ink) > 0 and int(cell) > 0 and family
        by_width = {}
        for i, cols in enumerate((1, 2, 4)):
            clip, overlap, fit_ink, fit_clip, fit_overlap, scale = numbers[i*6:(i+1)*6]
            assert int(fit_ink) > 0
            by_width[str(cols)] = dict(clip=int(clip), overlap=int(overlap), fitInk=int(fit_ink),
                                       fitClip=int(fit_clip), fitOverlap=int(fit_overlap), scale=float(scale))
        records.setdefault(size, {})[key] = dict(cell=int(cell), advance=int(advance),
            noFallbackMissing=int(without), missing=int(missing), font=family,
            ink=int(ink), columns=by_width)
    return records


if __name__ == '__main__':
    print(json.dumps(collect()))

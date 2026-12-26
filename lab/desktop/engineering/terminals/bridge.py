"""Compare two *separately built* libghostty-vt adapters, never exchange snapshots."""
import ctypes as c
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from cut import workload
from live import lib, u16, n


def project():
    data = workload()
    results = []
    for stride in (len(data), 1):
        t = lib.vt_open(80, 24, 10000)
        for i in range(0, len(data), stride):
            part = data[i:i+stride]
            lib.ghostty_terminal_vt_write(t, part, len(part))
        for cols, rows in ((80, 24), (40, 8), (80, 24)):
            lib.grid_resize(t, cols, rows)
            x, y, hist = u16(), u16(), n()
            alt = lib.vt_state(t, c.byref(x), c.byref(y), c.byref(hist))
            digest = hashlib.sha256()
            buf = (c.c_uint32 * 64)()
            for row in range(hist.value + rows):
                for col in range(cols):
                    count = lib.vt_text(t, col, row, buf, 64)
                    digest.update(bytes([count]))
                    if count:
                        digest.update(memoryview(buf)[:count])
            results.append([x.value, y.value, alt, hist.value, digest.hexdigest()])
        lib.ghostty_terminal_free(t)
    return results


if __name__ == '__main__':
    if sys.argv[1:]:
        assert sys.argv[1] in Path('/proc/self/maps').read_text()
        print(json.dumps(project()))
    else:
        assert '/opt/lib/libghostty-vt.so.1.1.0' in Path('/proc/self/maps').read_text()
        current = project()
        other = json.loads(subprocess.check_output([sys.executable, __file__, '/tools/compat/libghostty-vt.so.1'],
            env=dict(os.environ, LD_LIBRARY_PATH='/tools/compat:/opt/lib')))
        print(json.dumps(dict(equal=[a == b for a, b in zip(current, other)],
                              histories=[s[3] for s in current], sameCuts=current[:3] == current[3:])))

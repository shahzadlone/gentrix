"""One bounded private raw disk per scenario; serialize runs for the paired timings."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'resumption/receipt'))
from admission import admission
from recovery import cuts, pressure, rollback
from storage import direct, paired


if __name__ == '__main__':
    if not __debug__ or not os.getuid():
        raise SystemExit('run unprivileged with assertions enabled')
    os.umask(0o077)
    out = Path(sys.argv[1]).resolve()
    out.mkdir(mode=0o700)
    q = Path(os.environ['Q'])
    version = sp.check_output([q / 'bin/qemu-system-x86_64', '-version'], text=True,
                              env={'LD_LIBRARY_PATH': str(q / 'lib')}).splitlines()[0]
    data = dict(qemu=version, openssl=sp.check_output(['openssl', 'version'], text=True).split(' (')[0].strip(),
                rust=sp.check_output(['rustc', '-V'], text=True).strip())
    for test in (direct, paired, pressure, admission, cuts, rollback):
        with TemporaryDirectory(dir=out) as scratch:
            data[test.__name__] = test(Path(scratch))
        print(test.__name__, 'passed', flush=True)
    (out / 'results.json').write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')

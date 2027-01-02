"""Opt-in local inference for native session qualification, never a provider substitute."""
import hashlib
import json
from pathlib import Path
import socket
import subprocess as sp
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from runtime import stop


def start_model(desk, directory):
    desk.assertEqual([name for _, name in socket.if_nameindex()], ['lo'])
    base = Path(directory).resolve()
    for path, digest in [('ll/llama-server', '67a1301576e257d73878a8a4a04270d25951866c8de632059a116799a6a008b7'),
                         ('q.gguf', '74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db')]:
        with (base / path).open('rb') as f:
            desk.assertEqual(hashlib.file_digest(f, 'sha256').hexdigest(), digest)
    home = desk.root / 'inference'
    home.mkdir(mode=0o700)
    model = sp.Popen([base / 'll/llama-server', '--model', base / 'q.gguf', '--alias', 'local', '--host', '127.0.0.1',
                      '--port', '8080', '--ctx-size', '12288', '--parallel', '1', '--threads', '4', '--threads-batch',
                      '4', '--seed', '2', '--temp', '0', '--predict', '128', '--no-webui'], cwd=home,
                     env=dict(PATH='/usr/bin', HOME=str(home), LD_LIBRARY_PATH=str(base / 'll')),
                     stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    desk.addCleanup(stop, model)
    end = time.monotonic() + 15
    while True:
        desk.assertIsNone(model.poll())
        desk.assertLess(time.monotonic(), end, 'llama-server did not become ready')
        try:
            with urlopen('http://127.0.0.1:8080/health', timeout=1) as response:
                if json.load(response)['status'] == 'ok':
                    return model
        except HTTPError as error:
            error.close()
            if error.code != 503:
                raise
        except OSError:
            pass
        time.sleep(.1)

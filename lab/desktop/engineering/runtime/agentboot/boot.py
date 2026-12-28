"""One populated ext4 disk, two independent KVM boots; no guest shutdown."""

import json
from pathlib import Path
import subprocess as sp
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cold.boot import ENV, QEMU, boot


def run(mode):
    with boot(mode) as vm:
        packet = vm.receive()
    # cold.boot kills QEMU on context exit and requires SIGKILL. Only now
    # parse the guest observations; the first boot cannot learn the verdict.
    return dict(boot_id=vm.boot_id, kernel=vm.kernel, agent_audit_ms=vm.ready_ms,
                **json.loads(packet))


def main(root, out, cli_sha):
    request = json.loads((root / 'request.json').read_bytes())
    scope = json.loads((root / 'scope.json').read_bytes())
    first = run('reconcile')
    second = run('audit')
    assert first['kernel'] == second['kernel'] and first['boot_id'] != second['boot_id']
    assert first['agent'] == second['agent'] and first['witness'] == second['witness']
    assert first['agent']['scope'] == scope
    assert first['agent']['fingerprint'] == request['fingerprint']
    assert first['backend']['inference_attempts'] == second['backend']['inference_attempts'] == 0
    assert all(request[k] == v for k, v in first['agent']['proposal'].items())
    assert first['witness']['sha256'] == request['sha']
    a, b = first['journal'], second['journal']
    assert a['prior_epoch'] == request['epoch'] and a['epoch'] == b['prior_epoch']
    assert len({a['prior_epoch'], a['epoch'], b['epoch']}) == 3
    assert a['records'] == b['prior_records'] == b['records'] == 2
    assert a['sha'] == b['sha'] == request['sha']
    result = dict(qemu=sp.check_output([QEMU, '--version'], env=ENV, text=True).splitlines()[0],
                  gents_sha256=cli_sha, disk='same ext4 virtio image, cache=none',
                  cut='QEMU SIGKILL after saved reconcile and witness sample; no guest sync or shutdown',
                  recovery=first, reboot=second)
    (out / 'results.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])

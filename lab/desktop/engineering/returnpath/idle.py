"""Shared keeper, no GUI: compare the first operation after an idle with the same busy slot."""

from contextlib import ExitStack
import os
from pathlib import Path
import sys
from time import monotonic, sleep

from fixture import HOSTS, ms, record
from normal import plan
from shells import Shells


def main(root, keeper):
    assert __debug__ and len(HOSTS) == 16
    os.umask(0o077)
    root.mkdir(mode=0o700)
    with ExitStack() as scope:
        owner = Shells.start(root / 'owner', keeper, len(HOSTS), root)
        scope.callback(owner.request, 'stop')
        out = scope.enter_context((root / 'samples.jsonl').open('x'))
        identity = {}
        for i, name in enumerate(HOSTS):
            owner.request('resize', i, 68, 16)
            owner.request('send', i, data=f'export LABEL={name}; counter=0; echo $LABEL:$$\r'.encode())
            initial = owner.wait_for(i, name + ':')
            identity[i] = next(s.strip() for s in initial.splitlines() if s.strip().startswith(name + ':'))
        previous = monotonic()
        for epoch in range(64):
            shift = epoch % 16
            # Two matched crossovers, reversing rest order for each slot.
            idle = (epoch // 16 in (0, 3)) != bool(shift % 2)
            if idle:
                sleep(1)
            for pos in range(len(HOSTS)):
                host = plan(shift, pos)['host']
                i = HOSTS.index(host)
                gap = ms(previous)
                marker = f'{identity[i]}:{epoch + 1}\n'
                prompt = marker + 'lab $\n'
                start = monotonic()
                owner.request('send', i, data=b'((counter+=1)); echo $LABEL:$$:$counter\r')
                before = owner.wait_for(i, marker)
                first_ms = ms(start)
                owner.request('park', i)
                owner.request('resume', i)
                after = owner.request('capture', i)
                ready = owner.wait_for(i, prompt)
                owner.request('park', i)
                owner.request('resume', i)
                checked = owner.request('capture', i)
                previous = monotonic()
                record(out, dict(host=host, epoch=epoch, slot=pos + 1, idle=idle,
                                 gap_ms=gap, result_ms=first_ms, early=prompt not in before,
                                 changed=before != after, ready_changed=ready != checked,
                                 once=checked.count(marker) == 1,
                                 only_prompt=all(s.rstrip('\n') in (ready.rstrip('\n'),
                                     ready.rstrip('\n').removesuffix('\nlab $'))
                                     for s in (before, after))))


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))

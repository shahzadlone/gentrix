"""Use the packaged CLI's offline validator and its real uninitialized-home boundary."""

import json
import os
import shlex
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from run import Desk, wait_for


@contextmanager
def terminal(log):
    with TemporaryDirectory(dir=os.environ['HOME']) as path:
        work = Path(path)
        (work / 'bin').mkdir()
        binary = shlex.quote(str(Path(os.environ['GUEST_RUNTIME']) / 'gents'))
        # The only readable project is the synthetic manifest. Every command
        # gets a new empty tmpfs home, no inherited environment and no network.
        sandbox = f'''bwrap --unshare-all --die-with-parent --clearenv --setenv HOME /tmp \
--setenv PATH /usr/bin --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 \
--dev /dev --proc /proc --tmpfs /tmp --ro-bind {binary} /gents \
--ro-bind "$HOME/config" /config --chdir /tmp /gents'''
        for name, args in [('check', 'config validate --root /config'),
                           ('list', 'sessions list --output json'), ('version', 'runtime version')]:
            script = work / 'bin' / name
            # Keep the actual diagnostic and scope visible on a twelve-row PTY.
            command = f'{sandbox} {args}'
            if name == 'check':
                command += """ | jq '{status, validation_scope, errors:[.errors[] | split(",")[0]]}'"""
            script.write_text(f'#!/bin/bash\nset -o pipefail\n{command}\necho exit=$?\n')
            script.chmod(0o700)
        (work / 'config').mkdir()
        desk = Desk(work, None, log)
        try:
            wait_for(lambda: all('gentrix $' in s for s in desk.output), 'shell prompts')
            desk.write(0, 'version\r')
            wait_for(lambda: 'gents 1.0.0-rc8 (56699e38' in desk.output[0] and 'exit=0' in desk.output[0], 'Gents CLI release')
            yield desk
        finally:
            desk.close()


def manifest(desk, invalid):
    tools = {'tools_id':'local', 'host':{'files':{'mode':'ReadOnly'},
             'bash':{'mode':'ReadOnly', 'network_mode':'disabled'}}}
    if invalid:
        tools['enable_bash'] = True  # retired top-level option; exercise an actual diagnostic
    config = {'node':{'node_did':'did:key:zguest', 'enabled':True}, 'tools':[tools],
              'contexts':[{'context_id':'note', 'system_prompt':'Review trail notes.', 'tools_id':'local'}]}
    (desk.work / 'config/pack_config.json').write_text(json.dumps(config))

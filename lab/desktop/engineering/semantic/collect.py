"""Publish fixture matches and counts, never raw speech, identifiers or session paths."""
import json
import math
import re
from pathlib import Path
import sys

HOSTS = 'egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron'.split()


def validate(sample):
    if isinstance(sample, dict):
        for key, value in sample.items():
            assert key.replace('_', '').isalpha()
            validate(value)
    elif isinstance(sample, list):
        for item in sample:
            validate(item)
    else:
        assert isinstance(sample, (int, float)) and math.isfinite(sample)


def diagnostics(folder, host, row):
    # Only fixed fixture matches leave this function. A label itself earns no credit.
    log = (folder / f'{host}.reader').read_text()
    row['failed_key_grab'] = 'AT-SPI returned grab id 0 for BINDING: KP_Up ' in log
    speech = re.findall(r"(?m)^[0-9:.]+ - SPEECH OUTPUT: '([^']*)'", log)
    results = [i for i, item in enumerate(speech) if item == 'Shell result read only text']
    direct = (folder / f'{host}.log').read_text()
    for i, (phase, target, stem) in enumerate((('before', 'cedar好42x', 'cedar'), ('after', 'brook你63y', 'brook'))):
        sample = row['assisted'][phase]
        first = speech[results[i] + 1:results[i] + 2] if len(results) == 2 else []
        sample['lead_full'] = first == [target]
        sample['lead_partial'] = first == [target[:-1]]
        sample['commit_mentioned'] = 'echo ' + target[:-3] in speech
        row['direct'][phase]['inserted'] = f'direct lab $ mis{stem}t lab $ ' in direct


def trace_reader(folder, host):
    path = folder / f'{host}.trace'
    if not path.exists():
        return {}
    trace = path.read_text()
    parts = trace.split('AXText: Line at offset ')[1:]
    if len(parts) != 3 or not all('_generate_text_line:' in part for part in parts):
        return {}
    ascii_line, mixed, view = parts
    return dict(
        mixed_full="'cedar好42x' (0 - 9)" in mixed,
        queries=[int(x) for x in re.findall(r' at offset ([0-9]+):', mixed)],
        runs=[[int(a), int(b)] for a, b in re.findall(r'}, ([0-9]+), ([0-9]+)\]', mixed)],
        shorter="(0 - 8): 'cedar好42'" in mixed and '_generate_text_line: [cedar好42,' in mixed,
        ascii_full="(0 - 9): 'cedarA42x'" in ascii_line,
        view_full="(0 - 9): 'cedar好42x'" in view,
    )


def failed_at(path):
    diagnostic = path.read_text()
    for match, reason in (
        ('TimeoutError: managed workspace', 'managed geometry'),
        ('TimeoutError: pane 1 did not present expected text', 'peer marker'),
        ('assert self.focused()', 'entry focus'),
        ('TimeoutError: entry X focus', 'entry focus'),
        ('TimeoutError: first host key', 'first host key'),
        ('TimeoutError: manual click', 'return click'),
        ('TimeoutError: shell result', 'shell output'),
        ('org.freedesktop.DBus.Error.InvalidArgs', 'AT-SPI argument type'),
        ("assert desk.owner.request('send'", 'receipt parser'),
    ):
        if match in diagnostic:
            return reason
    return 'other'


def collect(destination, *folders):
    if not __debug__:
        raise RuntimeError('assertions required')
    complete, preview, repeats, failures, pilots = {}, {}, {}, [], []
    arm = 'original'
    for batch, folder in enumerate(folders, 1):
        if folder in ('--preview', '--traces', '--pilots'):
            arm = folder[2:]
            continue
        records = Path(folder) / 'records'
        samples = {item.stem for item in records.iterdir()}
        assert samples and samples <= set(HOSTS)
        for host in sorted(samples):
            path = records / f'{host}.json'
            row = {}
            if path.exists():
                row = json.loads(path.read_text())
                assert row.pop('name') == host
                validate(row)
            failed = path.with_suffix('.failed')
            if failed.exists():
                reason = failed_at(Path(folder) / f'{host}.log')
                (pilots if arm == 'pilots' else failures).append(dict(
                    batch=batch, host=host, exit=int(failed.read_text()), reason=reason, partial=row,
                    arm='preview' if 'preview' in row else 'original',
                ))
            elif arm in ('preview', 'traces'):
                records_by_host = repeats if arm == 'traces' else preview
                assert host not in records_by_host and 'stable' in row['preview']
                sample = records_by_host[host] = row['preview']
                sample['trace'] = trace_reader(Path(folder), host)
                sample['reported_first'] = "read next ['好']" in (Path(folder) / f'{host}.log').read_text()
                validate(sample)
            else:
                assert arm == 'original' and host not in complete
                diagnostics(Path(folder), host, row)
                validate(row)
                for phase in ('before', 'after'):
                    assert 'empty' in row['direct'][phase] and 'stable' in row['assisted'][phase]
                complete[host] = row
    for key, records in [('original', complete), ('preview', preview)]:
        assert set(HOSTS) == records.keys() | {f['host'] for f in failures if f['arm'] == key}
    data = dict(hosts={name: complete.get(name) for name in HOSTS},
                preview={name: preview.get(name) for name in HOSTS},
                trace_repeats=repeats, failures=failures, pilot_failures=pilots)
    Path(destination).write_text(json.dumps(data, indent=2) + '\n')


if __name__ == '__main__':
    collect(*sys.argv[1:])

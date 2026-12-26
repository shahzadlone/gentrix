"""Aggregate fixed outcomes only. Do not ingest speech, terminal text or seat logs."""
import json
from pathlib import Path
import sys

HOSTS = 'egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron'.split()
LABELS = set('open switch queue interrupt fresh close done pane parked closed focus revoked written occupied different TimeoutError AssertionError'.split()) | {'not ready'}


def validate(value):
    if isinstance(value, dict):
        for key, item in value.items():
            assert key.replace('_', '').isalpha()
            validate(item)
    elif not isinstance(value, (int, float)):
        assert value in LABELS, value


def collect(out, *batches):
    results = {name: {} for name in HOSTS}
    seen = set()
    stay = False
    for batch in batches:
        if batch == '--stay':
            stay = True
            continue
        records = Path(batch) / 'records'
        for name in {f.stem for f in records.iterdir()}:
            assert name in HOSTS and (name, stay) not in seen
            seen.add((name, stay))
            source = records / (name + '.json')
            row = json.loads(source.read_text()) if source.exists() else {}
            failed = source.with_suffix('.failed')
            if failed.exists():
                row['stay_exit' if stay else 'exit'] = int(failed.read_text())
            else:
                assert set(row) == ({'stay'} if stay else {'direct', 'snapshot', 'guarded'})
            validate(row)
            results[name].update(row)
    assert len(seen) == 2 * len(HOSTS)
    lines = [f'  \"{name}\": ' + json.dumps(row, allow_nan=False, separators=(',', ':'))
             for name, row in results.items()]
    Path(out).write_text('{\n' + ',\n'.join(lines) + '\n}\n')


if __name__ == '__main__':
    collect(*sys.argv[1:])

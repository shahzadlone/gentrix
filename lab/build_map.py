"""Rebuild the offline feature explorer from the human-edited planning documents."""
import argparse
import csv
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / 'design'
OUTPUT = DESIGN / 'feature-data.js'


def rows(path, pattern):
    for line in path.read_text(encoding='utf-8').splitlines():
        if re.match(pattern, line):
            yield [cell.strip() for cell in line.strip('|').split('|')]


def unique(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError(f'Duplicate ID {key}')
        result[key] = value
    return result


def source_ids(ranges):
    for token in ranges.split():
        start, _, end = token.partition('–')
        first, last = int(start[1:]), int((end or start)[1:])
        if (end and end[0] != start[0]) or first > last:
            raise ValueError(f'Invalid source range: {token}')
        for number in range(first, last + 1):
            yield f'{start[0]}{number:02}'


def build():
    master = list(rows(ROOT / 'FEATURES.md', r'^\| [A-GK]\d\d ·'))
    requirements = unique((key.split()[0], [key.split()[-1], text]) for key, text, _ in master)
    crosswalk = {key.split()[0]: set(source_ids(refs)) for key, _, refs in master
                 if not key.startswith('K')}
    cases = unique((key, [setup, expected]) for key, setup, expected in
                   rows(ROOT / 'PLAN.md', r'^\| [TAWRP]\d\d '))
    stages = unique((key[0], key.split(' · ')[1]) for key, _, _ in
                    rows(ROOT / 'PLAN.md', r'^\| \d · '))
    groups = {}
    for key, stage, name, surface, flow, dependencies, tests in rows(
            DESIGN / 'landing.md', r'^\| [A-GK]\d\d '):
        if key in groups or stage not in stages or not all((name, surface, flow, tests)):
            raise ValueError(f'Invalid landing: {key}')
        if set(tests.split()) - cases.keys():
            raise ValueError(f'Unknown scenario on {key}')
        tier, scope = requirements[key]
        groups[key] = dict(stage=stage, name=name, surface=surface, flow=flow,
                           requires=[] if dependencies == '—' else dependencies.split(),
                           cases=tests.split(), tier=tier, scope=scope)
    if groups.keys() != requirements.keys():
        raise ValueError(f'Unmatched groups: {groups.keys() ^ requirements.keys()}')
    done = set()

    def visit(key, path):
        if key in path:
            raise ValueError(f'Dependency cycle: {path + [key]}')
        if key in done:
            return
        for dep in groups[key]['requires']:
            if int(groups[dep]['stage']) > int(groups[key]['stage']):
                raise ValueError(f'{key} depends on later {dep}')
            visit(dep, path + [key])
        done.add(key)

    for key in groups:
        visit(key, [])
    decisions = {}
    for source in sorted((DESIGN / 'decisions').glob('*.json')):
        data = json.loads(source.read_text(encoding='utf-8'), object_pairs_hook=unique)
        for key, (choice, surface, behavior) in data.items():
            if (key in decisions or choice not in {'Include', 'Adapt', 'Gate', 'Avoid'}
                    or not surface.strip() or not behavior.strip()):
                raise ValueError(f'Invalid decision: {key}')
            decisions[key] = dict(choice=choice, surface=surface, behavior=behavior, source=source.stem)
    covered = set()
    evidence = {}
    for source in {d['source'] for d in decisions.values()}:
        path = f'research/{source}.md'
        for number, line in enumerate((ROOT / path).read_text(encoding='utf-8').splitlines(), 1):
            match = re.match(r'^\| ([HTOR]\d+) \|', line)
            if match:
                code = match[1]
                if code in evidence:
                    raise ValueError(f'Duplicate dossier row: {code}')
                evidence[code] = f'{path}:{number}'
    with (ROOT / 'inventory.csv').open(encoding='utf-8', newline='') as fp:
        for row in csv.DictReader(fp):
            item = decisions[row['source_id']]
            parents = row['master_ids'].split()
            if (not parents or set(parents) - groups.keys() or 'groups' in item
                    or item['source'] != row['dossier']):
                raise ValueError(f"Bad source mapping: {row['source_id']}")
            code = row['source_id']
            refs = row['references'].split()
            if (evidence.pop(code, None) != row['source_row'] or not row['detail_and_limits']
                    or not refs or not all(url.startswith('https://') for url in refs)):
                raise ValueError(f'Check dossier location or evidence for {code}')
            for parent in parents:
                if code not in crosswalk.get(parent, ()):
                    raise ValueError(f'Add {code} to {parent} in FEATURES.md or correct inventory.csv')
                crosswalk[parent].remove(code)
            covered.update(parents)
            item.update(groups=parents, name=row['capability'], detail=row['detail_and_limits'], refs=refs)
    if evidence or any(crosswalk.values()):
        remaining = {key: sorted(ids) for key, ids in crosswalk.items() if ids}
        raise ValueError(f'Unmapped dossier rows: {list(evidence)}; unmatched master IDs: {remaining}')
    if any('groups' not in item for item in decisions.values()):
        raise ValueError('Orphan decision')
    if covered != {key for key in groups if not key.startswith('K')}:
        raise ValueError('Missing research for a non-original group')
    return dict(groups=groups, stages=stages, cases=cases, decisions=decisions)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='report stale or invalid data without writing')
    args = parser.parse_args()
    catalog = build()
    js = '// Generated by lab/build_map.py. Edit landing.md and decisions/*.json instead.\nconst plan = ' + json.dumps(
        catalog, ensure_ascii=False, separators=(',', ':')) + ';\n'
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding='utf-8') != js:
            raise SystemExit('Feature map is stale: run python3 lab/build_map.py')
    else:
        OUTPUT.write_text(js, encoding='utf-8')
    print(', '.join(f'{len(items)} {kind}' for kind, items in catalog.items()))

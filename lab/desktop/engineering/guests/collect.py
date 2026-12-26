"""Publish only timings, counters and versions from complete paired runs."""

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LENGTHS = {'show_ms':3, 'gents_ms':6, 'route_ms':2, 'coop_ms':4, 'browser_ms':8,
           'park_ms':2, 'recover_ms':2, 'navigate_ms':4}
SCALARS = ['invalid_ms','valid_ms','list_ms','review_ms','worst_mae','frames','wire_bytes','total_ms','stale']


def collect(gpu, xvfb, control):
    names = [a['id'] for a in json.loads((HERE.parents[1]/'wide/platforms.json').read_text())[:15]]
    runs = {}
    for path, folders in (('gpu',gpu),('xvfb',xvfb)):
        rows = runs[path] = {}
        for directory in folders:
            raw = json.loads((directory/'results.json').read_text())
            for name,row in raw.items():
                if row['stage']!='pass':
                    raise ValueError(f'incomplete {path}/{name}: {row["stage"]}')
                if name in rows or name not in names:
                    raise ValueError(f'unexpected client {name}')
                item = rows[name] = {k:row[k] for k in SCALARS}
                for key,length in LENGTHS.items():
                    values = row[key]
                    if len(values)!=length:
                        raise ValueError(f'unexpected sample count: {path}/{name}/{key}')
                    item[key] = values
                pointer = row['pointer']
                item['changed_px'] = row['changed_px']
                if len(item['changed_px']) != 25 + int(pointer is not None):
                    raise ValueError('missing changed-pixel observations')
                for value in item.values():
                    for v in value if isinstance(value,list) else [value]:
                        if type(v) not in (int,float) or not 0<=v<1e12:
                            raise ValueError('expected numeric observation')
                item['tiny'] = row['tiny'] is True
                item['pointer'] = None if pointer is None else {'error':int(pointer['error']),'ms':float(pointer['ms'])}
                item['crash_ms'] = {k:float(row['crash_ms'][k]) for k in ('gents','coop','gold')}
                item['electron'] = '.'.join(str(int(s)) for s in row['electron'].split('.'))
        if set(rows)!=set(names):
            raise ValueError(f'missing {set(names)-set(rows)}')
    if control:
        arm = json.loads((control/'results.json').read_text())['floem']
        if arm.get('tiny') or arm['stage'] not in ('Gents + Pi','Pi route','CLI','cooperative','browser','pointer','pass'):
            raise ValueError('expected a default-renderer Floem control')
        runs['default_floem_gl'] = {'stage':arm['stage'], 'total_ms':float(arm['total_ms']),
                                    'changed_px':[int(v) for v in arm.get('changed_px',[])]}
    return runs


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control',type=Path)
    for path in ('gpu','xvfb'):
        parser.add_argument('--'+path,type=Path,nargs='+',required=True)
    runs=collect(**vars(parser.parse_args()))
    (HERE/'results.json').write_text(json.dumps(runs,separators=(',',':'),allow_nan=False)+'\n')

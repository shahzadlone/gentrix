"""Merge the two rings; keep incomplete attempts and calibration runs out of the medians."""

import argparse
import json
from pathlib import Path

ORDER = 'egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron'.split()
PHASES = {'prepare', 'open', 'four guests', 'renderer loss', 'fresh survivor', 'presenter loss',
          'authority gap', 'replacement', 'restored profiles', 'submit', 'teardown', 'complete'}
NUMBERS = {'frames', 'max_error', 'other_edit_ms', 'renderer_ms', 'edit_overlap_ms', 'renderer_rows',
           'renderer_to_review_ms', 'pi_delta_px', 'parked_ms', 'parked_rows', 'resume_ms',
           'presenter_rows', 'prompt_delta_px', 'profiles_ms', 'rows', 'job_ms'}
SERIES = {'edit_px', 'profiles_delta_px', 'controls_ms'}


def numeric(value):
    return type(value) in (float, int) and 0 <= value < 1e10


def collect(directory, order, bracket=False):
    payload = json.loads((directory / 'results.json').read_text())
    expected = set(zip(order, order[1:] + order[:1]))
    selected = {'runs': [], 'failures': []}
    for category in selected:
        for row in payload[category]:
            expected.remove((row['from'], row['to']))
            if row['phase'] not in PHASES:
                raise ValueError('unknown checkpoint')
            clean = {key: row[key] for key in ('from', 'to', 'phase')}
            if category == 'failures':
                if not row['error'].isidentifier() or row['phase'] == 'complete':
                    raise ValueError('bad failure record')
                clean['error'] = row['error']
            elif (row['phase'] != 'complete' or not NUMBERS <= row.keys() or
                  len(row['edit_px']) != (11 if bracket else 9) or
                  len(row['profiles_delta_px']) != 2 or
                  len(row.get('controls_ms', [])) != (2 if bracket else 0) or
                  not isinstance(row['edit_before_reply'], bool)):
                raise ValueError('incomplete mixed-load result')
            for key in NUMBERS & row.keys():
                if not numeric(row[key]):
                    raise ValueError(key)
                clean[key] = row[key]
            for key in SERIES & row.keys():
                if not isinstance(row[key], list) or not all(map(numeric, row[key])):
                    raise ValueError(key)
                clean[key] = row[key]
            if 'edit_before_reply' in row:
                clean['edit_before_reply'] = bool(row['edit_before_reply'])
            selected[category].append(clean)
    if expected:
        raise ValueError('missing handoffs')
    return selected


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('forward', type=Path)
    parser.add_argument('reverse', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--pilot', type=Path, help='optional original two-client startup calibration')
    args = parser.parse_args()
    data = {'forward': collect(args.forward, ORDER),
            'reverse': collect(args.reverse, ORDER[::-1], bracket=True)}
    if args.pilot:
        data['pilot'] = collect(args.pilot, ['qt', 'egui'])
    args.out.write_text(json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + '\n')

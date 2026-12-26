"""Capture controller saves with real keeper pairs; never replicate a path, capability or shell text."""

import json
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

ENGINEERING = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINEERING / 'workspace'))
from session import Session

NAMES = 'egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron'.split()


class Recorder(Session):
    def __init__(self, name, root, keeper, project=None):
        self.name = self.actor = name
        self.action = 'create'
        self.saves = []
        super().__init__(root, keeper, project)

    def save(self):
        super().save()
        raw, = self.db.execute('SELECT data FROM view WHERE id=1').fetchone()
        value = json.loads(raw)
        assert value.pop('epoch') == self.shells.epoch and value.pop('project') == str(self.project)
        value.update(owner='owner:' + self.name, project='project:' + self.name)
        self.saves.append((self.actor, self.action, value))

    def press(self, action, event):
        self.action = action
        self.input(event)

    def drag_to(self, x, y, target):
        self.press('swap' if y < 159 else 'resize', f'click {x} {y}')
        assert self.drag == self.action
        self.motion(target, y, True)
        self.motion(target, y, False)

    def split(self, width):
        self.drag_to(264 + self.width, 400, 264 + width)
        assert self.width == width
        return self.saves[-1][2]


def record(root, keeper, idx, predecessors):
    name = NAMES[idx]
    folder = root / name
    folder.mkdir(mode=0o700)
    project = folder / 'project'
    project.mkdir()
    m = Recorder(name, folder, keeper, project)
    owner = m.shells
    try:
        with closing(m):
            m.press('inbox', 'click 219 380')
            m.split(585 + idx * 4)
            m.drag_to(315, 133, 1138)
            assert m.slots == [1, 0] and m.active == 0 and m.inbox
            draft = f'echo restore-{name}'
            m.input('text ' + draft)
            owner.wait_for(0, draft)
            m.press('park', 'f8')
            assert m.parked
            m.press('resume', 'f9')
            assert not m.parked and draft in m.lines[0]
            m.input('enter')
            owner.wait_for(0, f'\nrestore-{name}\n')
            # Replay the actual incoming host order, adding a theme and selection
            # transaction for each handoff. This is not a second GUI run.
            for source in predecessors:
                m.actor = source
                m.press('theme', 'click 128 799')
                pane = (NAMES.index(source) + idx) % 2
                m.press('focus', f'click {350 if pane else 1160} 400')
                assert m.active == pane
            history = m.saves.copy()
            base = m.db.execute('SELECT data FROM view WHERE id=1').fetchone()
            # Two independent editors start from the very same saved view.
            for _ in range(1 + idx % 2):
                m.press('theme', 'click 128 799')
            left = m.split(385 + 3 * idx)
            with m.db:
                m.db.execute('UPDATE view SET data=? WHERE id=1', base)
        with closing(Recorder(name, folder, keeper)) as other:
            assert other.shells.epoch == owner.epoch and other.inbox
            other.press('inbox', 'click 177 381')
            right = other.split(700 - 2 * idx)
            for _ in range(1 + idx % 2):
                other.press('theme', 'click 128 799')
            choice = other.split(465 + 3 * idx)
            original = history[-1][2]
            assert left == {**original, 'width': left['width'], 'theme': choice['theme']}
            assert right == {**original, 'width': right['width'], 'inbox': False}
            assert choice == {**original, 'inbox': False, 'theme': left['theme'], 'width': choice['width']}
            assert choice['theme'] != original['theme']
            return history, (left, right, choice)
    finally:
        owner.request('stop')


def capture(root, keeper):
    raw = (ENGINEERING / 'workspace' / 'relay.json').read_bytes()
    relay = json.loads(raw)['gpu']
    incoming = defaultdict(list)
    for prior, step in zip(relay, relay[1:]):
        assert prior['to'] == step['from']
        incoming[step['to']].append(prior['to'])
    assert set(incoming) == set(NAMES) and all(sorted(order) == sorted(NAMES) for order in incoming.values())
    base, proposals, tips = [], [], []
    for space, name in enumerate(NAMES):
        history, variants = record(root, keeper, space, incoming[name])
        parent = 0
        for actor, action, layout in history:
            op = len(base) + 1
            base.append([op, space, parent, 0, actor, action, layout])
            parent = op
        tips.append(parent)
        proposals.append(variants)
    # Coalesce each offline gesture group to its final proposal. Both parents
    # remain addressable by receipt after the explicit merge.
    result = {'base': base}
    for branch, key in enumerate(('left', 'right', 'decision')):
        edits = []
        for space, layouts in enumerate(proposals):
            if key == 'decision':
                prior, other = (result[side][space][0] for side in ('left', 'right'))
            else:
                prior, other = tips[space], 0
            op = len(base) + branch * len(NAMES) + space + 1
            edits.append([op, space, prior, other, NAMES[space], key, layouts[branch]])
        result[key] = edits
    return result, relay

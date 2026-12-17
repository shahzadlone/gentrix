"""Finite design counterexamples. No network, provider or database is simulated."""
from itertools import permutations


def decisions(actions, conditional):
    # A response and a second device's decline observed the same revision.
    # 'retry' repeats the first operation after loss of the acknowledgement.
    receipts = {}
    accepted = []
    current = 4
    for action in actions:
        if action == 'replace':
            current = 5
            continue
        key = 'desktop' if action == 'retry' else action
        if key in receipts:
            continue
        if conditional and current != 4:
            receipts[key] = 'stale'
        else:
            accepted.append((key, current))
            receipts[key] = 'accepted'
            current += 1
    return accepted


def decision_races():
    def safe(result):
        return len(result) <= 1 and all(revision == 4 for _, revision in result)

    cases = [seq for seq in permutations(('desktop', 'phone', 'retry', 'replace'))
             if seq.index('desktop') < seq.index('retry')]
    unsafe = sum(not safe(decisions(seq, False)) for seq in cases)
    if not unsafe:
        raise AssertionError('missing counterexample to dedupe by operation ID alone')
    for seq in cases:
        result = decisions(seq, True)
        expected = [] if seq[0] == 'replace' else [(seq[0], 4)]
        if result != expected:
            raise AssertionError((seq, result, expected))
    print(f'Decisions: {len(cases)} orderings, {unsafe} unsafe with ID-only dedupe, 0 with serialized revision check')


def join(snapshot_end, chunks):
    # The emulator already owns the prefix. Require continuity, including a
    # first chunk that starts before the snapshot and extends beyond it.
    cursor = snapshot_end
    for start, chunk in chunks:
        if start > cursor:
            raise ValueError('gap: require new snapshot')
        if start + len(chunk) <= cursor:
            continue
        yield chunk[cursor - start:]
        cursor = start + len(chunk)


def replay_boundaries():
    data = 'a界e\u0301\x1b[6n\x1b[?1049hOK\x1b[?1049l\r\n'.encode()
    cases = 0
    for cut in range(len(data) + 1):
        for split in range(len(data) + 1):
            chunks = [(0, data[:split]), (split, data[split:])]
            # Duplicate delivery spanning either side of a cut.
            actual = data[:cut] + b''.join(join(cut, chunks + chunks))
            if actual != data:
                raise AssertionError((cut, split, actual))
            cases += 1
    try:
        list(join(2, [(3, data[3:])]))
    except ValueError as exc:
        if 'gap' not in str(exc):
            raise
    else:
        raise AssertionError('silently skipped a byte')
    print(f'Replay: {cases} cut/split pairs, byte-identical with duplicates; missing byte rejected')


if __name__ == '__main__':
    decision_races()
    replay_boundaries()

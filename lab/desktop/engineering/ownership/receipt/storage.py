"""Direct native controls use their own disposable disks; not the admission protocol."""
from appliance import appliance


def summary(rows):
    return dict(count=len(rows), references=len({r['reference'] for r in rows}),
                revisions=[r['revision'] for r in rows])


def direct(root):
    trials = []
    for index in range(3):
        disk = root / str(index)
        disk.mkdir()
        trials.append(_overlap(disk))
    return trials


def _overlap(root):
    with appliance(root, 'direct') as vm:
        trials = {}
        for case in ('same', 'restamped', 'changed', 'distinct'):
            result = vm.ask('direct', case=case, write=True)
            outcomes = result['outcomes']
            assert [r['observed'] for r in outcomes] == [0, 0]
            rows = result['rows']
            assert len(rows) == sum(r['result'] == 'committed' for r in outcomes) == 1
            winner = next(i for i, r in enumerate(outcomes) if r['result'] == 'committed')
            assert rows[0]['body'] == ('y' if case == 'changed' and winner else 'x') * 640
            assert int(rows[0]['reference'], 16) == int(case == 'distinct' and winner)
            assert rows[0]['stamp'] == 1_800_000_000_000 + int(case == 'restamped' and winner)
            # Keep only a stable, non-identifying native error description.
            assert outcomes[1-winner]['error'].endswith('transaction conflict. Please retry')
            outcomes[1-winner]['error'] = 'transaction conflict. Please retry'
            trials[case] = dict(outcomes=outcomes, before_retry=summary(rows), live=rows, loser=1-winner)
        vm.stop()
        vm.start()
        for case, data in trials.items():
            assert vm.ask('direct', case=case)['rows'] == data.pop('live')
            retry = vm.ask('direct', case=case, retry=data.pop('loser'))
            data['retry_committed'] = retry['committed']
            data['live'] = retry['rows']
        vm.stop()
        vm.start()
        for case, data in trials.items():
            rows = vm.ask('direct', case=case)['rows']
            assert sorted(rows, key=lambda r: r['_docID']) == sorted(data.pop('live'), key=lambda r: r['_docID'])
            assert all(r['base'] == 0 and r['revision'] == 1 for r in rows)
            assert len({r['_docID'] for r in rows}) == len(rows)
            assert len({r['reference'] for r in rows}) == (2 if case == 'distinct' else 1)
            if case == 'same':
                assert len(rows) == 1 and not data['retry_committed']
            else:
                assert data['retry_committed'] and len(rows) == 2
                if case == 'changed':
                    assert {r['body'] for r in rows} == {'x' * 640, 'y' * 640}
                if case == 'restamped':
                    assert all(r['body'] == 'x' * 640 for r in rows)
                    assert {r['stamp'] for r in rows} == {1_800_000_000_000, 1_800_000_000_001}
            data['after_retry'] = summary(rows)
        return dict(cases=trials, boot_ms=vm.boots)


def paired(root):
    with appliance(root, 'paired') as vm:
        live = vm.ask('paired', write=True)
        assert len(live['samples']) == 32
        vm.stop()
        vm.start()
        cold = vm.ask('paired', write=False)
        assert cold['list_count'] == live['list_count'] == cold['docs_count'] == live['docs_count'] == 32
        return dict(samples=live['samples'], cold_list=cold['list_count'],
                    cold_docs=cold['docs_count'], boot_ms=vm.boots)

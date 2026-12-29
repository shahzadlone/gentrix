def chapter(data, table, figure, bullets):
    jobs, order = data['jobs'], data['order']
    begin, end = data['samples'][0], data['samples'][-1]
    cap, stop = data['capacity'], jobs['B1']
    witness = jobs['B2']['witness']
    completed = sum(jobs[key]['state'] == 'completed' for key in order)
    lag = stop['vacant'] - stop['terminal']
    observation = (
        f"The same model task was still visible at least {stop['last_active'] - stop['terminal']:.0f} ms "
        'after that reply.' if 'last_active' in stop else
        'The first poll after that reply already found the model task absent.'
    )
    body = (
        '<p>Can a busy space fill every seat, and does Stop really free one? '
        'An external Python dispatcher fed three distinct agent and session pairs on <strong>one '
        'Gents rc8 server</strong>. They shared one inference profile and one two-slot llama.cpp '
        'server. The dispatcher rotated among eligible spaces, kept FIFO order within each and '
        f"allowed one running turn per space, {cap['running']} overall. It admitted up to "
        f"{cap['waiting']} waiting turns, at most {cap['per_space']} from any one space.</p>"
        '<h3>Make the busiest space wait</h3>'
        '<p>A and B held both permits. A filled its own waiting allowance; A5 was refused. '
        'B2 and C1 filled the remaining places. C2 was refused until A withdrew A3. '
        'C could cancel neither A3 nor B1. When B stopped B1, the late arrival C1 went first, '
        'ahead of the older B2. A3 never reached Gents. Replaying the B1 job ID was refused.</p>'
        + figure('engineering/runtime/campaign/' + data['shots'][0][0] + '.webp', data['shots'][0][1])
        + '<h3>Distinguish a stopped turn from a free model slot</h3>'
        '<p>Explicit session titles avoided background title generation. We observed A1 alone, '
        'then admitted B1 and sampled llama.cpp’s local slots. The same two task IDs were active '
        f"across a {data['overlap_ms']:.0f} ms inner interval (first response to last poll start). "
        f"A’s decoded token count rose from {begin['A']['decoded']} to {end['A']['decoded']}; "
        f"B’s processed prompt tokens rose from {begin['B']['prompt']} to {end['B']['prompt']}. "
        'That is overlapping work, not a claim that both decoded at once.</p>'
        f"<p>The native <code>request interrupt --wait</code> returned <code>{stop['cause']}</code> "
        f"in {stop['terminal'] - stop['cancel']:.0f} ms. {observation} "
        f"We first observed it absent {lag:.0f} ms after the CLI reply. These timings include "
        'polling and a streaming proxy that can notice a closed client only when forwarding '
        'more data. They do not isolate Gents latency. B1 had no terminal message, tool call or observed '
        'workspace change. Only then did the dispatcher reuse its permit.</p>'
        + table(['Turn', 'Queue wait (ms)', 'Permit held (ms)', 'Checked outcome'], [
            [key, f"{jobs[key]['start'] - jobs[key]['enqueued']:.0f}",
             f"{jobs[key]['end'] - jobs[key]['start']:.0f}",
             {'A1': 'Counted 1–30', 'B1': 'Interrupted', 'B2': 'Approved write'}.get(key, jobs[key].get('reply'))]
            for key in order
        ])
        + f'<p>{completed} of {len(order)} dispatched turns completed. Each reply matched its '
        'request, agent and session. B2 asked for the same write as B1, with a fresh request ID. '
        'The harness checked its native tool trace and approval binding before granting it once. '
        f"The tool receipt and file digest matched: {witness['bytes']} bytes, <code>maple</code>. "
        f"The workspace watch saw {' → '.join(witness['events'])}.</p>"
        '<p><strong>Decision:</strong> Keep the per-space queue limit and verify slot release '
        'before promising capacity. This is a finite burst, not a starvation bound or a test of '
        'Gents’ internal fairness. One disposable requester shared a tool root; space labels are '
        'not account authentication. The proxy disabled tools for text turns and narrowed write '
        'decoding to one path and two words. It forwarded real local model output. The exercise '
        'does not test interruption after tool execution or the desktop approval service.</p>'
    )
    return ('Dispatch', 'Who gets the next turn?',
            'One shared scheduler let a third space start next when a running write request was interrupted.', body)

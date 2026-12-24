"""Optimized presenters only: repeat the same bounded frame, with no browser or PTY."""

from time import monotonic, sleep

from measure import cpu_sample
from presenter import presenter
from soak import viewport
from trial import elapsed, until


def trial(screen, app, turn, sample, usage):
    start = monotonic()
    with presenter(screen, app, viewport(app, 0, 0)) as view:
        ready = elapsed(start)
        pid = view.proc.pid
        view.key("Down")
        view.send(viewport(app, 1, 1))
        view.wait(1)
        sleep(0.15)
        warm = sample(pid)
        start_ticks = cpu_sample(pid)
        begin = monotonic()
        hits = []
        for n in range(24):
            index = 2 if n % 2 == 0 else 1
            tick = monotonic()
            view.key("Down" if index == 2 else "Up")
            view.send(viewport(app, n + 2, index))
            view.wait(index)
            hits.append(elapsed(tick))
        cpu = usage(start_ticks, pid, begin)
        # A fresh row selection is the barrier for the final sample, not a claim
        # that all intermediate packets were composited or displayed by the monitor.
        prev = screen.grab(22, 108, 380, 28)
        tick = monotonic()
        for n in range(1, 121):
            view.send(viewport(app, n + 100, n % 7))
            sleep(max(0, tick + n / 120 - monotonic()))
        submit = elapsed(tick)
        view.send(viewport(app, 221, 11))
        view.wait(11)
        until(
            lambda: screen.grab(22, 108, 380, 28) != prev, "row content did not change"
        )
        drain = elapsed(tick)
        key = monotonic()
        view.key("Home")
        view.send(viewport(app, 222, 0))
        view.wait(0)
        return {
            "turn": turn,
            "ready_ms": ready,
            "warm": warm,
            "keys_ms": hits,
            "active_cpu": cpu,
            "submit_ms": submit,
            "drain_ms": drain,
            "first_key_after_ms": elapsed(key),
            "end": sample(pid),
        }

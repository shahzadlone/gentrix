"""Every ordered pair of presenters, one owner, one unsubmitted mid-line edit."""

import json
import os
import sys
from pathlib import Path
from time import monotonic

from acceptance import HOSTS, Surface, desktop, click, layout, type_in, ms, wait_for
from session import HERE, Session, Shells
from scene import Scene
from PIL import ImageChops


def chain(hosts):
    # Euler trail: each directed transition, including a same-client relaunch, once.
    next_hosts = {name: list(hosts) for name in hosts}
    path = [hosts[0]]
    route = []
    while path:
        choices = next_hosts[path[-1]]
        if choices:
            path.append(choices.pop())
        else:
            route.append(path.pop())
    assert (
        len(route) == len(hosts) ** 2 + 1
        and len(set(zip(route, route[1:]))) == len(hosts) ** 2
    )
    return route


def run(out, release, keeper):
    if (
        not os.getenv("GENTRIX_PRIVATE_DISPLAY")
        == os.getenv("DISPLAY")
        in (":754", ":842")
    ):
        raise ValueError("private display only")
    root = out / "desk"
    root.mkdir(mode=0o700)
    project = out / "project"
    project.mkdir()
    session = Session(root, keeper, project)
    owner = session.shells
    try:
        session.inbox = True
        session.theme = "Iris"
        session.width = 604
        session.slots = [1, 0]
        session.save()
        session.resize()
        session.close()
        owner.request("send", 0, data=b"echo leftend\x1b[D\x1b[D\x1b[D")
        owner.wait_for(0, "lab $ echo leftend")
        owner.request(
            "send",
            1,
            data=b"echo owner-$$; i=0; while :;do echo job-$((++i));sleep 1; done\r",
        )
        owner.wait_for(1, "job-1\n")
        owner.request("park", 0)
        owner.request("park", 1)
        route = chain(
            HOSTS if os.environ["DISPLAY"] == ":754" else list(reversed(HOSTS))
        )
        screen = Surface()
        records = []
        last_job = 0
        left = ""
        reference = Scene(session)

        def same_prompt(text):
            session.lines[0] = text
            expected = reference.paint(reduced=True).crop((888, 166, 1302, 222))

            def matches():
                image = screen.grab(888, 166, 414, 56)
                return all(
                    high <= 4
                    for low, high in ImageChops.difference(image, expected).getextrema()
                )

            wait_for(matches, "entire draft region", 5)

        with (out / "private.log").open("w") as log:
            for i, name in enumerate(route):
                args = [
                    sys.executable,
                    "-B",
                    HERE / "launch.py",
                    "--keeper",
                    keeper,
                    "--session",
                    root,
                    "--client",
                    name,
                    "--build",
                    release.parent,
                    "--reduced-motion",
                ]
                row = {"open_ms": [], "from": route[i - 1] if i else None, "to": name}
                print(i, name, flush=True)
                with desktop(args, log, screen, row) as h:
                    state = layout(root)
                    assert (
                        state["epoch"] == owner.epoch
                        and state["active"] == 0
                        and state["parked"]
                        and state["width"] == 604
                        and state["slots"] == [1, 0]
                        and state["inbox"]
                        and state["theme"] == "Iris"
                    )
                    check = Shells(root / "owner", keeper, state["epoch"])
                    tick = monotonic()
                    type_in(h, ["x", "F9"])
                    wait_for(lambda: not layout(root)["parked"], "restore", 4)

                    def draft():
                        return check.request("capture", 0).strip()

                    assert draft() == f"lab $ echo left{left}end"
                    # With the same theme and project, the recovered right-hand draft
                    # must first look exactly as it did before park, not just be present.
                    same_prompt(draft())
                    row["recover_ms"] = ms(tick)
                    nxt = chr(97 + HOSTS.index(name))
                    type_in(h, (["BackSpace"] if left else []) + [nxt])
                    left = nxt
                    wait_for(
                        lambda: draft() == f"lab $ echo left{left}end",
                        "interior edit",
                        5,
                    )
                    same_prompt(draft())
                    text = check.request("capture", 1)
                    job = int(
                        [line for line in text.splitlines() if line.startswith("job-")][
                            -1
                        ][4:]
                    )
                    assert job >= last_job
                    row["job"] = last_job = job
                    type_in(h, ["F8"])
                    wait_for(
                        lambda: all(
                            t.split()[2] == "parked"
                            for t in check.request("list").splitlines()[2:]
                        ),
                        "both parked",
                        5,
                    )
                    click(screen, 1210, 78)
                    assert h.proc.wait(timeout=10) == 0
                row["open_ms"] = row["open_ms"][0]
                records.append(row)
                (out / "results.json").write_text(
                    json.dumps(records, separators=(",", ":")) + "\n"
                )
        assert last_job > 1
    finally:
        owner.request("stop")


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))

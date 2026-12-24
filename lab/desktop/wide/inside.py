"""Two isolated Gents components in the existing Studio split, not separate windows."""

import json
import os
from pathlib import Path

from measure import attach, page
from run import site, wait_for, workspace
from trial import resources

# Report fixture lengths, never message contents. Each document has a different
# profile and a real composer; there is no bridge into the shell or runtime.
OBSERVER = """
const role = location.pathname.slice(1);
const id = crypto.randomUUID();
const previous = localStorage.getItem('fixture');
localStorage.setItem('fixture',role);
document.body.style.borderTop = '5px solid '+(role==='work'?'#41e58c':'#76b7ff');
let ready = false;
function record() {
  const field = document.querySelector('textarea');
  if (!field || field.getBoundingClientRect().height === 0) return;
  const event = ready ? 'edit' : 'ready';
  ready = true;
  fetch('/observe',{method:'POST',body:JSON.stringify({event,role,id,previous,
    stored:localStorage.getItem('fixture'),length:field.value.length,
    session:document.querySelector('nav button[aria-pressed=true]').textContent,
    width:innerWidth,y:Math.round(field.getBoundingClientRect().y)})});
}
new MutationObserver(record).observe(document.querySelector('title'),{childList:true,subtree:true});
window.addEventListener('resize',record);
"""


def bundle():
    directory = Path(os.environ["GENTRIX_CHAT"])
    js = (directory / "pane.js").read_text()
    css = (directory / "pane.css").read_text()
    assert "</script" not in js.lower() and "</style" not in css.lower()
    return f"""<!doctype html><meta charset="utf-8"><title>Session pane</title>
<style>{css}\nmain{{height:calc(100dvh - 5px);gap:6px;padding:10px}}.message-card{{padding:6px!important}}</style>
<div id="app"></div><script>{OBSERVER}</script><script>{js}</script>""".encode()


def state(server, doc, session, length, width):
    def matches():
        result = page(server, "edit", doc["role"])
        assert result["id"] == doc["id"]
        if (
            result["session"] == session
            and result["length"] == length
            and result["width"] == width
        ):
            return result

    return wait_for(matches, "composer draft and viewport")


def inside(screen, out, clients):
    results = {}
    with (out / "private.log").open("w") as log, site(True, bundle()) as server:
        for client in clients:
            with workspace(server, log) as desk:
                startup, docs = attach(desk, screen, client)
                assert all(
                    d["previous"] is None and d["length"] == 0 for d in docs.values()
                )
                before = desk.output.copy()
                screen.click(937, 137)
                right = state(server, docs["review"], "Review", 0, 550)
                screen.click(425, 66 + docs["work"]["y"] + 14)
                screen.keys("trail")
                left = state(server, docs["work"], "Ridgeline", 5, 550)
                screen.click(983, 66 + right["y"] + 14)
                screen.keys("summit")
                right = state(server, right, "Review", 6, 550)
                drag = screen.drag()
                desk.expect("event split 670")
                # Query both documents through real keyboard edits after park;
                # resize notifications may be coalesced while a tab is hidden.
                screen.click(1250, 30)
                desk.expect("event park 1")
                wait_for(lambda: screen.seam() is None, "hidden views")
                screen.keys("hidden")
                assert desk.output == before
                screen.click(1250, 30)
                desk.expect("event park 0")
                wait_for(lambda: screen.seam() in (670, 671), "recovered views")
                screen.click(430, 66 + left["y"] + 14)
                screen.keys("s")
                left = state(server, left, "Ridgeline", 6, 670)
                screen.click(1090, 66 + right["y"] + 14)
                screen.keys("s")
                right = state(server, right, "Review", 7, 430)
                assert desk.output == before
                screen.click(410, 700)
                screen.keys("ihello")
                wait_for(lambda: "hello#" in desk.output[0], "Vim owns input")
                assert desk.output[1] == before[1]
                screen.capture(out / f"{client}.webp")
                results[client] = {
                    "startup_ms": startup,
                    "draft_lengths": [left["length"], right["length"]],
                    "widths": [left["width"], right["width"]],
                    "steps": drag["distinct"],
                    "settle_ms": drag["settle_ms"],
                    "memory": resources(desk.app.pid),
                }
                desk.detach()
                _, fresh = attach(desk, screen, client)
                assert all(
                    d["id"] != docs[role]["id"] and d["previous"] == role
                    for role, d in fresh.items()
                )
                results[client]["after_restart"] = [d["length"] for d in fresh.values()]
                assert "hello#" in desk.output[0] and desk.output[1] == before[1]
                desk.detach()
                print(client, results[client], flush=True)
    (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")

"""Display-free provider for the field desk. One UI response per route update."""

import json
import socket
import sys


def brief(route):
    if route["type"] != "route.v1":
        raise ValueError("unknown pane protocol")
    walk = route["km"] * route["pace"]
    pause = route["rest"]
    hours, minutes = divmod(walk, 60)
    if route["width"] >= 500:
        detail = f"Allow {hours} h {minutes:02} min for the walk and {pause} min to rest before you reach the lake."
    else:
        detail = f"{hours} h {minutes:02} min walking + {pause} min rest"
    return dict(
        type="brief.v1", generation=route["generation"], revision=route["revision"],
        arrival=route["depart"] + walk + pause, detail=detail,
        hint="Editing the meeting note" if route["focused"] else "Following the walking pace",
    )


if __name__ == "__main__":
    with socket.socket(socket.AF_UNIX) as peer:
        peer.connect("reader.sock")
        with peer.makefile("rb") as stream:
            for line in stream:
                reply = json.dumps(brief(json.loads(line))).encode() + b"\n"
                peer.sendall(reply)
                # The trial records the actual exchange for contract checks and replay.
                if "--trace" in sys.argv:
                    sys.stdout.buffer.write(line + reply)
                    sys.stdout.buffer.flush()

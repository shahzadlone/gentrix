"""Connect two private network namespaces; drop setup capabilities before either app."""

import os
from pathlib import Path
import socket
import subprocess as sp
import sys

HERE = Path(__file__).parent
DROP = ["setpriv", "--ambient-caps=-all", "--inh-caps=-all", sys.executable, "-B"]


def configure(dev, address):
    for cmd in [
        "ip link set lo up",
        f"ip addr add 192.0.2.{address}/30 dev {dev}",
        f"ip link set {dev} up",
        f"tc qdisc add dev {dev} root netem delay 25ms",
    ]:
        sp.run(cmd.split(), check=True)


def main():
    if not __debug__ or os.getuid() == 0 or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("use run.sh as a non-root user")
    if sys.argv[1] == "device":
        print("ready", flush=True)
        assert input() == "link"
        configure("device0", 2)
        os.execvp(DROP[0], [*DROP, HERE / "device.py", *sys.argv[2:]])

    host, device = socket.socketpair()
    with host, device:
        with sp.Popen(
            [
                "unshare",
                "-n",
                "--keep-caps",
                sys.executable,
                "-B",
                __file__,
                "device",
                sys.argv[2],
            ],
            stdin=device,
            stdout=device,
        ) as client:
            device.close()
            try:
                assert host.recv(6, socket.MSG_WAITALL) == b"ready\n"
                sp.run(
                    [
                        "ip",
                        "link",
                        "add",
                        "host0",
                        "type",
                        "veth",
                        "peer",
                        "name",
                        "device0",
                        "netns",
                        str(client.pid),
                    ],
                    check=True,
                )
                configure("host0", 1)
                host.sendall(b"link\n")
                with sp.Popen(
                    [*DROP, HERE / "host.py", *sys.argv[1:]], stdin=host, stdout=host
                ) as server:
                    host.close()
                    try:
                        client_exit = client.wait(timeout=55)
                        server_exit = server.wait(timeout=8)
                        assert client_exit == server_exit == 0, (
                            client_exit,
                            server_exit,
                        )
                    finally:
                        if server.poll() is None:
                            server.terminate()
            finally:
                if client.poll() is None:
                    client.terminate()
    print("Authenticated phone reader passed")


if __name__ == "__main__":
    main()

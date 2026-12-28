"""Background PTY writer; Bash stays in front, reading and acknowledging lines."""
import json
import os
import sys
from time import monotonic_ns, process_time_ns, sleep

mode = sys.argv[1]
row = "  Café  界  𝕏  |  ridge telemetry     rain 2.1 mm     trail  clear    elevation  520 m\n".encode()
start = monotonic_ns()
cpu = process_time_ns()
count = volume = 0
os.write(1, b"\x1b7\x1b[HREADY\x1b8")
while not os.path.exists("finish"):
    if monotonic_ns() - start > 5_000_000_000:
        raise TimeoutError("load watchdog")
    if mode == "quiet":
        sleep(0.002)
        continue
    batch = f"{count:06d}".encode() + row
    data = batch * 32
    assert os.write(1, data) == len(data)
    count += 1
    volume += len(data)
    if mode == "paced":
        sleep(max(0, (start + count * 2_000_000 - monotonic_ns()) / 1e9))
end = monotonic_ns()
with open("traffic", "w") as f:
    json.dump(dict(rows=count * 32, bytes=volume, producer_cpu_ms=round((process_time_ns()-cpu)/1e6, 2),
                   duration_ms=round((end - start)/1e6, 2), start=start, end=end), f)

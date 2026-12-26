"""Write a stream of individually compressed records until the operator seals it."""

from gzip import compress
from pathlib import Path
from time import sleep


def record(number):
    return (f"parcel {number:08d}\n".encode() + bytes(range(256))) * 64


if __name__ == "__main__":
    seal = Path("seal")
    with Path("parcel.gz").open("xb") as out:
        for n in range(1, 2401):
            out.write(compress(record(n), mtime=0))
            out.flush()
            print(f"\rPacked {n:04d}", end="", flush=True)
            sleep(0.025)
            if seal.exists():
                break
        else:
            raise SystemExit("archive never sealed")
    print(f"\rSealed {n:04d}")

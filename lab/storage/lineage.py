"""Populate the original lab/catalogs.py schema with the older engines, migrate only a clone."""

import os
import shutil
import signal
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from stores import binding, catalogs, open_store, transaction


def seed(engine, kit, root):
    root.mkdir()
    path = root / "store"
    if engine == "sqlite":
        # Only the older CLI opens or writes this disk file.
        subprocess.run(
            [kit / "sqlite3", "-batch", "-bail", path],
            check=True,
            text=True,
            capture_output=True,
            input="""PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
                BEGIN IMMEDIATE;
                CREATE TABLE layout (revision INTEGER, split INTEGER);
                CREATE TABLE receipt (operation INTEGER PRIMARY KEY, base INTEGER, split INTEGER);
                INSERT INTO layout VALUES(1, 65);
                INSERT INTO receipt VALUES(1, 0, 65);
                COMMIT;""",
        )
    else:
        with closing(catalogs.Defra(path, binding(kit, True))) as db:
            db.init()
            assert catalogs.apply(db, 1, 0, 65) == "applied"


def migrate(engine, kit, root):
    db = open_store(engine, kit, root)
    catalogs.verify(db, (1, 65), [(1, 0, 65)])
    db.migrate()
    # The target has changed; no generation switch and no clean close.
    os.kill(os.getpid(), signal.SIGKILL)


def exercise(engine, kit, root, checksums):
    prior, candidate = root / "prior", root / "candidate"
    cmd = [sys.executable, __file__, engine, kit]
    subprocess.run([*cmd, prior, "seed"], timeout=20, check=True)
    before = checksums(prior)
    shutil.copytree(prior, candidate)
    cut = subprocess.run([*cmd, candidate, "migrate"], timeout=20, check=False)
    assert cut.returncode == -signal.SIGKILL
    assert before == checksums(prior)
    with closing(open_store(engine, kit, candidate)) as db:
        with transaction(db):
            assert db.version() == 2
        catalogs.verify(db, (1, 65), [(1, 0, 65)])
        assert catalogs.apply(db, 1, 0, 65) == "duplicate"
        assert catalogs.apply(db, 2, 1, 75) == "applied"
    with closing(open_store(engine, kit, candidate)) as db:
        catalogs.verify(db, (2, 75), [(1, 0, 65), (2, 1, 75)])
    assert before == checksums(prior)
    return {
        "legacy_files": len(before),
        "original_unchanged": True,
        "recovered_marker": 2,
        "legacy_retry": "duplicate",
        "next_layout": [2, 75],
    }


if __name__ == "__main__":
    engine, kit, path, step = sys.argv[1:]
    {"seed": seed, "migrate": migrate}[step](engine, Path(kit), Path(path))

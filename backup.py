"""Copy a live SQLite database via SQLite's consistent online backup API."""
import argparse
import os
import sqlite3
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--source", type=Path, default=Path(os.environ.get("DB_PATH", "data/namelume.db")))
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    target = args.destination.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as db, sqlite3.connect(target) as copy:
            db.backup(copy)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    print(f"Backup: {target}")

if __name__ == "__main__":
    main()

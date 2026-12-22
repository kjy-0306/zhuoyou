"""Create and verify local SQLite snapshots without overwriting a database."""

import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile


def read_only_database(path):
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ValueError("找不到來源資料庫")
    return sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=10)


def verify_database(path):
    with closing(read_only_database(path)) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "bookings" not in tables:
            raise ValueError("此資料庫未包含桌由預約資料表")
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("資料庫完整性檢查未通過")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("資料庫關聯檢查未通過")


def copy_database(source, destination):
    """Publish a consistent verified SQLite snapshot at a new path."""
    destination = Path(destination).expanduser().resolve()
    if destination.exists():
        raise FileExistsError("目的資料庫已存在，請指定新檔名")
    verify_database(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".zhuoyou-backup-", suffix=".sqlite3", delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        with closing(read_only_database(source)) as original, closing(sqlite3.connect(temporary_path)) as snapshot:
            original.backup(snapshot)
        verify_database(temporary_path)
        # Linking publishes the completed file atomically and rejects an existing destination.
        os.link(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description="桌由資料庫備份、驗證及還原")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, description in (("backup", "備份目前資料庫"), ("restore", "還原備份至新資料庫")):
        subparser = commands.add_parser(command, help=description)
        subparser.add_argument("source", type=Path)
        subparser.add_argument("destination", type=Path)
    verifier = commands.add_parser("verify", help="驗證資料庫完整性")
    verifier.add_argument("source", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "verify":
            verify_database(args.source)
            print("資料庫完整性與關聯檢查通過。")
        else:
            result = copy_database(args.source, args.destination)
            print(f"資料庫已驗證並建立於 {result}")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"資料庫作業失敗：{exc}\n")


if __name__ == "__main__":
    main()

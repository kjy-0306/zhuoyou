"""Create and verify local SQLite snapshots without overwriting a database."""

import argparse
from base64 import b64decode
from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import sqlite3
import tempfile
import store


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


def create_sample_database(destination, now=None):
    """Create a separate test-mode database with synthetic bookings for manual acceptance."""
    now = int(datetime.now(store.TAIPEI).timestamp()) if now is None else now
    destination = Path(destination).expanduser().resolve()
    if destination.exists():
        raise FileExistsError("目的資料庫已存在，請指定新檔名")
    future_slot = ((now + 3600 + 1799) // 1800) * 1800
    current_slot = now // 1800 * 1800
    proof = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR3sAAAAASUVORK5CYII=")
    with tempfile.TemporaryDirectory(prefix="zhuoyou-sample-") as directory:
        sample = Path(directory) / "sample.sqlite3"
        store.setup(sample)
        with store.transaction(sample) as db:
            rules_revision = store.cancellation_revision(store.settings(db))
            examples = (
                (1, "示範待匯款", future_slot, now, "awaiting"),
                (2, "示範待核對", future_slot, now, "review"),
                (3, "示範入場及人數異常", current_slot, now - 3600, "mismatch"),
                (4, "示範已付款入場", current_slot, now - 3600, "paid"),
                (5, "示範已取消待處理", future_slot, now, "cancelled"),
                (6, "示範逾期", future_slot, now - 3600, "expired"),
            )
            for desk, name, starts, created, state in examples:
                identifier = store.reserve(db, {"desk": str(desk), "name": name, "phone": "0900000000",
                    "start": store.taipei_time(starts, "%Y-%m-%dT%H:%M"), "hours": "2",
                    "guests": "2", "quote": "200", "notes": "合成驗收資料", "agree": "yes",
                    "rules_revision": rules_revision}, created)
                if state in ("awaiting", "expired"):
                    continue
                payment = store.payments(db, identifier)[0]
                store.report_transfer(db, identifier, payment["id"], {"reported_amount": "200",
                    "last_five": "12345", "transferred_at": store.taipei_time(created, "%Y-%m-%dT%H:%M")}, proof, created)
                if state == "review":
                    continue
                store.approve(db, identifier, payment["id"], {"verified_amount": "200",
                    "bank_ref": f"SAMPLE-{desk}", "checked": "yes"}, created)
                if state == "cancelled":
                    store.cancel(db, identifier, now, admin=True, reason="合成取消測試")
                elif state == "mismatch":
                    store.record_attendance(db, identifier, 3, "", now, observed=False)
                elif state == "paid":
                    pin = db.execute("SELECT pin FROM admission WHERE booking_id=? ORDER BY rowid", (identifier,)).fetchone()[0]
                    store.check_in_ticket(db, identifier, pin, now)
        return copy_database(sample, destination)


def main():
    parser = argparse.ArgumentParser(description="桌由資料庫備份、驗證、還原及合成驗收資料")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, description in (("backup", "備份目前資料庫"), ("restore", "還原備份至新資料庫")):
        subparser = commands.add_parser(command, help=description)
        subparser.add_argument("source", type=Path)
        subparser.add_argument("destination", type=Path)
    verifier = commands.add_parser("verify", help="驗證資料庫完整性")
    verifier.add_argument("source", type=Path)
    sampler = commands.add_parser("sample", help="建立獨立測試模式的合成資料庫")
    sampler.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "verify":
            verify_database(args.source)
            print("資料庫完整性與關聯檢查通過。")
        elif args.command == "sample":
            result = create_sample_database(args.destination)
            print(f"合成驗收資料庫已建立於 {result}")
        else:
            result = copy_database(args.source, args.destination)
            print(f"資料庫已驗證並建立於 {result}")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"資料庫作業失敗：{exc}\n")


if __name__ == "__main__":
    main()

"""Reservation, bank reconciliation and admission business rules."""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
import sqlite3
import re

TAIPEI = timezone(timedelta(hours=8))
TABLES = {1: 4, 2: 4, 3: 4, 4: 2, 5: 2, 6: 2, 7: 2, 8: 2}
SHOP_CAPACITY = 22
MAX_PROOF = 5 * 1024 * 1024
DEFAULTS = {
    "mode": "test",
    "rate": "50",
    "max_hours": "12",
    "hold_minutes": "30",
    "bank_name": "",
    "bank_code": "",
    "bank_account": "",
    "bank_holder": "",
    "address": "新竹市，店址籌備中",
    "directions": "店址確認後將提供交通方式與入店教學。",
    "contact": "客服聯絡方式將於開店前公告。",
    "food": "外食規範待確認。請保持桌面整潔。",
    "rental": "現場遊戲及租借辦法待公告。",
    "membership": "會員方案規劃中。",
    "cancellation": "未送出匯款資料前可取消。送出後或已付款，請與客服聯絡，由店方核對後處理取消或退款。",
}
ACTIVE = "(state IN ('review','paid') OR (state='held' AND expires>?))"


def taipei_time(timestamp, fmt="%Y/%m/%d %H:%M"):
    return datetime.fromtimestamp(timestamp, TAIPEI).strftime(fmt)


def parse_time(value):
    try:
        return int(datetime.strptime(value, "%Y-%m-%dT%H:%M").replace(tzinfo=TAIPEI).timestamp())
    except (ValueError, TypeError):
        raise ValueError("請輸入有效的台灣日期與時間")


@contextmanager
def transaction(database):
    with closing(sqlite3.connect(database, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db


def setup(database):
    with transaction(database) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS bookings (
            id TEXT PRIMARY KEY, desk INTEGER, starts INTEGER, ends INTEGER,
            amount INTEGER, expires INTEGER, state TEXT, pin TEXT)""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(bookings)")}
        additions = {
            "guests": "INTEGER NOT NULL DEFAULT 4",
            "rate_per_person": "INTEGER",
            "order_no": "TEXT",
            "customer_name": "TEXT NOT NULL DEFAULT ''",
            "phone": "TEXT NOT NULL DEFAULT ''",
            "contact": "TEXT NOT NULL DEFAULT ''",
            "notes": "TEXT NOT NULL DEFAULT ''",
            "created": "INTEGER NOT NULL DEFAULT 0",
            "mode": "TEXT NOT NULL DEFAULT 'legacy'",
            "bank_name": "TEXT NOT NULL DEFAULT ''",
            "bank_code": "TEXT NOT NULL DEFAULT ''",
            "bank_account": "TEXT NOT NULL DEFAULT ''",
            "bank_holder": "TEXT NOT NULL DEFAULT ''",
            "rules_snapshot": "TEXT NOT NULL DEFAULT ''",
            "reported_guests": "INTEGER",
            "observed_guests": "INTEGER",
            "observed_at": "INTEGER",
            "attendance_note": "TEXT NOT NULL DEFAULT ''",
            "checked_out": "INTEGER",
            "request_hash": "TEXT",
            "request_digest": "TEXT",
        }
        for name, definition in additions.items():
            if name not in columns:
                db.execute(f"ALTER TABLE bookings ADD COLUMN {name} {definition}")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS order_no_unique ON bookings(order_no)")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS reservation_request_unique ON bookings(request_hash) WHERE request_hash IS NOT NULL")
        db.execute("""CREATE TABLE IF NOT EXISTS admission (
            booking_id TEXT NOT NULL, pin TEXT UNIQUE NOT NULL, used INTEGER DEFAULT 0)""")
        db.execute("""CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS payments (
            id TEXT PRIMARY KEY, booking_id TEXT NOT NULL REFERENCES bookings(id),
            kind TEXT NOT NULL, guests INTEGER NOT NULL, amount INTEGER NOT NULL,
            created INTEGER NOT NULL, expires INTEGER NOT NULL, status TEXT NOT NULL,
            reported_amount INTEGER, last_five TEXT, transferred_at INTEGER,
            reported_at INTEGER, proof BLOB, proof_type TEXT, bank_ref TEXT,
            verified_amount INTEGER, verified_at INTEGER, review_note TEXT)""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS unique_bank_ref
            ON payments(bank_ref) WHERE bank_ref IS NOT NULL""")
        db.execute("""CREATE TABLE IF NOT EXISTS refunds (
            id TEXT PRIMARY KEY, payment_id TEXT NOT NULL REFERENCES payments(id),
            amount INTEGER NOT NULL CHECK(amount>0), bank_ref TEXT NOT NULL UNIQUE,
            recorded_at INTEGER NOT NULL, note TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS refund_payment ON refunds(payment_id)")
        db.execute("""CREATE TABLE IF NOT EXISTS payment_exceptions (
            id TEXT PRIMARY KEY, payment_id TEXT NOT NULL REFERENCES payments(id),
            amount INTEGER NOT NULL CHECK(amount>0), bank_ref TEXT NOT NULL UNIQUE,
            recorded_at INTEGER NOT NULL, note TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS exception_refunds (
            id TEXT PRIMARY KEY, exception_id TEXT NOT NULL REFERENCES payment_exceptions(id),
            amount INTEGER NOT NULL CHECK(amount>0), bank_ref TEXT NOT NULL UNIQUE,
            recorded_at INTEGER NOT NULL, note TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS payment_exception_payment ON payment_exceptions(payment_id)")
        db.execute("CREATE INDEX IF NOT EXISTS exception_refund_deposit ON exception_refunds(exception_id)")
        db.execute("""CREATE TABLE IF NOT EXISTS daily_codes (
            day TEXT NOT NULL, mode TEXT NOT NULL, code TEXT NOT NULL,
            PRIMARY KEY(day, mode))""")
        db.execute("""CREATE TABLE IF NOT EXISTS table_blocks (
            id TEXT PRIMARY KEY, desk INTEGER NOT NULL, mode TEXT NOT NULL,
            starts INTEGER NOT NULL, ends INTEGER NOT NULL, reason TEXT NOT NULL,
            created INTEGER NOT NULL, released_at INTEGER)""")
        db.execute("CREATE INDEX IF NOT EXISTS table_blocks_mode_time ON table_blocks(mode,starts,ends)")
        db.execute("""CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY, booking_id TEXT, event TEXT NOT NULL,
            at INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '')""")
        db.execute("""CREATE TABLE IF NOT EXISTS admin (
            id INTEGER PRIMARY KEY CHECK(id=1), salt TEXT, password_hash TEXT,
            live_ready INTEGER NOT NULL DEFAULT 1)""")
        if "live_ready" not in {row[1] for row in db.execute("PRAGMA table_info(admin)")}:
            # Previously created administrator passwords required at least 12 characters.
            db.execute("ALTER TABLE admin ADD COLUMN live_ready INTEGER NOT NULL DEFAULT 1")
        db.execute("""CREATE TABLE IF NOT EXISTS admin_sessions (
            token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS match_groups (
            id TEXT PRIMARY KEY, mode TEXT NOT NULL, kind TEXT NOT NULL,
            game TEXT NOT NULL, note TEXT NOT NULL, target INTEGER NOT NULL,
            starts INTEGER NOT NULL, expires INTEGER NOT NULL, created INTEGER NOT NULL,
            closed INTEGER NOT NULL DEFAULT 0, booking_id TEXT REFERENCES bookings(id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS match_members (
            group_id TEXT NOT NULL REFERENCES match_groups(id), token_hash TEXT PRIMARY KEY,
            nickname TEXT NOT NULL, people INTEGER NOT NULL, role TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1, joined INTEGER NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS match_members_group ON match_members(group_id)")
        db.execute("""CREATE TABLE IF NOT EXISTS match_ticket_allocations (
            member_token_hash TEXT NOT NULL REFERENCES match_members(token_hash),
            pin TEXT PRIMARY KEY REFERENCES admission(pin))""")


def settings(db):
    return DEFAULTS | dict(db.execute("SELECT key,value FROM settings").fetchall())


def require_operating_mode(db, mode):
    if mode not in ("test", "live") or mode != settings(db)["mode"]:
        raise ValueError("請切換至對應的營運模式再進行管理操作")


def number(value, minimum, maximum, message):
    try:
        value = int(value)
    except (ValueError, TypeError):
        raise ValueError(message)
    if not minimum <= value <= maximum:
        raise ValueError(message)
    return value


def normalize_phone(value):
    """Return a Taiwanese mobile number in local ASCII format, or None."""
    phone = value.translate(str.maketrans("＋－", "+-"))
    phone = re.sub(r"[\s-]", "", phone)
    phone = re.sub(r"\d", lambda digit: str(int(digit.group())), phone)
    if phone.startswith("+886"):
        phone = "0" + phone[4:]
    return phone if re.fullmatch(r"09[0-9]{8}", phone) else None


def save_settings(db, values):
    new = {key: str(values.get(key, default)).strip() for key, default in DEFAULTS.items()}
    number(new["rate"], 1, 10000, "費率須為 1 至 10,000 元")
    number(new["max_hours"], 1, 24, "預約時數上限須為 1 至 24 小時")
    number(new["hold_minutes"], 5, 120, "匯款保留時間須為 5 至 120 分鐘")
    if new["mode"] not in ("test", "live"):
        raise ValueError("請選擇有效的營運模式")
    if new["mode"] == "live":
        admin = db.execute("SELECT live_ready FROM admin WHERE id=1").fetchone()
        if admin and not admin["live_ready"]:
            raise ValueError("啟用正式匯款前，請先將管理密碼變更為至少 12 個字元")
        if not new["bank_name"] or not new["bank_holder"] or not re.fullmatch(r"[0-9]{3}", new["bank_code"]) or not re.fullmatch(r"[0-9]{8,20}", new["bank_account"]):
            raise ValueError("啟用正式匯款前，請完整填寫銀行名稱、三位半形數字代碼、戶名與 8 至 20 位半形數字帳號")
    if any(len(value) > 2000 for value in new.values()):
        raise ValueError("設定內容過長")
    db.executemany("INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)", new.items())


def event(db, identifier, action, now, note=""):
    db.execute("INSERT INTO audit(booking_id,event,at,note) VALUES (?,?,?,?)",
               (identifier, action, now, note))


def availability(db, cfg, start, hours, guests, now):
    hours = number(hours, 1, int(cfg["max_hours"]), "請選擇有效預約時數")
    guests = number(guests, 1, max(TABLES.values()), "每桌最多四位")
    if start <= now or start > now + 90 * 86400:
        raise ValueError("請選擇未來 90 天內的預約時間")
    end = start + 3600 * hours
    active = db.execute(f"""SELECT desk,starts,ends,guests FROM bookings
        WHERE mode=? AND starts<? AND ends>? AND {ACTIVE}""",
        (cfg["mode"], end, start, now)).fetchall()
    changes = [(start, guests)]
    for booking in active:
        changes.extend([(max(start, booking["starts"]), booking["guests"]),
                        (min(end, booking["ends"]), -booking["guests"])])
    concurrent = peak = 0
    for _, delta in sorted(changes):
        concurrent += delta
        peak = max(peak, concurrent)
    occupied = {booking["desk"] for booking in active}
    blocked = {row["desk"] for row in db.execute("""SELECT desk FROM table_blocks
        WHERE mode=? AND starts<? AND ends>? AND released_at IS NULL""", (cfg["mode"], end, start))}
    tables = []
    for desk, capacity in TABLES.items():
        if guests > capacity:
            reason = "人數超過桌位"
        elif desk in occupied:
            reason = "已預約"
        elif desk in blocked:
            reason = "店方暫停開放"
        elif peak > SHOP_CAPACITY:
            reason = "名額不足"
        else:
            reason = "可預約"
        tables.append({"desk": desk, "capacity": capacity, "available": reason == "可預約", "reason": reason})
    return tables


def day_availability(db, cfg, day, hours, guests, now):
    day_start = parse_time(day + "T00:00")
    hours = number(hours, 1, int(cfg["max_hours"]), "請選擇有效預約時數")
    guests = number(guests, 1, max(TABLES.values()), "每桌最多四位")
    latest = now + 90 * 86400
    if day_start + 86400 <= now or day_start > latest:
        raise ValueError("請選擇未來 90 天內的預約日期")
    slots = []
    for offset in range(0, 86400, 1800):
        starts = day_start + offset
        available = 0
        reason = "已過" if starts <= now else "超出範圍"
        if now < starts <= latest:
            available = sum(table["available"] for table in availability(db, cfg, starts, hours, guests, now))
            reason = "可預約" if available else "無空桌"
        slots.append({"time": taipei_time(starts, "%H:%M"), "available": available, "reason": reason})
    return slots


def get_booking(db, identifier):
    booking = db.execute("SELECT * FROM bookings WHERE id=?", (identifier,)).fetchone()
    if not booking:
        raise ValueError("查無此預約")
    return booking


def daily_reservations(db, day_start, mode, now):
    if mode not in ("test", "live", "legacy"):
        raise ValueError("請選擇有效的營運模式")
    return db.execute(f"""SELECT * FROM bookings WHERE mode=? AND starts<? AND ends>? AND {ACTIVE}
        ORDER BY desk,starts,ends,created""", (mode, day_start + 86400, day_start, now)).fetchall()


def daily_table_blocks(db, day_start, mode):
    return db.execute("""SELECT * FROM table_blocks WHERE mode=? AND starts<? AND ends>?
        AND released_at IS NULL ORDER BY desk,starts""", (mode, day_start + 86400, day_start)).fetchall()


def create_table_block(db, values, now):
    mode = values.get("mode", "")
    if mode not in ("test", "live") or mode != settings(db)["mode"]:
        raise ValueError("請切換至對應營運模式再設定桌位暫停")
    desk = number(values.get("desk"), 1, len(TABLES), "請選擇有效桌位")
    starts = parse_time(values.get("starts", ""))
    ends = parse_time(values.get("ends", ""))
    reason = values.get("reason", "").strip()
    if starts < now - 60 or not starts < ends or ends <= now or ends > now + 90 * 86400:
        raise ValueError("請選擇現在或未來 90 天內的有效暫停時段")
    if not 1 <= len(reason) <= 200:
        raise ValueError("請填寫暫停原因，最多 200 字")
    booked = db.execute(f"""SELECT 1 FROM bookings WHERE mode=? AND desk=? AND starts<? AND ends>?
        AND {ACTIVE} LIMIT 1""", (mode, desk, ends, starts, now)).fetchone()
    if booked:
        raise ValueError("此時段已有預約，請先處理既有訂單")
    overlap = db.execute("""SELECT 1 FROM table_blocks WHERE mode=? AND desk=? AND starts<? AND ends>?
        AND released_at IS NULL LIMIT 1""", (mode, desk, ends, starts)).fetchone()
    if overlap:
        raise ValueError("此桌位已有重疊的暫停時段")
    identifier = secrets.token_hex(12)
    db.execute("INSERT INTO table_blocks(id,desk,mode,starts,ends,reason,created) VALUES(?,?,?,?,?,?,?)",
               (identifier, desk, mode, starts, ends, reason, now))
    return identifier


def release_table_block(db, identifier, now):
    block = db.execute("SELECT * FROM table_blocks WHERE id=?", (identifier,)).fetchone()
    if not block or block["mode"] != settings(db)["mode"]:
        raise ValueError("找不到此營運模式的桌位暫停紀錄")
    if block["released_at"] is None and block["ends"] > now:
        db.execute("UPDATE table_blocks SET released_at=? WHERE id=?", (now, identifier))
    return block


def new_payment(db, booking_id, kind, guests, amount, now, expires):
    identifier = secrets.token_hex(12)
    db.execute("""INSERT INTO payments(id,booking_id,kind,guests,amount,created,expires,status)
        VALUES (?,?,?,?,?,?,?,'awaiting')""", (identifier, booking_id, kind, guests, amount, now, expires))
    return identifier


def cancellation_revision(cfg):
    return hashlib.sha256(cfg["cancellation"].encode("utf-8")).hexdigest()


def reservation_request(values):
    request_key = values.get("request_key", "")
    if not request_key:
        return None, None
    if not re.fullmatch(r"[A-Za-z0-9_-]{32}", request_key) or values.get("expected_mode") not in ("test", "live"):
        raise ValueError("預約表單已失效，請重新開啟預約頁")
    fields = ("expected_mode", "start", "hours", "guests", "desk", "name", "phone",
              "contact", "notes", "agree", "quote", "match_id", "match_token")
    # Preserve the digest for already-submitted forms from before rules revision checks.
    if "rules_revision" in values:
        fields += ("rules_revision",)
    payload = tuple(values.get(field, "") for field in fields)
    return hashlib.sha256(request_key.encode()).hexdigest(), hashlib.sha256(repr(payload).encode()).hexdigest()


def prior_reservation(db, request_hash, request_digest):
    if request_hash is None:
        return None
    existing = db.execute("SELECT id,request_digest FROM bookings WHERE request_hash=?", (request_hash,)).fetchone()
    if existing:
        if not hmac.compare_digest(existing["request_digest"], request_digest):
            raise ValueError("此預約表單已提交過不同資料，請重新確認原始預約")
        return existing["id"]
    return None


def reserve(db, values, now):
    request_hash, request_digest = reservation_request(values)
    existing = prior_reservation(db, request_hash, request_digest)
    if existing:
        return existing
    cfg = settings(db)
    if "expected_mode" in values and values["expected_mode"] != cfg["mode"]:
        raise ValueError("營運模式已更新，請重新開啟預約頁並確認付款方式")
    if values.get("rules_revision") != cancellation_revision(cfg):
        raise ValueError("取消與退款規則已更新，請重新開啟預約頁並閱讀確認")
    start = parse_time(values.get("start", ""))
    hours = number(values.get("hours"), 1, int(cfg["max_hours"]), "請選擇有效預約時數")
    guests = number(values.get("guests"), 1, max(TABLES.values()), "請選擇有效人數")
    desk = number(values.get("desk"), 1, len(TABLES), "請選擇桌位")
    name = values.get("name", "").strip()
    phone = normalize_phone(values.get("phone", ""))
    contact = values.get("contact", "").strip()
    notes = values.get("notes", "").strip()
    if not 1 <= len(name) <= 40 or phone is None:
        raise ValueError("請填寫聯絡人姓名及有效的台灣手機號碼")
    if len(contact) > 80 or len(notes) > 500 or values.get("agree") != "yes":
        raise ValueError("請確認店內規則及預約資料")
    table = next(item for item in availability(db, cfg, start, hours, guests, now) if item["desk"] == desk)
    if not table["available"]:
        raise ValueError("此桌位目前無法預約，請重新選擇")
    qty = int(cfg["rate"])
    amount = qty * guests * hours
    if str(amount) != values.get("quote"):
        raise ValueError("費率或人數已變更，請重新試算確認金額")
    identifier, order_no = secrets.token_urlsafe(24), secrets.token_hex(6).upper()
    expires = min(now + int(cfg["hold_minutes"]) * 60, start)
    bank_details = ("", "", "", "")
    if cfg["mode"] == "live":
        bank_details = (cfg["bank_name"], cfg["bank_code"], cfg["bank_account"], cfg["bank_holder"])
    db.execute("""INSERT INTO bookings
        (id,desk,starts,ends,amount,expires,state,guests,rate_per_person,order_no,
         customer_name,phone,contact,notes,created,mode,bank_name,bank_code,bank_account,
         bank_holder,rules_snapshot)
        VALUES (?,?,?,?,?,?,'held',?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (identifier, desk, start, start + hours * 3600, amount, expires, guests, qty,
         order_no, name, phone, contact, notes, now, cfg["mode"],
         *bank_details, cfg["cancellation"]))
    new_payment(db, identifier, "initial", guests, amount, now, expires)
    if request_hash:
        db.execute("UPDATE bookings SET request_hash=?,request_digest=? WHERE id=?",
                   (request_hash, request_digest, identifier))
    event(db, identifier, "建立預約", now)
    return identifier


def payments(db, identifier):
    return db.execute("""SELECT id,booking_id,kind,guests,amount,created,expires,status,
        reported_amount,last_five,transferred_at,reported_at,proof_type,bank_ref,
        verified_amount,verified_at,review_note FROM payments WHERE booking_id=? ORDER BY created,id""",
        (identifier,)).fetchall()


def get_payment(db, identifier, payment_id):
    payment = db.execute("SELECT * FROM payments WHERE id=? AND booking_id=?",
                         (payment_id, identifier)).fetchone()
    if not payment:
        raise ValueError("查無此付款單")
    return payment


def payment_seconds_remaining(booking, payment, now):
    if (booking["state"] == "cancelled" or booking["mode"] == "legacy" or booking["checked_out"]
            or payment["status"] not in ("awaiting", "rejected")):
        return 0
    return max(0, min(payment["expires"], booking["ends"]) - now)


def payment_countdowns(db, booking, now):
    remaining = {}
    for payment in payments(db, booking["id"]):
        seconds = payment_seconds_remaining(booking, payment, now)
        if seconds:
            remaining[payment["id"]] = seconds
    return remaining


def image_type(proof):
    if not proof or len(proof) > MAX_PROOF:
        raise ValueError("請上傳 5 MB 以下的轉帳截圖")
    if proof.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if proof.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if proof[:4] == b"RIFF" and proof[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("請上傳 PNG、JPG 或 WebP 圖片")


def can_report_payment(booking, payment, now):
    return (booking["state"] != "cancelled" and booking["mode"] != "legacy"
            and payment["status"] in ("awaiting", "rejected") and payment["expires"] > now
            and booking["ends"] > now)


def can_report_late(booking, payment, now):
    return (booking["state"] != "cancelled" and booking["mode"] in ("test", "live")
            and payment["status"] in ("awaiting", "rejected")
            and (payment["expires"] <= now or booking["ends"] <= now))


def report_transfer(db, identifier, payment_id, values, proof, now, *, late=False):
    booking = get_booking(db, identifier)
    payment = get_payment(db, identifier, payment_id)
    if late:
        if not can_report_late(booking, payment, now):
            raise ValueError("目前無法補登逾期匯款，請查看訂單狀態")
    elif not can_report_payment(booking, payment, now):
        raise ValueError("此付款單已失效或正在核對，請查看訂單狀態")
    last_five = values.get("last_five", "").strip()
    if not re.fullmatch(r"[0-9]{5}", last_five):
        raise ValueError("請填寫轉出帳號末五碼（半形數字）")
    actual = number(values.get("reported_amount"), 1, 10000000, "請填寫實際轉帳金額")
    transferred_at = parse_time(values.get("transferred_at", ""))
    if transferred_at < payment["created"] - 300 or transferred_at > now + 300:
        raise ValueError("轉帳時間應在付款單建立後、目前時間之前")
    if not late and booking["checked_out"] and transferred_at > booking["checked_out"]:
        raise ValueError("已回報離場，僅可補充離場前已完成的轉帳紀錄")
    proof_type = image_type(proof)
    status = "late_review" if late else "review"
    db.execute("""UPDATE payments SET status=?,reported_amount=?,last_five=?,transferred_at=?,
        reported_at=?,proof=?,proof_type=?,review_note=NULL WHERE id=?""",
        (status, actual, last_five, transferred_at, now, proof, proof_type, payment_id))
    if payment["kind"] == "initial" and not late:
        db.execute("UPDATE bookings SET state='review' WHERE id=?", (identifier,))
    event(db, identifier, "顧客補登逾期匯款" if late else "顧客回報轉帳", now,
          f"{payment_id} · NT$ {actual} · 末五碼 {last_five}")


def issue_tickets(db, booking_id, guests):
    for _ in range(guests):
        while True:
            pin = secrets.token_hex(5).upper()
            if db.execute("INSERT OR IGNORE INTO admission(booking_id,pin) VALUES (?,?)", (booking_id, pin)).rowcount:
                break


def approve(db, identifier, payment_id, values, now):
    booking = get_booking(db, identifier)
    require_operating_mode(db, booking["mode"])
    payment = get_payment(db, identifier, payment_id)
    if payment["status"] != "review" or booking["state"] == "cancelled" or booking["mode"] == "legacy":
        raise ValueError("此付款單目前無法確認")
    actual = number(values.get("verified_amount"), 1, 10000000, "請輸入帳戶實際入帳金額")
    reference = values.get("bank_ref", "").strip().upper()
    if actual != payment["amount"]:
        raise ValueError("入帳金額必須等於應收金額，請勿發放門禁")
    if not 4 <= len(reference) <= 100 or values.get("checked") != "yes":
        raise ValueError("請核對帳戶入帳紀錄、輸入唯一交易識別碼並勾選確認")
    if db.execute("SELECT 1 FROM payment_exceptions WHERE bank_ref=?", (booking["mode"] + ":" + reference,)).fetchone():
        raise ValueError("此筆入帳識別碼已記錄為異常款項")
    unique_ref = booking["mode"] + ":" + reference
    if payment["kind"] == "initial" and booking["state"] != "review":
        raise ValueError("預約狀態不符合付款核對")
    complete_verified_payment(db, booking, payment, actual, unique_ref, now, "入帳核對完成")


def complete_verified_payment(db, booking, payment, actual, unique_ref, now, event_name):
    identifier = booking["id"]
    if db.execute("SELECT 1 FROM payments WHERE bank_ref=?", (unique_ref,)).fetchone():
        raise ValueError("此筆入帳識別碼已被其他付款單使用")
    if payment["kind"] == "extra":
        if booking["state"] != "paid" or booking["guests"] + payment["guests"] > TABLES[booking["desk"]]:
            raise ValueError("此追加人數已超過桌位容量")
        db.execute("UPDATE bookings SET guests=guests+?,amount=amount+? WHERE id=?",
                   (payment["guests"], actual, identifier))
    else:
        db.execute("UPDATE bookings SET state='paid' WHERE id=?", (identifier,))
    if now < booking["ends"] and not booking["checked_out"]:
        issue_tickets(db, identifier, payment["guests"])
    db.execute("""UPDATE payments SET status='confirmed',verified_amount=?,verified_at=?,bank_ref=?
        WHERE id=?""", (actual, now, unique_ref, payment["id"]))
    event(db, identifier, event_name, now, f"{payment['id']} · NT$ {actual}")


def test_virtual_account(payment_id):
    return "TEST-" + payment_id.upper()


def test_payment_open(booking, payment, now):
    if booking["mode"] != "test" or booking["checked_out"] or booking["ends"] <= now:
        return False
    if payment["status"] not in ("awaiting", "rejected", "review") or payment["expires"] <= now:
        return False
    if payment["kind"] == "initial":
        expected = "review" if payment["status"] == "review" else "held"
        return booking["state"] == expected
    return payment["kind"] == "extra" and booking["state"] == "paid"


def confirm_test_notification(db, payment_id, account, amount, reference, now):
    row = db.execute("SELECT booking_id FROM payments WHERE id=?", (payment_id,)).fetchone()
    if not row:
        raise ValueError("查無此測試付款單")
    booking = get_booking(db, row["booking_id"])
    payment = get_payment(db, booking["id"], payment_id)
    if settings(db)["mode"] != "test" or booking["mode"] != "test":
        raise ValueError("模擬通知僅限測試模式及測試訂單")
    if account != test_virtual_account(payment_id):
        raise ValueError("測試虛擬帳號與付款單不符")
    actual = number(amount, 1, 10000000, "測試入帳金額無效")
    if actual != payment["amount"]:
        raise ValueError("測試入帳金額與應收金額不符")
    reference = reference.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{4,60}", reference):
        raise ValueError("測試交易識別碼無效")
    unique_ref = "test:SIMULATED:" + reference
    if payment["status"] == "confirmed" and payment["bank_ref"] == unique_ref and payment["verified_amount"] == actual:
        return False
    if not test_payment_open(booking, payment, now):
        raise ValueError("此測試付款單已關閉或逾期，無法自動確認")
    complete_verified_payment(db, booking, payment, actual, unique_ref, now, "模擬金流通知已確認")
    return True


def reject(db, identifier, payment_id, reason, now):
    booking = get_booking(db, identifier)
    require_operating_mode(db, booking["mode"])
    payment = get_payment(db, identifier, payment_id)
    if payment["status"] not in ("review", "late_review") or not 1 <= len(reason.strip()) <= 500:
        raise ValueError("請填寫核對未通過的原因")
    if payment["status"] == "late_review":
        db.execute("UPDATE payments SET status='rejected',review_note=? WHERE id=?", (reason.strip(), payment_id))
        event(db, identifier, "逾期匯款補登核對未通過", now, reason.strip())
        return
    expires = min(now + int(settings(db)["hold_minutes"]) * 60, booking["ends"])
    db.execute("UPDATE payments SET status='rejected',review_note=?,expires=? WHERE id=?",
               (reason.strip(), expires, payment_id))
    if payment["kind"] == "initial":
        db.execute("UPDATE bookings SET state='held',expires=? WHERE id=?", (expires, identifier))
    event(db, identifier, "轉帳核對未通過", now, reason.strip())


def has_pending_extra_payment(records, now):
    return any(
        payment["kind"] == "extra"
        and (payment["status"] in ("review", "late_review", "exception")
             or (payment["status"] in ("awaiting", "rejected") and payment["expires"] > now))
        for payment in records
    )


def add_guests(db, identifier, count, now):
    booking = get_booking(db, identifier)
    count = number(count, 1, 4, "請輸入追加人數")
    if booking["state"] != "paid" or booking["mode"] == "legacy" or booking["ends"] <= now or booking["checked_out"]:
        raise ValueError("只有已確認且未結束的預約可以追加人數")
    if booking["guests"] + count > TABLES[booking["desk"]]:
        raise ValueError("追加後超過原桌位容量，請聯絡客服安排其他桌位")
    if has_pending_extra_payment(payments(db, identifier), now):
        raise ValueError("請先處理目前追加的付款單")
    amount = booking["rate_per_person"] * count * ((booking["ends"] - booking["starts"]) // 3600)
    new_payment(db, identifier, "extra", count, amount, now,
                min(now + int(settings(db)["hold_minutes"]) * 60, booking["ends"]))
    event(db, identifier, "申請追加人數", now, f"{count} 人，NT$ {amount}")


def cancel(db, identifier, now, admin=False, reason=""):
    booking = get_booking(db, identifier)
    if booking["state"] == "cancelled":
        return
    if booking["mode"] == "legacy":
        raise ValueError("舊版訂單僅供查閱")
    if admin:
        require_operating_mode(db, booking["mode"])
    if not admin and (booking["state"] != "held" or db.execute(
            "SELECT 1 FROM payments WHERE booking_id=? AND status!='awaiting'", (identifier,)).fetchone()):
        raise ValueError("已回報轉帳或完成付款，請聯絡客服辦理取消")
    if admin and not 1 <= len(reason.strip()) <= 500:
        raise ValueError("請記錄取消及款項處理情況")
    db.execute("UPDATE bookings SET state='cancelled',pin=NULL WHERE id=?", (identifier,))
    db.execute("UPDATE payments SET status='cancelled' WHERE booking_id=? AND status!='confirmed'", (identifier,))
    event(db, identifier, "預約取消", now, reason.strip())


def refund_records(db, identifier):
    return db.execute("""SELECT r.*,p.kind,p.guests FROM refunds r
        JOIN payments p ON p.id=r.payment_id WHERE p.booking_id=?
        ORDER BY r.recorded_at,r.id""", (identifier,)).fetchall()


def refund_total(db, identifier):
    return db.execute("""SELECT COALESCE(sum(r.amount),0) FROM refunds r
        JOIN payments p ON p.id=r.payment_id WHERE p.booking_id=?""", (identifier,)).fetchone()[0]


def exception_records(db, identifier):
    return db.execute("""SELECT e.*,p.kind,p.guests,
        COALESCE((SELECT sum(r.amount) FROM exception_refunds r WHERE r.exception_id=e.id),0) AS refunded
        FROM payment_exceptions e JOIN payments p ON p.id=e.payment_id WHERE p.booking_id=?
        ORDER BY e.recorded_at,e.id""", (identifier,)).fetchall()


def exception_totals(db, identifier):
    records = exception_records(db, identifier)
    return sum(row["amount"] for row in records), sum(row["refunded"] for row in records)


def pending_payment_exceptions(db, mode):
    return db.execute("""SELECT * FROM (SELECT e.*,b.id AS booking_id,b.order_no,
        e.amount-COALESCE((SELECT sum(r.amount) FROM exception_refunds r WHERE r.exception_id=e.id),0) AS remaining
        FROM payment_exceptions e JOIN payments p ON p.id=e.payment_id JOIN bookings b ON b.id=p.booking_id
        WHERE b.mode=?) WHERE remaining>0 ORDER BY recorded_at,id""", (mode,)).fetchall()


def reconciliation_details(values, maximum, amount_message):
    amount = number(values.get("amount"), 1, maximum, amount_message)
    reference = values.get("bank_ref", "").strip().upper()
    note = values.get("reason", "").strip()
    if not 4 <= len(reference) <= 100 or not 1 <= len(note) <= 500 or values.get("checked") != "yes":
        raise ValueError("請核對實際交易紀錄、輸入唯一交易識別碼及備註，並勾選確認")
    return amount, reference, note


def record_payment_exception(db, identifier, payment_id, values, now):
    booking = get_booking(db, identifier)
    payment = get_payment(db, identifier, payment_id)
    if booking["mode"] not in ("test", "live") or booking["mode"] != settings(db)["mode"]:
        raise ValueError("請切換至此訂單的營運模式再記錄異常入帳")
    amount, reference, note = reconciliation_details(values, 10000000, "請輸入實際異常入帳金額")
    if booking["mode"] == "test" and reference.startswith("SIMULATED:"):
        raise ValueError("請使用獨立的測試異常入帳識別碼")
    unique_ref = booking["mode"] + ":" + reference
    if db.execute("SELECT 1 FROM payments WHERE bank_ref=?", (unique_ref,)).fetchone():
        raise ValueError("此筆入帳識別碼已被其他付款單使用")
    existing = db.execute("SELECT * FROM payment_exceptions WHERE bank_ref=?", (unique_ref,)).fetchone()
    if existing:
        if (existing["payment_id"], existing["amount"], existing["note"]) == (payment_id, amount, note):
            return existing["id"]
        raise ValueError("此筆異常入帳識別碼已被使用")
    exception_id = secrets.token_hex(12)
    db.execute("INSERT INTO payment_exceptions(id,payment_id,amount,bank_ref,recorded_at,note) VALUES(?,?,?,?,?,?)",
               (exception_id, payment_id, amount, unique_ref, now, note))
    if payment["status"] not in ("confirmed", "cancelled"):
        db.execute("UPDATE payments SET status='exception' WHERE id=?", (payment_id,))
    event(db, identifier, "記錄已核對異常入帳", now, f"{exception_id} · NT$ {amount}")
    return exception_id


def record_exception_refund(db, identifier, exception_id, values, now):
    booking = get_booking(db, identifier)
    if booking["mode"] not in ("test", "live") or booking["mode"] != settings(db)["mode"]:
        raise ValueError("請切換至此訂單的營運模式再記錄異常退款")
    deposit = db.execute("""SELECT e.*,p.kind,p.status FROM payment_exceptions e
        JOIN payments p ON p.id=e.payment_id WHERE e.id=? AND p.booking_id=?""", (exception_id, identifier)).fetchone()
    if not deposit:
        raise ValueError("查無此異常入帳紀錄")
    amount, reference, note = reconciliation_details(values, deposit["amount"], "退款金額不得超過異常入帳金額")
    unique_ref = booking["mode"] + ":" + reference
    if db.execute("SELECT 1 FROM refunds WHERE bank_ref=?", (unique_ref,)).fetchone():
        raise ValueError("此筆退款識別碼已被使用")
    existing = db.execute("SELECT * FROM exception_refunds WHERE bank_ref=?", (unique_ref,)).fetchone()
    if existing:
        if (existing["exception_id"], existing["amount"], existing["note"]) == (exception_id, amount, note):
            return existing["id"]
        raise ValueError("此筆退款識別碼已被使用")
    previous = db.execute("SELECT COALESCE(sum(amount),0) FROM exception_refunds WHERE exception_id=?", (exception_id,)).fetchone()[0]
    if previous + amount > deposit["amount"]:
        raise ValueError("累計退款不得超過此筆異常入帳金額")
    refund_id = secrets.token_hex(12)
    db.execute("INSERT INTO exception_refunds(id,exception_id,amount,bank_ref,recorded_at,note) VALUES(?,?,?,?,?,?)",
               (refund_id, exception_id, amount, unique_ref, now, note))
    if deposit["kind"] == "extra" and deposit["status"] == "exception":
        remaining = db.execute("""SELECT 1 FROM payment_exceptions e WHERE e.payment_id=? AND e.amount>
            COALESCE((SELECT sum(r.amount) FROM exception_refunds r WHERE r.exception_id=e.id),0)""", (deposit["payment_id"],)).fetchone()
        if not remaining:
            db.execute("UPDATE payments SET status='cancelled' WHERE id=?", (deposit["payment_id"],))
    event(db, identifier, "記錄已核對異常退款", now, f"{refund_id} · NT$ {amount}")
    return refund_id


def reconciliation_records(db, mode, day_start):
    if mode not in ("test", "live", "legacy"):
        raise ValueError("請選擇有效的營運模式")
    day_end = day_start + 86400
    return db.execute("""SELECT b.id AS booking_id,b.order_no,p.verified_at AS at,
        p.verified_amount AS amount,p.bank_ref,'payment' AS kind
        FROM payments p JOIN bookings b ON p.booking_id=b.id
        WHERE b.mode=? AND p.status='confirmed' AND p.verified_at>=? AND p.verified_at<?
        UNION ALL
        SELECT b.id,b.order_no,r.recorded_at,-r.amount,r.bank_ref,'refund'
        FROM refunds r JOIN payments p ON p.id=r.payment_id JOIN bookings b ON b.id=p.booking_id
        WHERE b.mode=? AND r.recorded_at>=? AND r.recorded_at<?
        UNION ALL
        SELECT b.id,b.order_no,e.recorded_at,e.amount,e.bank_ref,'exception'
        FROM payment_exceptions e JOIN payments p ON p.id=e.payment_id JOIN bookings b ON b.id=p.booking_id
        WHERE b.mode=? AND e.recorded_at>=? AND e.recorded_at<?
        UNION ALL
        SELECT b.id,b.order_no,r.recorded_at,-r.amount,r.bank_ref,'exception_refund'
        FROM exception_refunds r JOIN payment_exceptions e ON e.id=r.exception_id
        JOIN payments p ON p.id=e.payment_id JOIN bookings b ON b.id=p.booking_id
        WHERE b.mode=? AND r.recorded_at>=? AND r.recorded_at<?
        ORDER BY at DESC,kind,bank_ref""", (mode, day_start, day_end)*4).fetchall()


def record_refund(db, identifier, payment_id, values, now):
    booking = get_booking(db, identifier)
    payment = get_payment(db, identifier, payment_id)
    if booking["state"] != "cancelled" or booking["mode"] not in ("test", "live"):
        raise ValueError("僅可記錄已取消訂單的退款")
    if booking["mode"] != settings(db)["mode"]:
        raise ValueError("請切換至此訂單的營運模式再記錄退款")
    if payment["status"] != "confirmed" or not payment["verified_amount"]:
        raise ValueError("尚未核對入帳的付款單無法記錄退款")
    amount, reference, note = reconciliation_details(values, payment["verified_amount"], "退款金額不得超過已核對入帳的金額")
    unique_ref = booking["mode"] + ":" + reference
    if db.execute("SELECT 1 FROM exception_refunds WHERE bank_ref=?", (unique_ref,)).fetchone():
        raise ValueError("此筆退款識別碼已被使用")
    existing = db.execute("SELECT * FROM refunds WHERE bank_ref=?", (unique_ref,)).fetchone()
    if existing:
        if (existing["payment_id"], existing["amount"], existing["note"]) == (payment_id, amount, note):
            return existing["id"]
        raise ValueError("此筆退款識別碼已被使用")
    previous = db.execute("SELECT COALESCE(sum(amount),0) FROM refunds WHERE payment_id=?",
                          (payment_id,)).fetchone()[0]
    if previous + amount > payment["verified_amount"]:
        raise ValueError("累計退款不得超過此付款單的實際入帳金額")
    refund_id = secrets.token_hex(12)
    db.execute("INSERT INTO refunds(id,payment_id,amount,bank_ref,recorded_at,note) VALUES(?,?,?,?,?,?)",
               (refund_id, payment_id, amount, unique_ref, now, note))
    event(db, identifier, "記錄已核對退款", now, f"{refund_id} · NT$ {amount}")
    return refund_id


def set_daily_code(db, day, mode, code):
    require_operating_mode(db, mode)
    try:
        day = datetime.strptime(day, "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ValueError("請輸入有效日期")
    if mode not in ("test", "live") or not re.fullmatch(r"[0-9]{4,12}#?", code):
        raise ValueError("請輸入 4 至 12 位數字的入口密碼，可包含結尾 #")
    db.execute("INSERT OR REPLACE INTO daily_codes(day,mode,code) VALUES (?,?,?)", (day, mode, code))


def can_report_attendance(booking, now):
    return (booking["state"] == "paid" and booking["mode"] != "legacy"
            and not booking["checked_out"]
            and booking["starts"] - 900 <= now < booking["ends"]
            and taipei_time(now, "%Y-%m-%d") >= taipei_time(booking["starts"], "%Y-%m-%d"))


def access_code(db, booking, now):
    if booking["mode"] == "legacy" or booking["state"] != "paid":
        return None, "付款完成並經核對後開放入場資訊。"
    if booking["ends"] <= now or booking["checked_out"]:
        return None, "預約已結束或已回報離場。"
    counts = (booking["reported_guests"], booking["observed_guests"])
    if any(count is not None and count > booking["guests"] for count in counts):
        return None, "實到人數高於已付人數。請完成追加付款或由店方核對人數。"
    if not can_report_attendance(booking, now):
        return None, "當日預約開始前 15 分鐘開放入口密碼。"
    day = taipei_time(now, "%Y-%m-%d")
    if booking["mode"] == "test":
        db.execute("INSERT OR IGNORE INTO daily_codes(day,mode,code) VALUES (?,'test',?)",
                   (day, f"{secrets.randbelow(1000000):06d}#"))
    row = db.execute("SELECT code FROM daily_codes WHERE day=? AND mode=?", (day, booking["mode"])).fetchone()
    return (row["code"], "測試入口密碼" if booking["mode"] == "test" else "今日入口電子鎖密碼") if row else (None, "今日入口密碼待店方設定，請聯絡客服。")


def order_version(db, booking, now):
    code, note = access_code(db, booking, now)
    revisions = [("refund_total", refund_total(db, booking["id"])), ("exceptions", exception_totals(db, booking["id"]))]
    revisions += [(p["id"], p["status"], p["expires"] <= now, p["review_note"])
                 for p in payments(db, booking["id"])]
    checked_in = db.execute("SELECT count(*) FROM admission WHERE booking_id=? AND used=1",
                            (booking["id"],)).fetchone()[0]
    state = (booking["state"], booking["expires"] <= now, booking["starts"] <= now, booking["ends"] <= now,
             booking["guests"], booking["amount"], booking["reported_guests"],
             booking["observed_guests"], booking["checked_out"], checked_in, code, note, revisions,
             can_report_attendance(booking, now))
    return hashlib.sha256(repr(state).encode()).hexdigest()


def record_attendance(db, identifier, count, note, now, observed):
    booking = get_booking(db, identifier)
    if observed:
        require_operating_mode(db, booking["mode"])
    if booking["state"] != "paid" or booking["mode"] == "legacy":
        raise ValueError("需完成付款才可回報入場")
    if observed and now < booking["starts"] - 900:
        raise ValueError("實到人數查核應在預約入場時段開始後進行")
    if not observed and not can_report_attendance(booking, now):
        raise ValueError("目前不在有效入場時段")
    count = number(count, 0, 99, "請輸入有效實到人數")
    if observed:
        db.execute("UPDATE bookings SET observed_guests=?,observed_at=?,attendance_note=? WHERE id=?",
                   (count, now, note[:500], identifier))
    else:
        db.execute("UPDATE bookings SET reported_guests=? WHERE id=?", (count, identifier))
    event(db, identifier, "店方實到查核" if observed else "顧客實到回報", now, f"{count} 人")


def check_in_ticket(db, identifier, pin, now):
    booking = get_booking(db, identifier)
    if booking["state"] != "paid" or booking["mode"] == "legacy" or booking["checked_out"] or not booking["starts"] <= now < booking["ends"]:
        raise ValueError("目前無法報到")
    if not access_code(db, booking, now)[0]:
        raise ValueError("目前入場權限尚未開放")
    if not db.execute("UPDATE admission SET used=1 WHERE booking_id=? AND pin=? AND used=0",
                      (identifier, pin)).rowcount:
        raise ValueError("入場憑證已報到或無效")
    event(db, identifier, "個別憑證報到", now)


def checkout(db, identifier, now):
    booking = get_booking(db, identifier)
    if booking["state"] != "paid" or booking["mode"] == "legacy" or now < booking["starts"] or booking["checked_out"]:
        raise ValueError("目前無法回報離場")
    db.execute("UPDATE bookings SET checked_out=? WHERE id=?", (now, identifier))
    event(db, identifier, "顧客回報離場", now)


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600000).hex()


def admin_exists(db):
    return db.execute("SELECT 1 FROM admin").fetchone() is not None


def admin_password_minimum(db):
    return 12 if settings(db)["mode"] == "live" else 6


def validate_admin_password(db, password):
    minimum = admin_password_minimum(db)
    if not minimum <= len(password) <= 200:
        raise ValueError(f"請設定至少 {minimum} 個字元的管理密碼（最多 200 個字元）")


def create_admin(db, password):
    if admin_exists(db):
        raise ValueError("管理員已設定")
    validate_admin_password(db, password)
    salt = secrets.token_hex(16)
    db.execute("INSERT INTO admin(id,salt,password_hash,live_ready) VALUES(1,?,?,?)",
               (salt, password_hash(password, salt), int(len(password) >= 12)))


def change_admin_password(db, current, password):
    row = db.execute("SELECT salt,password_hash FROM admin WHERE id=1").fetchone()
    if not row or len(current) > 200 or not hmac.compare_digest(row["password_hash"], password_hash(current, row["salt"])):
        raise ValueError("目前的管理密碼錯誤")
    validate_admin_password(db, password)
    salt = secrets.token_hex(16)
    db.execute("UPDATE admin SET salt=?,password_hash=?,live_ready=? WHERE id=1",
               (salt, password_hash(password, salt), int(len(password) >= 12)))
    db.execute("DELETE FROM admin_sessions")


def login(db, password, now):
    row = db.execute("SELECT * FROM admin WHERE id=1").fetchone()
    if not row or len(password) > 200 or not hmac.compare_digest(row["password_hash"], password_hash(password, row["salt"])):
        raise ValueError("管理密碼錯誤")
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM admin_sessions WHERE expires<=?", (now,))
    db.execute("INSERT INTO admin_sessions VALUES(?,?,?)",
               (hashlib.sha256(token.encode()).hexdigest(), secrets.token_urlsafe(32), now + 8 * 3600))
    return token


def session(db, token, now):
    return db.execute("SELECT * FROM admin_sessions WHERE token_hash=? AND expires>?",
                      (hashlib.sha256(token.encode()).hexdigest(), now)).fetchone()

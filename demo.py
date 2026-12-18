"""Local-only reservation, payment and door access demonstration."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import randbelow, token_urlsafe
import sqlite3
from urllib.parse import parse_qs, urlsplit

DATABASE = Path(__file__).with_name("demo.sqlite3")
TAIPEI = timezone(timedelta(hours=8))
RATE = 200
SHOP_CAPACITY = 22  # Demo only. Set after site approval.
TABLES = {1: 4, 2: 4, 3: 4, 4: 2, 5: 2, 6: 2, 7: 2, 8: 2}

@contextmanager
def transaction():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
    finally:
        db.close()

def setup():
    with sqlite3.connect(DATABASE) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS bookings (
            id TEXT PRIMARY KEY, desk INTEGER, starts INTEGER, ends INTEGER,
            amount INTEGER, expires INTEGER, state TEXT, pin TEXT
        )""")

        columns = {column[1] for column in db.execute("PRAGMA table_info(bookings)")}
        if "guests" not in columns:
            db.execute("ALTER TABLE bookings ADD COLUMN guests INTEGER NOT NULL DEFAULT 4")
        db.execute("""CREATE TABLE IF NOT EXISTS admission (
            booking_id TEXT NOT NULL, pin TEXT UNIQUE NOT NULL, used INTEGER DEFAULT 0
        )""")

def reserve(db, desk, starts, hours, now, guests=4):
    ends = starts + 3600 * hours
    if desk not in TABLES or not 1 <= hours <= 4 or starts <= now:
        raise ValueError("請選擇未來的時段、有效桌號及 1 至 4 小時")
    if not 1 <= guests <= TABLES[desk]:
        raise ValueError(f"第 {desk} 桌限 1 至 {TABLES[desk]} 位")
    occupied = db.execute("""SELECT 1 FROM bookings
        WHERE desk=? AND starts<? AND ends>?
        AND (state='paid' OR (state='held' AND expires>?))""",
        (desk, ends, starts, now)).fetchone()
    if occupied:
        raise ValueError("這桌的時段已被預約或暫保留")
    overlapping = db.execute("""SELECT starts, ends, guests FROM bookings
        WHERE starts<? AND ends>?
        AND (state='paid' OR (state='held' AND expires>?))""",
        (ends, starts, now))
    changes = [(starts, guests)]
    for booking in overlapping:
        changes.append((max(starts, booking["starts"]), booking["guests"]))
        changes.append((min(ends, booking["ends"]), -booking["guests"]))
    concurrent_guests = 0
    for _, change in sorted(changes):
        concurrent_guests += change
        if concurrent_guests > SHOP_CAPACITY:
            raise ValueError("該時段店內預約總名額不足")
    identifier = token_urlsafe(24)
    db.execute("INSERT INTO bookings (id, desk, starts, ends, amount, expires, state, guests) VALUES (?, ?, ?, ?, ?, ?, 'held', ?)",
               (identifier, desk, starts, ends, RATE * hours, min(now + 600, starts), guests))
    return identifier

def pay(db, booking, now):
    if booking["state"] == "paid":
        return
    if booking["state"] != "held" or booking["expires"] <= now:
        raise ValueError("保留已失效，請重訂")
    for _ in range(booking["guests"]):
        while True:
            pin = f"{randbelow(1000000):06d}"
            legacy = db.execute("SELECT 1 FROM bookings WHERE pin=?", (pin,)).fetchone()
            if legacy:
                continue
            inserted = db.execute(
                "INSERT OR IGNORE INTO admission (booking_id, pin) VALUES (?, ?)",
                (booking["id"], pin))
            if inserted.rowcount:
                break
    db.execute("UPDATE bookings SET state='paid' WHERE id=?", (booking["id"],))

def door_allows(db, pin, now):
    ticket = db.execute("""UPDATE admission SET used=1 WHERE pin=? AND used=0
        AND booking_id IN (SELECT id FROM bookings WHERE state='paid' AND starts<=? AND ends>?)""",
        (pin, now, now))
    if ticket.rowcount:
        return True
    return db.execute("""SELECT 1 FROM bookings
        WHERE state='paid' AND pin=? AND starts<=? AND ends>?""",
        (pin, now, now)).fetchone() is not None

def cancel(db, booking, now):
    if now >= booking["starts"]:
        raise ValueError("時段開始後無法在此取消")
    db.execute("UPDATE bookings SET state='cancelled', pin=NULL WHERE id=?", (booking["id"],))

TABLE_OPTIONS = "".join(
    f'<option value="{desk}">第 {desk} 桌（最多 {capacity} 位）</option>'
    for desk, capacity in TABLES.items()
)

HOME = f"""<h2>預約桌位</h2>
<form method=post action=/reserve>
<label>桌號 <select name=desk>{TABLE_OPTIONS}</select></label>
<label>開始時間（台灣） <input required name=start type=datetime-local></label>
<label>時數 <input required name=hours type=number min=1 max=4 value=2></label>
<label>入場人數 <input required name=guests type=number min=1 max=4 value=2></label>
<button>保留時段</button></form>
<h2>模擬店門</h2><p>付款完成後，訂單頁會自動顯示依入場人數顯示六位入場碼，每位一組。這裡模擬客人在店門口輸入收到的碼。</p><form method=post action=/door>
<label>訂單上的六位入場碼 <input required name=pin inputmode=numeric pattern="[0-9]{6}"></label>
<button>驗證門禁</button></form>"""

class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        # Booking URLs carry access credentials. Log the request outcome only.
        self.log_message("HTTP response %s (%s bytes)", code, size)

    def page(self, content, status=200):
        body = ("""<!doctype html><html lang=zh-Hant><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>桌由預約原型</title><style>
body{background:#f6f4eb;color:#17312b;font:17px system-ui;max-width:38rem;margin:3rem auto;padding:0 1rem}
form{background:white;border-radius:1rem;padding:1rem;margin:1rem 0}label{display:block;margin:.7rem 0}
input,select,button{font:inherit;padding:.4rem}button{background:#175746;color:white;border:0;border-radius:.4rem}
a{color:#175746}</style><h1>桌由</h1>
<p>本機測試。每桌每小時 NT$200。付款、退款與門禁皆為模擬。</p>"""
                + content + '<p><a href="/">回首頁</a></p></html>').encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, identifier):
        self.send_response(303)
        self.send_header("Location", "/booking/" + identifier)
        self.end_headers()

    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    def handle_request(self, post):
        parts = urlsplit(self.path).path.strip("/").split("/")
        try:
            data = {}
            if post:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 <= size <= 4096:
                    raise ValueError("表單格式不正確")
                data = parse_qs(self.rfile.read(size).decode())
            with transaction() as db:
                now = int(datetime.now(TAIPEI).timestamp())
                if not post and parts == [""]:
                    content = HOME
                elif post and parts == ["reserve"]:
                    start = datetime.strptime(data["start"][0], "%Y-%m-%dT%H:%M")
                    identifier = reserve(db, int(data["desk"][0]),
                        int(start.replace(tzinfo=TAIPEI).timestamp()), int(data["hours"][0]), now, int(data.get("guests", ["4"])[0]))
                    db.commit()
                    return self.redirect(identifier)
                elif post and parts == ["door"]:
                    content = "<p>允許進入</p>" if door_allows(db, data["pin"][0], now) else "<p>無法進入</p>"
                elif len(parts) >= 2 and parts[0] == "booking":
                    booking = db.execute("SELECT * FROM bookings WHERE id=?", (parts[1],)).fetchone()
                    if booking is None:
                        return self.page("<p>查無訂單</p>", 404)
                    if post and parts[2:] in (["pay"], ["cancel"]):
                        action = pay if parts[2] == "pay" else cancel
                        action(db, booking, now)
                        db.commit()
                        return self.redirect(booking["id"])
                    if post or len(parts) != 2:
                        return self.page("<p>找不到頁面</p>", 404)
                    content = self.booking_page(db, booking, now)
                else:
                    return self.page("<p>找不到頁面</p>", 404)
                db.commit()
            self.page(content)
        except (ValueError, KeyError) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "缺少表單資料"
            self.page(f"<p>{escape(message)}</p>", 400)

    @staticmethod
    def booking_page(db, booking, now):
        start = datetime.fromtimestamp(booking["starts"], TAIPEI).strftime("%m/%d %H:%M")
        end = datetime.fromtimestamp(booking["ends"], TAIPEI).strftime("%m/%d %H:%M")
        path = "/booking/" + booking["id"]
        state = booking["state"]
        status = {"held": "待付款", "paid": "已模擬付款", "cancelled": "已取消"}[state]
        if state == "held" and now >= booking["expires"]:
            status = "保留已失效"
        content = f'<h2>{status}</h2><p>第 {booking["desk"]} 桌 · {booking["guests"]} 位 · {start} 到 {end} · NT${booking["amount"]}</p>'
        if status == "待付款":
            content += f'<form method=post action="{path}/pay"><button>模擬付款成功</button></form>'
        if state == "paid" and now < booking["ends"]:
            tickets = db.execute("SELECT pin, used FROM admission WHERE booking_id=? ORDER BY rowid",
                                 (booking["id"],)).fetchall()
            if booking["pin"]:
                content += f'<p>舊訂單入場碼 <strong>{booking["pin"]}</strong></p>'
            for number, ticket in enumerate(tickets, 1):
                label = "已報到" if ticket["used"] else "未報到"
                content += f'<p>第 {number} 位入場碼 <strong>{ticket["pin"]}</strong> · {label}</p>'
        if state != "cancelled" and now < booking["starts"] and status != "保留已失效":
            content += f'<form method=post action="{path}/cancel"><button>取消預約</button></form>'
        return content

if __name__ == "__main__":
    setup()
    print("http://127.0.0.1:8000", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()

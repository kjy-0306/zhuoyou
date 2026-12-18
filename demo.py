"""Local-only reservation, payment and door access demonstration."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from secrets import randbelow, token_urlsafe
import sqlite3
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
import webbrowser

DATABASE = Path(__file__).with_name("demo.sqlite3")
FRONTEND = Path(__file__).with_name("frontend")
TAIPEI = timezone(timedelta(hours=8))
RATE_PER_PERSON = int(os.environ.get("ZHUOYOU_RATE_PER_PERSON", "50"))
if RATE_PER_PERSON <= 0:
    raise ValueError("ZHUOYOU_RATE_PER_PERSON 必須為正整數")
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
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS bookings (
            id TEXT PRIMARY KEY, desk INTEGER, starts INTEGER, ends INTEGER,
            amount INTEGER, expires INTEGER, state TEXT, pin TEXT
        )""")

        columns = {column[1] for column in db.execute("PRAGMA table_info(bookings)")}
        if "guests" not in columns:
            db.execute("ALTER TABLE bookings ADD COLUMN guests INTEGER NOT NULL DEFAULT 4")
        if "rate_per_person" not in columns:
            db.execute("ALTER TABLE bookings ADD COLUMN rate_per_person INTEGER")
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
    amount = RATE_PER_PERSON * guests * hours
    db.execute("""INSERT INTO bookings
        (id, desk, starts, ends, amount, expires, state, guests, rate_per_person)
        VALUES (?, ?, ?, ?, ?, ?, 'held', ?, ?)""",
        (identifier, desk, starts, ends, amount, min(now + 600, starts), guests, RATE_PER_PERSON))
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
    f'<option value="{desk}" data-capacity="{capacity}">第 {desk} 桌 · {capacity} 人桌</option>'
    for desk, capacity in TABLES.items()
)

HOME = f"""<section class="hero">
<div>
  <p class="eyebrow">新竹 · 24 小時自助桌遊與麻將空間（規劃中）</p>
  <h1>隨時相聚，<br>自在開桌。</h1>
  <p class="intro">選擇桌位、時間和人數，線上完成預約。預約付款後，每位玩家取得自己的入場憑證。</p>
  <a class="button hero-button" href="#reserve">開始預約 <span aria-hidden="true">↗</span></a>
</div>
<div class="hero-facts">
  <div><strong>3</strong><span>張四人桌</span></div>
  <div><strong>5</strong><span>張雙人桌</span></div>
  <div><strong>24h</strong><span>規劃營業時間</span></div>
</div>
</section>
<div class="section-heading" id="reserve">
  <h2>預約桌位</h2>
  <p>試算價格 NT$ {RATE_PER_PERSON}／人／小時</p>
</div>
<form method="post" action="/reserve" id="reservation" class="card reservation">
  <div class="fields">
    <label>桌位 <select name="desk" id="desk">{TABLE_OPTIONS}</select></label>
    <label>開始時間（台灣） <input required name="start" id="start" type="datetime-local"></label>
    <label>預約時數 <input required name="hours" id="hours" type="number" min="1" max="4" value="2"></label>
    <label>入場人數 <input required name="guests" id="guests" type="number" min="1" max="4" value="2"></label>
    <p class="hint" id="capacity">這張桌位最多 4 人，預約保留最多 10 分鐘。</p>
  </div>
  <div class="quote" data-rate="{RATE_PER_PERSON}" aria-live="polite">
    <p>預估總金額</p>
    <strong id="quote-amount">NT$ {RATE_PER_PERSON * 4:,}</strong>
    <p id="quote-breakdown">{RATE_PER_PERSON} 元 × 2 人 × 2 小時</p>
    <button type="submit">保留時段 <span aria-hidden="true">→</span></button>
    <p class="hint">測試計費，實際費率與桌位待店面確定。</p>
  </div>
</form>
<section id="door">
  <div class="section-heading"><h2>模擬入場</h2></div>
  <form class="card access-card" method="post" action="/door">
    <p>模擬付款後，每位玩家可在訂單頁取得六位數入場碼。預約期間可在這裡驗證，每組新碼限使用一次。</p>
    <label>入場碼 <input required name="pin" inputmode="numeric" pattern="[0-9]{{6}}" maxlength="6" placeholder="000000"></label>
    <button type="submit">驗證入場碼</button>
  </form>
</section>"""

class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        # Booking URLs carry access credentials. Log the request outcome only.
        self.log_message("HTTP response %s (%s bytes)", code, size)

    def page(self, content, status=200):
        body = ("""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>桌由 Zhuoyou｜自助桌遊預約</title>
<link rel="stylesheet" href="/assets/style.css"><script src="/assets/booking.js" defer></script>
</head><body><header class="header">
<a class="brand" href="/"><strong>桌由</strong><span>ZHUOYOU</span></a>
<nav aria-label="主要導覽"><a href="/#reserve">預約桌位</a><a href="/#door">模擬入場</a></nav>
</header><main><div class="demo-banner">本機測試版 · 付款、退款及門禁均為模擬</div>"""
                + content + '</main><footer><a href="/">桌由 Zhuoyou</a><span>新竹市 · 店面籌備中</span></footer></body></html>').encode()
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
        if not post and parts in (["assets", "style.css"], ["assets", "booking.js"]):
            asset = FRONTEND / parts[1]
            body = asset.read_bytes()
            content_type = "text/css" if parts[1].endswith(".css") else "text/javascript"
            self.send_response(200)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
            return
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
                    result = "允許進入" if door_allows(db, data["pin"][0], now) else "無法進入"
                    content = f'<section class="card result"><h1>{result}</h1><p><a href="/#door">返回入場驗證</a></p></section>'
                elif len(parts) >= 2 and parts[0] == "booking":
                    booking = db.execute("SELECT * FROM bookings WHERE id=?", (parts[1],)).fetchone()
                    if booking is None:
                        return self.page('<section class="card result"><h1>查無訂單</h1><a href="/">回首頁</a></section>', 404)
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
            self.page(f'<section class="card result"><h1>請確認預約資料</h1><p>{escape(message)}</p><a href="/#reserve">返回預約</a></section>', 400)

    @staticmethod
    def booking_page(db, booking, now):
        start = datetime.fromtimestamp(booking["starts"], TAIPEI).strftime("%m/%d %H:%M")
        end = datetime.fromtimestamp(booking["ends"], TAIPEI).strftime("%m/%d %H:%M")
        path = "/booking/" + booking["id"]
        state = booking["state"]
        status = {"held": "待付款", "paid": "已模擬付款", "cancelled": "已取消"}[state]
        if state == "held" and now >= booking["expires"]:
            status = "保留已失效"
        rate = booking["rate_per_person"]
        hours = (booking["ends"] - booking["starts"]) // 3600
        breakdown = f'NT$ {rate} × {booking["guests"]} 人 × {hours} 小時' if rate is not None else "原訂單金額"
        content = f"""<section class="card result">
        <p class="eyebrow">預約詳情</p><h1>{status}</h1>
        <dl class="details">
          <div><dt>桌位</dt><dd>第 {booking["desk"]} 桌</dd></div>
          <div><dt>入場人數</dt><dd>{booking["guests"]} 位</dd></div>
          <div><dt>預約時段（台灣）</dt><dd>{start} 至 {end}</dd></div>
          <div><dt>費用明細</dt><dd>{breakdown}</dd></div>
        </dl><p class="total">NT$ {booking["amount"]:,}</p>"""
        if status == "待付款":
            expires = datetime.fromtimestamp(booking["expires"], TAIPEI).strftime("%H:%M")
            content += f'<p>請於台灣時間 {expires} 前完成模擬付款。</p><form method="post" action="{path}/pay"><button>模擬付款成功</button></form>'
        if state == "paid" and now < booking["ends"]:
            tickets = db.execute("SELECT pin, used FROM admission WHERE booking_id=? ORDER BY rowid",
                                 (booking["id"],)).fetchall()
            if booking["pin"]:
                content += f'<p>舊訂單入場碼 <strong>{booking["pin"]}</strong></p>'
            for number, ticket in enumerate(tickets, 1):
                label = "已報到" if ticket["used"] else "未報到"
                content += f'<div class="ticket"><span>第 {number} 位</span><strong>{ticket["pin"]}</strong><span>{label}</span></div>'
        if state != "cancelled" and now < booking["starts"] and status != "保留已失效":
            content += f'<form method="post" action="{path}/cancel"><button class="secondary">取消預約</button></form>'
        return content + '<p><a href="/">回首頁</a></p></section>'

def run_server(open_browser=False):
    url = "http://127.0.0.1:8000"
    setup()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 8000), Handler)
    except OSError:
        # The desktop shortcut can also reopen an already running demo.
        if open_browser:
            try:
                with urlopen(url, timeout=2) as response:
                    is_demo = "桌由 Zhuoyou｜自助桌遊預約".encode() in response.read()
            except OSError:
                is_demo = False
            if is_demo:
                webbrowser.open(url)
                return
        raise
    with server:
        print(url, flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n桌由測試網站已關閉。", flush=True)


if __name__ == "__main__":
    run_server(open_browser="--open" in sys.argv)

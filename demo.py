"""Run the Zhuoyou local booking and owner portal."""

import argparse
from collections import defaultdict, deque
from datetime import datetime
from email import policy
from email.parser import BytesParser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
from threading import Lock
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
import webbrowser

import matching
import match_views
import store
import receipt_ocr
import views
import payment_simulator

DATABASE = Path(__file__).with_name("demo.sqlite3")
FRONTEND = Path(__file__).with_name("frontend")
ASSETS = {"style.css": "text/css; charset=utf-8", "booking.js": "text/javascript; charset=utf-8",
          "matching.js": "text/javascript; charset=utf-8", "dashboard.js": "text/javascript; charset=utf-8",
          "lounge.png": "image/png"}
attempts = defaultdict(deque)
attempts_lock = Lock()
ADMIN_SIMULATION_KEY = secrets.token_bytes(32)


def setup():
    store.setup(DATABASE)


def html(content, status=200):
    return status, content.encode(), {"Content-Type": "text/html; charset=utf-8"}


def redirect(location, cookie=None):
    headers = {"Location": location}
    if cookie:
        headers["Set-Cookie"] = cookie
    return 303, b"", headers


def json_response(content, status=200):
    return status, json.dumps(content, ensure_ascii=False).encode(), {"Content-Type": "application/json; charset=utf-8"}


def rate_limit(scope, client, now, limit, seconds):
    with attempts_lock:
        history = attempts[(scope, client)]
        while history and history[0] <= now - seconds:
            history.popleft()
        if len(history) >= limit:
            raise ValueError("操作太頻繁，請稍後再試")
        history.append(now)


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        # Never log bearer order URLs or submitted transfer details.
        self.log_message("HTTP response %s", code)

    def send(self, result):
        status, body, headers = result
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # Keep referrers within the local site and preserve Origin on browser form POSTs.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    def local_origin(self, post):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "")
        if host not in hosts:
            raise ValueError("請使用本機網站網址")
        if post and (self.headers.get("Sec-Fetch-Site") == "cross-site" or
                     self.headers.get("Origin", f"http://{host}") not in {f"http://{name}" for name in hosts}):
            raise ValueError("無效的表單來源")

    def form(self):
        size = int(self.headers.get("Content-Length", "0"))
        content_type = self.headers.get("Content-Type", "application/x-www-form-urlencoded")
        multipart = content_type.lower().startswith("multipart/form-data")
        limit = store.MAX_PROOF + 65536 if multipart else 32768
        if not 0 <= size <= limit:
            raise ValueError("表單內容過大或格式不正確")
        body = self.rfile.read(size)
        if not multipart:
            return {key: values[0] for key, values in parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=50).items()}, b""
        message = BytesParser(policy=policy.default).parsebytes(
            ("Content-Type: " + content_type + "\r\nMIME-Version: 1.0\r\n\r\n").encode() + body)
        values, proof = {}, b""
        if not message.is_multipart():
            raise ValueError("上傳格式不正確")
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            data = part.get_payload(decode=True) or b""
            if name == "proof":
                if proof:
                    raise ValueError("每張付款單僅接受一張圖片")
                proof = data
            elif name:
                if len(data) > 4096 or name in values or len(values) >= 30:
                    raise ValueError("上傳表單格式不正確")
                values[name] = data.decode("utf-8")
        return values, proof

    def handle_request(self, post):
        parsed = urlsplit(self.path)
        parts = parsed.path.strip("/").split("/")
        try:
            self.local_origin(post)
            if not post and len(parts) == 2 and parts[0] == "assets" and parts[1] in ASSETS:
                return self.send((200, (FRONTEND / parts[1]).read_bytes(), {"Content-Type": ASSETS[parts[1]]}))
            values, proof = self.form() if post else ({key: value[0] for key, value in parse_qs(parsed.query).items()}, b"")
            now = int(datetime.now(store.TAIPEI).timestamp())
            with store.transaction(DATABASE) as db:
                if parts[0] == "admin":
                    result = self.admin_route(db, parts[1:], post, values, now)
                else:
                    result = self.customer_route(db, parts, post, values, proof, now)
            if isinstance(result, receipt_ocr.ReceiptReview):
                result = self.review_receipt(result)
            self.send(result)
        except (ValueError, KeyError, UnicodeError) as exc:
            message = str(exc) if not isinstance(exc, KeyError) else "缺少必要資料"
            if parts in (["api", "availability"], ["api", "day-availability"], ["api", "test-payment-notification"]):
                return self.send(json_response({"error": message}, 400))
            if parts[:1] == ["admin"]:
                back = f"/admin/booking/{parts[2]}" if len(parts) >= 3 and parts[1] == "booking" else "/admin"
            elif len(parts) >= 2 and parts[0] == "booking":
                back = f"/booking/{parts[1]}"
            elif parts[:1] == ["match"]:
                back = "/match"
            else:
                back = "/#booking"
            body = f'<section class="shell inner-page narrow"><div class="panel"><h1>請確認操作</h1>{views.alert(message, "error")}<a class="btn outline" href="{views.e(back)}">返回上一頁</a></div></section>'
            self.send(html(views.layout(body, "請確認操作"), 400))

    def customer_route(self, db, parts, post, values, proof, now):
        if post and parts == ["api", "test-payment-notification"]:
            key = os.environ.get("ZHUOYOU_TEST_PAYMENT_SECRET", "").encode("utf-8")
            if not key:
                return json_response({"error": "未啟用外部測試通知"}, 404)
            updated = payment_simulator.receive(db, values, key, now)
            return json_response({"verified": True, "updated": updated, "mode": "test"})
        if not post and parts == [""]:
            return html(views.home(store.settings(db)))
        if parts[:1] == ["match"]:
            return self.match_route(db, parts[1:], post, values, now)
        if not post and parts == ["info"]:
            return html(views.info(store.settings(db)))
        if not post and parts == ["lookup"]:
            return html(views.lookup())
        if post and parts == ["lookup"]:
            rate_limit("lookup", self.client_address[0], now, 20, 300)
            order_no = values.get("order_no", "").strip().upper()
            phone = store.normalize_phone(values.get("phone", ""))
            row = db.execute("SELECT id,phone FROM bookings WHERE order_no=?", (order_no,)).fetchone()
            if phone and row and phone == store.normalize_phone(row["phone"]):
                return redirect("/booking/" + row["id"])
            return html(views.lookup("查無符合的預約資料"), 404)
        if not post and parts == ["api", "availability"]:
            cfg = store.settings(db)
            tables = store.availability(db, cfg, store.parse_time(values.get("start", "")), values.get("hours"), values.get("guests"), now)
            return json_response({"tables": tables, "rate": int(cfg["rate"]), "mode": cfg["mode"]})
        if not post and parts == ["api", "day-availability"]:
            cfg = store.settings(db)
            slots = store.day_availability(db, cfg, values.get("day", ""),
                                            values.get("hours"), values.get("guests"), now)
            return json_response({"slots": slots, "mode": cfg["mode"]})
        if post and parts == ["reserve"]:
            rate_limit("reserve", self.client_address[0], now, 25, 600)
            existing = store.prior_reservation(db, *store.reservation_request(values))
            if existing:
                return redirect("/booking/" + existing)
            # The server receives the exact quoted amount and independently calculates it.
            if values.get("match_id") or values.get("match_token"):
                identifier = matching.reserve_group(db, values, now)
            else:
                identifier = store.reserve(db, values, now)
            return redirect("/booking/" + identifier)
        if len(parts) >= 2 and parts[0] == "booking":
            identifier = parts[1]
            booking = store.get_booking(db, identifier)
            if not post and len(parts) == 2:
                return html(views.booking_page(db, booking, now))
            if not post and parts[2:] == ["status"]:
                late_reportable = [payment["id"] for payment in store.payments(db, identifier)
                                   if store.can_report_late(booking, payment, now)]
                return json_response({"version": store.order_version(db, booking, now),
                                      "payment_countdowns": store.payment_countdowns(db, booking, now),
                                      "late_reportable": late_reportable})
            if post and parts[2:] == ["cancel"]:
                store.cancel(db, identifier, now)
            elif post and len(parts) == 4 and parts[2] in ("report", "late-report"):
                store.report_transfer(db, identifier, parts[3], values, proof, now, late=parts[2] == "late-report")
            elif post and parts[2:] == ["extra"]:
                store.add_guests(db, identifier, values.get("count"), now)
            elif post and parts[2:] == ["attendance"]:
                store.record_attendance(db, identifier, values.get("count"), "", now, observed=False)
            elif post and parts[2:] == ["ticket"]:
                store.check_in_ticket(db, identifier, values.get("pin", ""), now)
            elif post and parts[2:] == ["checkout"]:
                if values.get("cleaned") != "yes":
                    raise ValueError("請先確認離場須知")
                store.checkout(db, identifier, now)
            else:
                return html(views.layout(views.alert("找不到頁面", "error")), 404)
            return redirect("/booking/" + identifier)
        # The original anonymous /pay and /door routes cannot authorize payment or admission.
        return html(views.layout('<section class="shell inner-page narrow"><h1>找不到頁面</h1><a href="/">返回首頁</a></section>'), 404)

    def match_route(self, db, parts, post, values, now):
        if not parts and not post:
            return html(match_views.match_list(db, now, values.get("kind")))
        if parts == ["create"] and post:
            rate_limit("match-create", self.client_address[0], now, 12, 600)
            group_id, token = matching.create_group(db, values, now)
            return redirect(f"/match/{group_id}/manage/{token}")
        if parts:
            group_id = parts[0]
            group = matching.get_group(db, group_id)
            if len(parts) == 1 and not post:
                return html(match_views.group_page(db, group, now))
            if parts[1:] == ["join"] and post:
                rate_limit("match-join", self.client_address[0], now, 20, 600)
                token = matching.join_group(db, group_id, values, now)
                return redirect(f"/match/{group_id}/manage/{token}")
            if len(parts) >= 3 and parts[1] == "manage":
                token = parts[2]
                path = f"/match/{group_id}/manage/{token}"
                if len(parts) == 3 and not post:
                    member = matching.member_by_token(db, group_id, token)
                    return html(match_views.group_page(db, group, now, member, token))
                if parts[3:] == ["leave"] and post:
                    matching.leave_group(db, group_id, token)
                    return redirect(path)
                if parts[3:] == ["ticket"] and post:
                    rate_limit("match-ticket", self.client_address[0], now, 30, 60)
                    matching.check_in_member(db, group_id, token, values.get("pin", ""), now)
                    return redirect(path)
                if parts[3:] == ["reserve"] and not post:
                    context = matching.booking_context(db, group_id, token, now)
                    return html(views.home(store.settings(db), context))
        return html(views.layout(views.alert("找不到揪團頁面", "error")), 404)

    def admin_route(self, db, parts, post, values, now):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        token = cookie["zhuoyou_admin"].value if "zhuoyou_admin" in cookie else ""
        session = store.session(db, token, now) if token else None
        if not store.admin_exists(db):
            if post and parts == ["setup"]:
                password = values.get("password", "")
                if password != values.get("confirm"):
                    raise ValueError("兩次密碼不一致")
                store.create_admin(db, password)
                return self.admin_session(db, password, now)
            return html(views.admin_login(setup=True, minimum=store.admin_password_minimum(db)))
        if not session:
            if post and parts == ["login"]:
                rate_limit("admin_login", self.client_address[0], now, 8, 300)
                try:
                    return self.admin_session(db, values.get("password", ""), now)
                except ValueError as exc:
                    return html(views.admin_login(message=str(exc)), 403)
            return html(views.admin_login(), 403 if post else 200)
        csrf = session["csrf"]
        if post and not hmac.compare_digest(values.get("csrf", "").encode("utf-8"), csrf.encode("utf-8")):
            raise ValueError("表單驗證失效，請重新載入管理頁")
        if post and parts == ["logout"]:
            db.execute("DELETE FROM admin_sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))
            return redirect("/admin", "zhuoyou_admin=; Path=/admin; Max-Age=0; HttpOnly; SameSite=Strict")
        if parts == ["password"]:
            if post:
                rate_limit("admin_password", self.client_address[0], now, 8, 300)
                password = values.get("password", "")
                if password != values.get("confirm", ""):
                    raise ValueError("兩次新密碼不一致")
                store.change_admin_password(db, values.get("current_password", ""), password)
                return redirect("/admin", "zhuoyou_admin=; Path=/admin; Max-Age=0; HttpOnly; SameSite=Strict")
            return html(views.admin_password(csrf, store.admin_password_minimum(db)))
        if not post and not parts:
            return html(views.admin_dashboard(db, csrf, now, values.get("filter", "all"), values.get("mode"),
                values.get("q", ""), values.get("day", ""), values.get("page", "1")))
        if parts == ["settings"]:
            if post:
                store.save_settings(db, values)
                return redirect("/admin/settings")
            return html(views.admin_settings(store.settings(db), csrf))
        if parts == ["schedule"]:
            if post:
                store.create_table_block(db, values, now)
                day = store.taipei_time(store.parse_time(values["starts"]), "%Y-%m-%d")
                return redirect(f"/admin/schedule?day={day}&mode={values['mode']}")
            return html(views.admin_schedule(db, now, values.get("day"), values.get("mode"), csrf))
        if post and len(parts) == 3 and parts[:2] == ["schedule", "release"]:
            block = store.release_table_block(db, parts[2], now)
            selected_day = store.parse_time(values["day"] + "T00:00") if values.get("day") else block["starts"]
            day = store.taipei_time(selected_day, "%Y-%m-%d")
            return redirect(f"/admin/schedule?day={day}&mode={block['mode']}")
        if parts == ["codes"]:
            if post:
                store.set_daily_code(db, values.get("day", ""), values.get("mode", ""), values.get("code", "").strip())
                return redirect("/admin/codes")
            return html(views.admin_codes(db, csrf, now))
        if not post and parts == ["reconciliation"]:
            return html(views.admin_reconciliation(db, now, values.get("day"), values.get("mode")))
        if not post and parts == ["reconciliation.csv"]:
            body, filename = views.reconciliation_csv(db, now, values.get("day"), values.get("mode"))
            return 200, body, {"Content-Type": "text/csv; charset=utf-8",
                               "Content-Disposition": f'attachment; filename="{filename}"'}
        if len(parts) >= 2 and parts[0] == "booking":
            identifier = parts[1]
            booking = store.get_booking(db, identifier)
            if not post and len(parts) == 2:
                return html(views.admin_booking(db, booking, csrf, now))
            if post and len(parts) == 4 and parts[2] == "receipt-review":
                rate_limit("receipt-review", self.client_address[0], now, 10, 600)
                payment = store.get_payment(db, identifier, parts[3])
                if payment["status"] not in ("review", "late_review") or not payment["proof"]:
                    raise ValueError("僅能辨識待核對的匯款截圖")
                return receipt_ocr.ReceiptReview(identifier, payment["proof"], payment["proof_type"],
                    payment["amount"], payment["guests"], payment["reported_amount"], payment["last_five"],
                    booking["bank_account"] if booking["mode"] == "live" else "")
            if not post and len(parts) == 4 and parts[2] == "proof":
                payment = store.get_payment(db, identifier, parts[3])
                if not payment["proof"] or payment["proof_type"] not in ("image/png", "image/jpeg", "image/webp"):
                    return html(views.layout(views.alert("沒有可查看的匯款截圖")), 404)
                return 200, payment["proof"], {"Content-Type": payment["proof_type"], "Content-Disposition": "inline"}
            if post and len(parts) == 4 and parts[2] == "approve":
                store.approve(db, identifier, parts[3], values, now)
            elif post and len(parts) == 4 and parts[2] == "simulate-payment":
                payment = store.get_payment(db, identifier, parts[3])
                notice = payment_simulator.notification(payment, ADMIN_SIMULATION_KEY)
                payment_simulator.receive(db, notice, ADMIN_SIMULATION_KEY, now)
            elif post and len(parts) == 4 and parts[2] == "reject":
                store.reject(db, identifier, parts[3], values.get("reason", ""), now)
            elif post and parts[2:] == ["attendance"]:
                store.record_attendance(db, identifier, values.get("count"), values.get("note", ""), now, observed=True)
            elif post and parts[2:] == ["cancel"]:
                store.cancel(db, identifier, now, admin=True, reason=values.get("reason", ""))
            elif post and len(parts) == 4 and parts[2] == "refund":
                store.record_refund(db, identifier, parts[3], values, now)
            elif post and len(parts) == 4 and parts[2] == "exception":
                store.record_payment_exception(db, identifier, parts[3], values, now)
            elif post and len(parts) == 4 and parts[2] == "exception-refund":
                store.record_exception_refund(db, identifier, parts[3], values, now)
            else:
                return html(views.layout(views.alert("找不到管理頁面"), admin=True), 404)
            return redirect("/admin/booking/" + identifier)
        return html(views.layout(views.alert("找不到管理頁面"), admin=True), 404)

    @staticmethod
    def review_receipt(receipt):
        # The uploaded image is processed after the authenticated database transaction closes.
        try:
            lines = receipt_ocr.recognize(receipt.proof, receipt.proof_type)
            comparisons = receipt_ocr.compare_receipt(lines, receipt.expected_amount,
                receipt.reported_amount, receipt.last_five, receipt.bank_account)
            return html(views.receipt_review(receipt, lines, comparisons))
        except ValueError as exc:
            return html(views.receipt_review(receipt, [], [], str(exc)))

    @staticmethod
    def admin_session(db, password, now):
        token = store.login(db, password, now)
        return redirect("/admin", f"zhuoyou_admin={token}; Path=/admin; Max-Age=28800; HttpOnly; SameSite=Strict")


def run_server(open_browser=False, port=8000, database=None):
    global DATABASE
    if database is not None:
        DATABASE = Path(database).expanduser().resolve()
    url = f"http://127.0.0.1:{port}"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        if open_browser and database is None and port != 0:
            try:
                with urlopen(url, timeout=2) as response:
                    is_demo = "桌由".encode() in response.read()
            except OSError:
                is_demo = False
            if is_demo:
                webbrowser.open(url)
                return
        raise
    with server:
        setup()
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"顧客網站 {url}\n管理後台 {url}/admin", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n桌由網站已關閉。", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="啟動桌由本機測試網站")
    parser.add_argument("--open", action="store_true", help="開啟瀏覽器")
    parser.add_argument("--port", type=int, default=8000, help="本機連接埠（0 代表自動選擇）")
    parser.add_argument("--database", type=Path, help="指定 SQLite 資料庫路徑")
    args = parser.parse_args(sys.argv[1:])
    if not 0 <= args.port <= 65535:
        parser.error("連接埠須介於 0 與 65535")
    run_server(open_browser=args.open, port=args.port, database=args.database)

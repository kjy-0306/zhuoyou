"""Run the isolated Zhuoyou acceptance site behind Render's HTTPS proxy."""

import base64
from hmac import compare_digest
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import demo
import store


class PreviewHandler(demo.Handler):
    timeout = 15

    def handle_request(self, post):
        if not post and self.path == "/healthz":
            headers = {"Content-Type": "text/plain"}
            revision = os.environ.get("RENDER_GIT_COMMIT", "")
            if re.fullmatch(r"[0-9a-f]{40}", revision):
                headers["X-Zhuoyou-Revision"] = revision
            return self.send((200, b"OK", headers))
        if self.headers.get("Host", "").lower() != self.server.external_host:
            return self.send((400, b"Invalid hostname", {"Content-Type": "text/plain"}))
        credential = self.headers.get("Authorization", "").encode("utf-8")
        if not compare_digest(credential, self.server.access_header):
            return self.send((401, b"Enter your preview credentials.", {
                "Content-Type": "text/plain",
                "WWW-Authenticate": 'Basic realm="Zhuoyou test preview"',
            }))
        return super().handle_request(post)

    def local_origin(self, post):
        if post and (self.headers.get("Sec-Fetch-Site") == "cross-site"
                     or self.headers.get("Origin") != f"https://{self.server.external_host}"):
            raise ValueError("無效的表單來源")

    def admin_route(self, db, parts, post, values, now):
        if post and parts == ["settings"] and values.get("mode", "test") != "test":
            raise ValueError("線上驗收站僅提供測試模式")
        return super().admin_route(db, parts, post, values, now)

    def send_header(self, keyword, value):
        if keyword.lower() == "set-cookie":
            value += "; Secure"
        super().send_header(keyword, value)

    def end_headers(self):
        self.send_header("X-Robots-Tag", "noindex")
        super().end_headers()


def main():
    external_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").lower()
    access_password = os.environ.get("ZHUOYOU_PREVIEW_PASSWORD", "")
    admin_password = os.environ.get("ZHUOYOU_PREVIEW_ADMIN_PASSWORD", "")
    if not re.fullmatch(r"[a-z0-9-]+\.onrender\.com", external_host):
        raise SystemExit("Set the Render service hostname before running this preview.")
    if (min(len(access_password), len(admin_password)) < 16
            or access_password == admin_password):
        raise SystemExit("Set two distinct preview passwords of at least 16 characters.")
    if os.environ.get("ZHUOYOU_TEST_PAYMENT_SECRET"):
        raise SystemExit("External payment callbacks are disabled for the hosted preview.")

    port = int(os.environ.get("PORT", "10000"))
    with TemporaryDirectory(prefix="zhuoyou-render-") as directory:
        demo.DATABASE = Path(directory) / "acceptance.sqlite3"
        demo.setup()
        with store.transaction(demo.DATABASE) as db:
            store.create_admin(db, admin_password)

        with ThreadingHTTPServer(("0.0.0.0", port), PreviewHandler) as server:
            server.external_host = external_host
            server.access_header = b"Basic " + base64.b64encode(f"guest:{access_password}".encode("utf-8"))
            print(f"Zhuoyou test preview ready on port {port}", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    main()

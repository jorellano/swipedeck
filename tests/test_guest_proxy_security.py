"""Regression tests for share proxy hardening.

Covers:
- off-site or unsafe `next` values are replaced with /swipe/ in the login form
  and in the post-login redirect
- safe relative `next` values are kept
- `next` values are HTML-escaped in the login form
- the login page renders when a password is set
- a valid request path is forwarded to the configured upstream
- a malformed request path gets 400 and is not forwarded
"""

from __future__ import annotations

import http.server
import re
import shutil
import socket
import tempfile
import threading
import unittest
import urllib.parse
from dataclasses import replace
from pathlib import Path

from packages.core.config import load_config
from packages.proxy import guest_proxy

PASSWORD = "correct-horse"
BAD_NEXT = [
    "//evil.example",
    "/\\evil.example",
    "https://evil.example",
    "///evil.example",
    "/swipe/\r\nSet-Cookie: x=1",
    "/swipe/%0d%0aSet-Cookie:%20x=1",
]
GOOD_NEXT = ["/swipe/", "/swipe/?deck=abc&x=1"]
XSS_NEXT = ['/swipe/"><script>alert(1)</script>', '/swipe/?q="' + "'" + '><script>alert(1)</script>']


class _Recorder(http.server.BaseHTTPRequestHandler):
    hits: list = []

    def log_message(self, format, *args):
        return

    def do_GET(self):
        type(self).hits.append((self.server.server_address[1], self.path))
        body = b"<html><body>upstream</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def split(resp: bytes):
    head, _, body = resp.partition(b"\r\n\r\n")
    lines = head.decode("latin1").split("\r\n")
    return lines[0] if lines else "", lines[1:], body


class TestGuestProxySecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="gp-sec-"))
        cfg = load_config(
            env={
                "SWIPE_BACKEND": "home",
                "SWIPE_HOST": "127.0.0.1",
                "SWIPE_PORT": "0",
                "SWIPE_DATA_DIR": str(cls.work / "data"),
                "SWIPE_SITE_DIR": str(cls.work / "site"),
            },
            cwd=cls.work,
        )
        cls.up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), type("Up", (_Recorder,), {"hits": []}))
        cls.other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), type("Other", (_Recorder,), {"hits": []}))
        for s in (cls.up, cls.other):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cls.upstream = f"http://127.0.0.1:{cls.up.server_address[1]}"
        cls.gated_cfg = replace(cfg, guest_password_hash=guest_proxy.hash_password(PASSWORD), cookie_secret="cookie-secret")
        cls.open_cfg = cfg

    @classmethod
    def tearDownClass(cls):
        for s in (cls.up, cls.other):
            s.shutdown()
            s.server_close()
        shutil.rmtree(cls.work, ignore_errors=True)

    def setUp(self):
        # Start new proxy servers for each test so the login rate limit does not carry over.
        self.gated = guest_proxy.SwipeProxyServer(self.gated_cfg, upstream_url=self.upstream, mode="vote", bind_host="127.0.0.1", bind_port=0)
        self.open = guest_proxy.SwipeProxyServer(self.open_cfg, upstream_url=self.upstream, mode="vote", bind_host="127.0.0.1", bind_port=0)
        for p in (self.gated, self.open):
            threading.Thread(target=p.serve_forever, daemon=True).start()

    def tearDown(self):
        for s in (self.gated, self.open):
            s.shutdown()
            s.server_close()

    @staticmethod
    def raw(server, request: bytes) -> bytes:
        s = socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5)
        s.sendall(request)
        s.settimeout(5)
        out = b""
        try:
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                out += chunk
        except socket.timeout:
            pass
        s.close()
        return out

    def login(self, nxt: str, password: str = PASSWORD) -> bytes:
        body = urllib.parse.urlencode({"password": password, "next": nxt}).encode()
        head = (
            "POST /_auth/login HTTP/1.1\r\nHost: proxy\r\n"
            "Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        ).encode()
        return self.raw(self.gated, head + body)

    def get(self, server, path: str) -> bytes:
        req = f"GET {path} HTTP/1.1\r\nHost: proxy\r\nConnection: close\r\n\r\n"
        return self.raw(server, req.encode("latin1"))

    @staticmethod
    def locations(headers):
        return [h.split(":", 1)[1].strip() for h in headers if h.lower().startswith("location:")]

    def test_login_redirect_rejects_offsite_next(self):
        for nxt in BAD_NEXT:
            with self.subTest(next=nxt):
                status, headers, _ = split(self.login(nxt))
                self.assertTrue(status.startswith("HTTP/1.0 302"), f"status {status!r}")
                self.assertEqual(self.locations(headers), ["/swipe/"])
                injected = [h for h in headers if h.lower().startswith("set-cookie:") and "x=1" in h]
                self.assertEqual(injected, [], "the next value injected a response header")

    def test_login_redirect_keeps_relative_next(self):
        for nxt in GOOD_NEXT:
            with self.subTest(next=nxt):
                status, headers, _ = split(self.login(nxt))
                self.assertTrue(status.startswith("HTTP/1.0 302"), f"status {status!r}")
                self.assertEqual(self.locations(headers), [nxt])

    def failed_login_page(self, nxt: str) -> str:
        status, _, body = split(self.login(nxt, password="wrong-password"))
        text = body.decode("utf-8", "replace")
        self.assertTrue(status.startswith("HTTP/1.0 401"), f"login page did not render: {status!r}")
        self.assertIn('name="next"', text, "login page did not render the next field")
        return text

    def test_login_form_rejects_offsite_next(self):
        for nxt in BAD_NEXT:
            with self.subTest(next=nxt):
                values = re.findall(r'name="next" value="([^"]*)"', self.failed_login_page(nxt))
                self.assertEqual(values, ["/swipe/"])

    def test_login_form_keeps_relative_next(self):
        for nxt in GOOD_NEXT:
            with self.subTest(next=nxt):
                values = re.findall(r'name="next" value="([^"]*)"', self.failed_login_page(nxt))
                self.assertEqual(values, [nxt.replace("&", "&amp;")])

    def test_login_form_escapes_next(self):
        for nxt in XSS_NEXT:
            with self.subTest(next=nxt):
                text = self.failed_login_page(nxt)
                self.assertNotIn("<script>alert(1)</script>", text)
                self.assertNotIn('"><script>', text)
                values = re.findall(r'name="next" value="([^"]*)"', text)
                self.assertEqual(len(values), 1)
                self.assertNotIn('"', values[0])
                self.assertNotIn("'", values[0])
                self.assertNotIn("<", values[0])

    def test_login_form_drops_quote_breakout_next(self):
        # This value does not start with /. The proxy must replace it with /swipe/.
        text = self.failed_login_page('"><script>alert(1)</script>')
        self.assertNotIn("<script>alert(1)</script>", text)
        values = re.findall(r'name="next" value="([^"]*)"', text)
        self.assertEqual(values, ["/swipe/"])

    def test_login_page_renders_with_password_set(self):
        status, _, body = split(self.get(self.gated, "/swipe/?deck=abc&x=1"))
        text = body.decode("utf-8", "replace")
        self.assertTrue(status.startswith("HTTP/1.0 200"), f"login page did not render: {status!r}")
        self.assertIn("Enter password", text)
        values = re.findall(r'name="next" value="([^"]*)"', text)
        self.assertEqual(values, ["/swipe/?deck=abc&amp;x=1"])

    def test_upstream_forwards_valid_path(self):
        before = len(self.up.RequestHandlerClass.hits)
        status, _, _ = split(self.get(self.open, "/swipe/?deck=abc&x=1"))
        self.assertTrue(status.startswith("HTTP/1.0 200"), f"status {status!r}")
        new = self.up.RequestHandlerClass.hits[before:]
        self.assertEqual([h[1] for h in new], ["/swipe/?deck=abc&x=1"])

    def test_upstream_rejects_malformed_path(self):
        other_port = self.other.server_address[1]
        # Python collapses a leading // in the request line to /.
        # The encoded form /%2F... reaches the handler unchanged.
        bad = [
            f"//127.0.0.1:{other_port}/x",
            f"/%2F127.0.0.1:{other_port}/x",
            f"@127.0.0.1:{other_port}/x",
            f"http://127.0.0.1:{other_port}/x",
            "/\\evil/",
            "/swipe/%5Cevil",
        ]
        for path in bad:
            with self.subTest(path=path):
                other_before = len(self.other.RequestHandlerClass.hits)
                up_before = len(self.up.RequestHandlerClass.hits)
                status, _, _ = split(self.get(self.open, path))
                self.assertEqual(self.other.RequestHandlerClass.hits[other_before:], [], "request reached another host")
                forwarded = self.up.RequestHandlerClass.hits[up_before:]
                if path.startswith("//"):
                    for hit in forwarded:
                        self.assertTrue(hit[1].startswith("/127.0.0.1:"), f"unexpected upstream path {hit!r}")
                else:
                    self.assertTrue(status.startswith("HTTP/1.0 400"), f"{path!r} -> {status!r}")
                    self.assertEqual(forwarded, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

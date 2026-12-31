"""Regression tests for the pre-launch hardening.

Covers:
- API routes with no API key accept only direct loopback requests
- the share proxy refuses to start on a non-loopback address with no password
- a bad or negative Content-Length gets 400 from the share proxy
- a decoded space in the proxy request path gets 400
- a review link token is checked for the viewer page and the deck JSON
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

from packages.core.config import load_config
from packages.core.store import DeckStore
from packages.proxy import guest_proxy
from packages.server.app import create_server

REPO_ROOT = Path(__file__).resolve().parent.parent
API_KEY = "test-api-key-value"

DECK = {
    "id": "review-deck",
    "title": "Review Deck",
    "cards": [
        {"id": "c1", "label": "Card One"},
        {"id": "c2", "label": "Card Two"},
    ],
}
OTHER_DECK = dict(DECK, id="other-deck", title="Other Deck")

READ_PATHS = [
    "/api/decks",
    "/api/v1/decks",
    "/api/v1/decks/review-deck",
    "/api/picks/review-deck",
    "/api/v1/decks/review-deck/picks",
]


def lan_ip() -> str:
    """Return a non-loopback IPv4 address of this machine, or skip the test."""
    candidates = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            candidates.append(info[4][0])
    except socket.gaierror:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # no packet is sent
        candidates.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    for ip in candidates:
        if not ip.startswith("127."):
            return ip
    raise unittest.SkipTest("no non-loopback IPv4 address on this machine")


def http(url: str, method: str = "GET", headers=None, body: bytes | None = None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def raw_request(port: int, request: bytes) -> bytes:
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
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


class ServerBase(unittest.TestCase):
    host = "127.0.0.1"
    extra_env: dict = {}

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = {
            "SWIPE_BACKEND": "home",
            "SWIPE_HOST": self.host,
            "SWIPE_PORT": "0",
            "SWIPE_DATA_DIR": str(self.root / "data"),
            "SWIPE_SITE_DIR": str(self.root / "site"),
            "SWIPE_WEBHOOK_URL": "",
        }
        env.update(self.extra_env)
        self.cfg = load_config(env=env, cwd=self.root)
        self.store = DeckStore(self.cfg)
        self.store.create_deck(DECK)
        self.store.create_deck(OTHER_DECK)
        self.srv = create_server(self.cfg, store=self.store)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()


class TestApiReadsLoopbackOnly(ServerBase):
    def test_loopback_reads_without_key_still_work(self) -> None:
        for path in READ_PATHS:
            code, _ = http(f"http://127.0.0.1:{self.port}{path}")
            self.assertEqual(code, 200, path)

    def test_loopback_request_with_forwarding_header_is_denied(self) -> None:
        for name in ("X-Forwarded-For", "Forwarded", "X-Real-IP", "CF-Connecting-IP"):
            for path in READ_PATHS:
                code, _ = http(f"http://127.0.0.1:{self.port}{path}", headers={name: "203.0.113.9"})
                self.assertEqual(code, 401, f"{name} {path}")

    def test_loopback_request_with_public_host_header_is_denied(self) -> None:
        for path in READ_PATHS:
            code, _ = http(f"http://127.0.0.1:{self.port}{path}", headers={"Host": "decks.example.com"})
            self.assertEqual(code, 401, path)

    def test_viewer_and_confirm_are_not_affected(self) -> None:
        base = f"http://127.0.0.1:{self.port}"
        self.assertEqual(http(f"{base}/swipe/?deck=review-deck")[0], 200)
        self.assertEqual(http(f"{base}/swipe/decks/review-deck.json")[0], 200)
        body = json.dumps({"deck": "review-deck", "picks": {"yes": ["c1"], "no": ["c2"], "skip": []}}).encode()
        code, raw = http(
            f"{base}/swipe/api/confirm",
            method="POST",
            headers={"Content-Type": "application/json", "X-Forwarded-For": "203.0.113.9"},
            body=body,
        )
        self.assertEqual(code, 200, raw)


class TestApiReadsFromNetwork(ServerBase):
    host = "0.0.0.0"
    extra_env = {"SWIPE_API_ENABLED": "1"}

    def test_network_reads_without_key_are_denied(self) -> None:
        ip = lan_ip()
        for path in READ_PATHS:
            code, _ = http(f"http://{ip}:{self.port}{path}")
            self.assertEqual(code, 401, path)

    def test_network_writes_without_key_are_denied(self) -> None:
        ip = lan_ip()
        code, _ = http(
            f"http://{ip}:{self.port}/api/v1/decks",
            method="POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps(dict(DECK, id="network-deck")).encode(),
        )
        self.assertEqual(code, 401)
        self.assertIsNone(self.store.get_deck("network-deck"))
        code, _ = http(f"http://{ip}:{self.port}/api/v1/decks/review-deck", method="DELETE")
        self.assertEqual(code, 401)
        self.assertIsNotNone(self.store.get_deck("review-deck"))

    def test_network_viewer_and_confirm_still_work(self) -> None:
        ip = lan_ip()
        base = f"http://{ip}:{self.port}"
        self.assertEqual(http(f"{base}/swipe/?deck=review-deck")[0], 200)
        self.assertEqual(http(f"{base}/swipe/decks/review-deck.json")[0], 200)
        body = json.dumps({"deck": "review-deck", "picks": {"yes": ["c1"], "no": [], "skip": []}}).encode()
        code, raw = http(f"{base}/api/confirm", method="POST", headers={"Content-Type": "application/json"}, body=body)
        self.assertEqual(code, 200, raw)


class TestApiKeyStillControlsAccess(ServerBase):
    host = "0.0.0.0"
    extra_env = {
        "SWIPE_API_KEY_HASH": __import__("hashlib").sha256(API_KEY.encode()).hexdigest(),
        "SWIPE_API_ENABLED": "1",
    }

    def test_key_allows_network_reads_and_writes(self) -> None:
        ip = lan_ip()
        auth = {"Authorization": f"Bearer {API_KEY}"}
        for path in READ_PATHS:
            self.assertEqual(http(f"http://{ip}:{self.port}{path}", headers=auth)[0], 200, path)
            self.assertEqual(http(f"http://{ip}:{self.port}{path}")[0], 401, path)
        code, _ = http(
            f"http://{ip}:{self.port}/api/v1/decks/review-deck/links",
            method="POST",
            headers=dict(auth, **{"Content-Type": "application/json"}),
            body=b"{}",
        )
        self.assertEqual(code, 201)


class TestReviewLinks(ServerBase):
    def setUp(self) -> None:
        super().setUp()
        self.base = f"http://127.0.0.1:{self.port}"
        self.link = self.store.create_review_link("review-deck", role="guest", ttl_seconds=3600)

    def _expire(self, token: str) -> None:
        path = self.cfg.review_links_file
        links = json.loads(path.read_text(encoding="utf-8"))
        links[token]["expires_at"] = int(time.time()) - 5
        path.write_text(json.dumps(links), encoding="utf-8")

    def test_valid_token_opens_viewer_and_deck_json(self) -> None:
        token = self.link["token"]
        self.assertEqual(http(f"{self.base}/swipe/?deck=review-deck&token={token}")[0], 200)
        self.assertEqual(http(f"{self.base}/swipe/decks/review-deck.json?token={token}")[0], 200)

    def test_unknown_token_is_rejected(self) -> None:
        self.assertEqual(http(f"{self.base}/swipe/?deck=review-deck&token=not-a-real-token")[0], 403)
        self.assertEqual(http(f"{self.base}/swipe/decks/review-deck.json?token=not-a-real-token")[0], 403)
        self.assertEqual(http(f"{self.base}/swipe/decks/review-deck.json?token=")[0], 403)

    def test_expired_token_is_rejected(self) -> None:
        token = self.link["token"]
        self._expire(token)
        self.assertFalse(self.store.check_review_link(token, "review-deck"))
        self.assertEqual(http(f"{self.base}/swipe/?deck=review-deck&token={token}")[0], 403)
        self.assertEqual(http(f"{self.base}/swipe/decks/review-deck.json?token={token}")[0], 403)

    def test_token_for_other_deck_is_rejected(self) -> None:
        token = self.link["token"]
        self.assertEqual(http(f"{self.base}/swipe/?deck=other-deck&token={token}")[0], 403)
        self.assertEqual(http(f"{self.base}/swipe/decks/other-deck.json?token={token}")[0], 403)

    def test_links_without_token_still_open(self) -> None:
        self.assertEqual(http(f"{self.base}/swipe/?deck=review-deck")[0], 200)
        self.assertEqual(http(f"{self.base}/swipe/decks/review-deck.json")[0], 200)

    def test_viewer_forwards_token_to_deck_json(self) -> None:
        code, raw = http(f"{self.base}/swipe/?deck=review-deck")
        self.assertEqual(code, 200)
        self.assertIn(b"deckQuery", raw)

    def test_store_check_expiry_boundary(self) -> None:
        token = self.link["token"]
        expires = self.link["expires_at"]
        self.assertTrue(self.store.check_review_link(token, "review-deck", now=expires - 1))
        self.assertFalse(self.store.check_review_link(token, "review-deck", now=expires))


class ProxyBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.cfg = load_config(
            env={
                "SWIPE_BACKEND": "home",
                "SWIPE_HOST": "127.0.0.1",
                "SWIPE_PORT": "0",
                "SWIPE_DATA_DIR": str(root / "data"),
                "SWIPE_SITE_DIR": str(root / "site"),
            },
            cwd=root,
        )
        self.proxies = []

    def tearDown(self) -> None:
        for p in self.proxies:
            p.shutdown()
            p.server_close()
        self.tmp.cleanup()

    def start_proxy(self, cfg=None, **kwargs):
        p = guest_proxy.SwipeProxyServer(cfg or self.cfg, upstream_url="http://127.0.0.1:9", bind_port=0, **kwargs)
        self.proxies.append(p)
        threading.Thread(target=p.serve_forever, daemon=True).start()
        return p


class TestShareProxyPasswordDefault(ProxyBase):
    def test_non_loopback_without_password_refuses_to_start(self) -> None:
        for host in ("0.0.0.0", "::", lan_ip()):
            with self.assertRaises(ValueError, msg=host) as ctx:
                guest_proxy.SwipeProxyServer(self.cfg, mode="vote", bind_host=host, bind_port=0)
            self.assertIn("SWIPE_GUEST_PASSWORD_HASH", str(ctx.exception))

    def test_loopback_without_password_starts(self) -> None:
        for host in ("127.0.0.1", "localhost"):
            p = self.start_proxy(mode="vote", bind_host=host)
            code, _ = http(f"http://127.0.0.1:{p.server_address[1]}/health")
            self.assertEqual(code, 200, host)

    def test_non_loopback_with_password_starts(self) -> None:
        cfg = replace(self.cfg, guest_password_hash=guest_proxy.hash_password("pw-for-test"))
        p = guest_proxy.SwipeProxyServer(cfg, mode="vote", bind_host="0.0.0.0", bind_port=0)
        self.proxies.append(p)
        threading.Thread(target=p.serve_forever, daemon=True).start()
        code, _ = http(f"http://127.0.0.1:{p.server_address[1]}/swipe/?deck=review-deck")
        self.assertEqual(code, 200)  # login page, password gate is on

    def test_cli_reports_error_and_exits_1(self) -> None:
        env = dict(os.environ)
        env.update({
            "SWIPE_GUEST_PASSWORD_HASH": "",
            "SWIPE_DATA_DIR": str(Path(self.tmp.name) / "data"),
            "SWIPE_SITE_DIR": str(Path(self.tmp.name) / "site"),
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        proc = subprocess.run(
            [sys.executable, "-m", "packages.cli.main", "proxy", "--host", "0.0.0.0", "--port", "0"],
            cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("SWIPE_GUEST_PASSWORD_HASH", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


class TestShareProxyRequestChecks(ProxyBase):
    def setUp(self) -> None:
        super().setUp()
        self.gated_cfg = replace(
            self.cfg,
            guest_password_hash=guest_proxy.hash_password("pw-for-test"),
            cookie_secret="cookie-secret-for-test",
        )
        self.open = self.start_proxy(mode="vote", bind_host="127.0.0.1")
        self.gated = self.start_proxy(self.gated_cfg, mode="vote", bind_host="127.0.0.1")

    def post(self, proxy, path: str, length: str) -> bytes:
        req = (
            f"POST {path} HTTP/1.1\r\nHost: proxy\r\n"
            "Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {length}\r\nConnection: close\r\n\r\n"
        ).encode()
        return raw_request(proxy.server_address[1], req)

    def test_bad_content_length_on_login_gets_400(self) -> None:
        for bad in ("abc", "-5", "1.5", "\u00b2"):
            resp = self.post(self.gated, "/_auth/login", bad)
            self.assertTrue(resp.startswith(b"HTTP/1.0 400") or resp.startswith(b"HTTP/1.1 400"), (bad, resp[:80]))

    def test_bad_content_length_on_confirm_gets_400(self) -> None:
        for bad in ("abc", "-5"):
            resp = self.post(self.open, "/api/confirm", bad)
            self.assertTrue(resp.startswith(b"HTTP/1.0 400") or resp.startswith(b"HTTP/1.1 400"), (bad, resp[:80]))

    def test_valid_content_length_on_login_still_works(self) -> None:
        body = b"password=wrong&next=/swipe/"
        req = (
            "POST /_auth/login HTTP/1.1\r\nHost: proxy\r\n"
            "Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        ).encode() + body
        resp = raw_request(self.gated.server_address[1], req)
        self.assertIn(b" 401 ", resp.split(b"\r\n", 1)[0] + b" ")

    def test_decoded_space_in_path_gets_400(self) -> None:
        self.assertIsNone(guest_proxy._upstream_target("http://127.0.0.1:8080", "/swipe/a%20b"))
        for path in ("/swipe/a%20b", "/swipe/decks/review-deck.json?x=a%20b"):
            req = f"GET {path} HTTP/1.1\r\nHost: proxy\r\nConnection: close\r\n\r\n".encode()
            resp = raw_request(self.open.server_address[1], req)
            self.assertIn(b" 400 ", resp.split(b"\r\n", 1)[0] + b" ", (path, resp[:80]))

    def test_normal_path_is_not_rejected_as_bad_path(self) -> None:
        self.assertIsNotNone(guest_proxy._upstream_target("http://127.0.0.1:8080", "/swipe/?deck=review-deck"))


if __name__ == "__main__":
    unittest.main()

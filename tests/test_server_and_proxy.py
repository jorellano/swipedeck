"""End-to-end tests for SwipeDeck server, allow-list, signed webhooks, privacy logs, and guest proxy."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List

from packages.core.config import load_config
from packages.core.store import DeckStore, verify_signature
from packages.proxy.guest_proxy import SwipeProxyServer, hash_password, verify_password
from packages.server.app import create_server


class TestServerAndProxy(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.webhook_secret = "test-signing-secret-xyz"
        self.received_webhooks: List[Dict[str, Any]] = []

        received = self.received_webhooks

        class MockWebhookHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                received.append(
                    {
                        "raw": raw,
                        "sig": self.headers.get("X-Swipe-Signature", ""),
                        "json": json.loads(raw.decode("utf-8")),
                    }
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

        self.webhook_srv = HTTPServer(("127.0.0.1", 0), MockWebhookHandler)
        self.webhook_port = self.webhook_srv.server_address[1]
        self.webhook_thread = threading.Thread(target=self.webhook_srv.serve_forever, daemon=True)
        self.webhook_thread.start()

        self.cfg = load_config(
            env={
                "SWIPE_BACKEND": "home",
                "SWIPE_HOST": "127.0.0.1",
                "SWIPE_PORT": "0",
                "SWIPE_DATA_DIR": str(self.root / "data"),
                "SWIPE_SITE_DIR": str(self.root / "site"),
                "SWIPE_WEBHOOK_URL": f"http://127.0.0.1:{self.webhook_port}/hook",
                "SWIPE_WEBHOOK_SECRET": self.webhook_secret,
                "SWIPE_ALLOW_PRIVATE_WEBHOOK": "1",
            },
            cwd=self.root,
        )
        self.store = DeckStore(self.cfg)
        self.store.create_deck(
            {
                "id": "smoke-deck",
                "title": "Smoke Test Deck",
                "cards": [
                    {"id": "c1", "label": "Card One"},
                    {"id": "c2", "label": "Card Two"},
                    {"id": "c3", "label": "Card Three"},
                ],
            }
        )
        # Drop forbidden files inside site/ to verify allow-list blocks them
        (self.cfg.decks_dir / "smoke-deck.json.bak").write_text("backup", encoding="utf-8")
        (self.cfg.site_dir / ".env").write_text("SECRET=1", encoding="utf-8")
        (self.cfg.decks_dir / "images").mkdir(parents=True, exist_ok=True)
        (self.cfg.decks_dir / "images" / "ok.svg").write_text("<svg/>", encoding="utf-8")

        self.srv = create_server(self.cfg, store=self.store)
        self.port = self.srv.server_address[1]
        self.srv_thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.srv_thread.start()

        self.proxy = SwipeProxyServer(
            self.cfg,
            upstream_url=f"http://127.0.0.1:{self.port}",
            view_only=True,
            bind_host="127.0.0.1",
            bind_port=0,
        )
        self.proxy_port = self.proxy.server_address[1]
        self.proxy_thread = threading.Thread(target=self.proxy.serve_forever, daemon=True)
        self.proxy_thread.start()

    def tearDown(self) -> None:
        self.proxy.shutdown()
        self.proxy.server_close()
        self.srv.shutdown()
        self.srv.server_close()
        self.webhook_srv.shutdown()
        self.webhook_srv.server_close()
        self.tmp.cleanup()

    def _get(self, url: str) -> tuple[int, bytes]:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def _post_json(self, url: str, payload: Dict[str, Any]) -> tuple[int, Dict[str, Any]]:
        raw = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_static_allow_list_blocks_sensitive_files(self) -> None:
        base = f"http://127.0.0.1:{self.port}"
        self.assertEqual(self._get(f"{base}/health")[0], 200)
        self.assertEqual(self._get(f"{base}/swipe/")[0], 200)
        self.assertEqual(self._get(f"{base}/swipe/zoom-viewer.js")[0], 200)
        self.assertEqual(self._get(f"{base}/swipe/decks/smoke-deck.json")[0], 200)
        self.assertEqual(self._get(f"{base}/swipe/decks/images/ok.svg")[0], 200)

        # Must block .bak, .env, directory listing, and traversal
        self.assertIn(self._get(f"{base}/swipe/decks/smoke-deck.json.bak")[0], (403, 404))
        self.assertIn(self._get(f"{base}/.env")[0], (403, 404))
        self.assertIn(self._get(f"{base}/swipe/decks/")[0], (403, 404))
        self.assertIn(self._get(f"{base}/swipe/decks/../index.html")[0], (403, 404))

    def test_confirm_webhook_signature_and_privacy_safe_log(self) -> None:
        base = f"http://127.0.0.1:{self.port}"
        secret_note = "PRIVATE-OTHER-TEXT-DO-NOT-LOG-998877"
        status, body = self._post_json(
            f"{base}/api/confirm",
            {
                "deck": "smoke-deck",
                "picks": {"yes": ["c1"], "no": ["c2"], "skip": ["c3"]},
                "other_text": secret_note,
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(body["forwarded"])

        # Verify picks endpoint
        p_status, p_raw = self._get(f"{base}/api/picks/smoke-deck")
        self.assertEqual(p_status, 200)
        picks = json.loads(p_raw.decode("utf-8"))
        self.assertEqual(picks["yes"], ["c1"])
        self.assertEqual(picks["no"], ["c2"])
        self.assertEqual(picks["skip"], ["c3"])
        self.assertEqual(picks["other_text"], secret_note)

        # Verify HMAC-SHA256 webhook signature
        self.assertEqual(len(self.received_webhooks), 1)
        hook = self.received_webhooks[0]
        self.assertTrue(
            verify_signature(hook["raw"], hook["sig"], self.webhook_secret.encode("utf-8"))
        )
        self.assertFalse(verify_signature(hook["raw"], hook["sig"], b"wrong-secret"))

        # Privacy-safe log check: confirm.log must NEVER contain other_text
        log_text = self.cfg.confirm_log.read_text(encoding="utf-8")
        self.assertIn("confirm deck=smoke-deck", log_text)
        self.assertNotIn(secret_note, log_text)

    def test_guest_view_only_proxy_blocks_confirm(self) -> None:
        pbase = f"http://127.0.0.1:{self.proxy_port}"
        code, html = self._get(f"{pbase}/swipe/?deck=smoke-deck")
        self.assertEqual(code, 200)
        self.assertIn(b"guest-copy.js", html)

        js_code, _ = self._get(f"{pbase}/swipe/guest-copy.js")
        self.assertEqual(js_code, 200)

        # Guest cannot POST /api/confirm or GET /api/picks
        c_code, c_body = self._post_json(
            f"{pbase}/api/confirm",
            {"deck": "smoke-deck", "picks": {"yes": ["c1"], "no": [], "skip": []}},
        )
        self.assertEqual(c_code, 403)
        self.assertIn("View-only", c_body["error"])

        api_code, _ = self._get(f"{pbase}/api/picks/smoke-deck")
        self.assertEqual(api_code, 403)

    def test_scrypt_password_hashing(self) -> None:
        h = hash_password("correct-horse-battery")
        self.assertTrue(verify_password("correct-horse-battery", h))
        self.assertFalse(verify_password("wrong-password", h))


if __name__ == "__main__":
    unittest.main()

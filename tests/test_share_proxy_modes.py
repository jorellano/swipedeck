"""Tests for the share proxy: default vote mode forwards Confirm, view-only preview blocks it."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict

from packages.cli.main import build_parser
from packages.core.config import load_config
from packages.core.store import DeckStore
from packages.proxy.guest_proxy import SwipeProxyServer, hash_password
from packages.server.app import create_server

DECK = {
    "id": "share-deck",
    "title": "Share Deck",
    "target_approvals": 2,
    "cards": [
        {"id": "a", "label": "Alpha", "tags": ["warm"]},
        {"id": "b", "label": "Beta", "tags": ["bold"]},
        {"id": "c", "label": "Gamma", "tags": ["calm"]},
    ],
}


class TestShareProxyModes(unittest.TestCase):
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
                "SWIPE_WEBHOOK_URL": "",
            },
            cwd=root,
        )
        self.store = DeckStore(self.cfg)
        self.store.create_deck(DECK)
        self.srv = create_server(self.cfg, store=self.store)
        self.upstream = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.proxies = []

    def tearDown(self) -> None:
        for p in self.proxies:
            p.shutdown()
            p.server_close()
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def _proxy(self, mode=None, **kw) -> str:
        kwargs = dict(upstream_url=self.upstream, bind_host="127.0.0.1", bind_port=0)
        if mode is not None:
            kwargs["mode"] = mode
        kwargs.update(kw)
        p = SwipeProxyServer(self.cfg, **kwargs)
        self.proxies.append(p)
        threading.Thread(target=p.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{p.server_address[1]}"

    def _get(self, url: str):
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def _confirm(self, base: str, yes, no) -> tuple[int, Dict[str, Any]]:
        req = urllib.request.Request(
            f"{base}/api/confirm",
            data=json.dumps({"deck": "share-deck", "picks": {"yes": yes, "no": no, "skip": []},
                             "other_text": "Share note."}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_cli_default_proxy_mode_is_vote(self) -> None:
        parser = build_parser()
        self.assertEqual(parser.parse_args(["proxy"]).mode, "vote")
        for mode in ("vote", "view-only", "guest-view-only", "public-password"):
            self.assertEqual(parser.parse_args(["proxy", "--mode", mode]).mode, mode)

    def test_cli_default_vote_mode_forwards_confirm_and_updates_taste(self) -> None:
        default_mode = build_parser().parse_args(["proxy"]).mode
        base = self._proxy(default_mode)
        code, health = self._get(f"{base}/health")
        self.assertEqual(json.loads(health)["mode"], "vote")

        code, html = self._get(f"{base}/swipe/?deck=share-deck")
        self.assertEqual(code, 200)
        self.assertNotIn(b"guest-copy.js", html)  # Confirm is not stripped

        code, body = self._confirm(base, ["a"], ["b"])
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["target_progress"]["status"], "needs_more")

        confirms = self.store.read_confirms("share-deck")
        self.assertEqual(len(confirms), 1)
        self.assertEqual(confirms[0]["confirmed_ids"], ["a"])
        taste = json.loads((self.cfg.data_dir / "taste.json").read_text(encoding="utf-8"))
        self.assertEqual(taste["tag_weights"]["warm"], 1)
        self.assertEqual(taste["tag_weights"]["bold"], -1)
        self.assertIn("Share note.", (self.cfg.data_dir / "TASTE.md").read_text(encoding="utf-8"))
        self.assertFalse((self.cfg.data_dir / "guest_votes.jsonl").exists())

        # Admin/picks APIs stay blocked on the share proxy
        self.assertEqual(self._get(f"{base}/api/picks/share-deck")[0], 403)

    def test_view_only_and_alias_block_confirm_and_leave_files_untouched(self) -> None:
        vote = self._proxy("vote")
        self.assertEqual(self._confirm(vote, ["a"], [])[0], 200)
        files = [self.cfg.confirms_jsonl, self.cfg.data_dir / "taste.json", self.cfg.data_dir / "TASTE.md"]
        before = [f.read_bytes() for f in files]

        for mode in ("view-only", "guest-view-only"):
            base = self._proxy(mode)
            code, html = self._get(f"{base}/swipe/?deck=share-deck")
            self.assertEqual(code, 200)
            self.assertIn(b"guest-copy.js", html)
            code, body = self._confirm(base, ["b", "c"], [])
            self.assertEqual(code, 403, mode)
            self.assertIn("View-only", body["error"])

        self.assertEqual(before, [f.read_bytes() for f in files])

    def test_vote_mode_password_gate(self) -> None:
        from dataclasses import replace

        cfg = replace(self.cfg, guest_password_hash=hash_password("share-pass"), cookie_secret="cookie-secret")
        p = SwipeProxyServer(cfg, upstream_url=self.upstream, mode="vote", bind_host="127.0.0.1", bind_port=0)
        self.proxies.append(p)
        threading.Thread(target=p.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{p.server_address[1]}"
        code, _ = self._confirm(base, ["a"], [])
        self.assertEqual(code, 401)
        self.assertEqual(self.store.read_confirms("share-deck"), [])


if __name__ == "__main__":
    unittest.main()

"""Tests for the automatic taste profile, target-count loop, CLI/MCP taste access, and share proxy modes."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict
from unittest import mock

from packages.cli.main import main as cli_main
from packages.core.config import load_config
from packages.core.deck_schema import DeckValidationError, validate_deck
from packages.core.store import DeckStore
from packages.core.taste import compute_target_progress
from packages.proxy.guest_proxy import SwipeProxyServer
from packages.server.app import create_server

REPO_ROOT = Path(__file__).resolve().parent.parent

ROUND1 = {
    "id": "posts-round-1",
    "title": "Weekly Posts Round 1",
    "target_approvals": 3,
    "round": 1,
    "cards": [
        {"id": "p1", "label": "Warm Editorial", "note": "Serif headline.", "tags": ["editorial", "warm"]},
        {"id": "p2", "label": "Swiss Minimal", "tags": ["minimal", "grid"]},
        {"id": "p3", "label": "Bold Poster", "tags": ["bold", "poster"]},
        {"id": "p4", "label": "Botanical Calm", "tags": ["calm", "warm"]},
    ],
}
ROUND2 = {
    "id": "posts-round-2",
    "title": "Weekly Posts Round 2",
    "target_approvals": 3,
    "round": 2,
    "parent_deck_id": "posts-round-1",
    "locked_ids": ["p1"],
    "cards": [
        {"id": "q1", "label": "Editorial Grid", "tags": ["editorial", "grid"]},
        {"id": "q2", "label": "Warm Gallery", "tags": ["warm", "gallery"]},
        {"id": "q3", "label": "Neon Poster", "tags": ["bold", "poster"]},
    ],
}


class TasteLoopBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = {
            "SWIPE_BACKEND": "home",
            "SWIPE_HOST": "127.0.0.1",
            "SWIPE_PORT": "0",
            "SWIPE_DATA_DIR": str(self.root / "data"),
            "SWIPE_SITE_DIR": str(self.root / "site"),
            "SWIPE_WEBHOOK_URL": "",
        }
        self.cfg = load_config(env=self.env, cwd=self.root)
        self.store = DeckStore(self.cfg)
        self.srv = create_server(self.cfg, store=self.store)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def _get(self, url: str) -> tuple[int, bytes]:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def _post(self, url: str, payload: Dict[str, Any]) -> tuple[int, Dict[str, Any]]:
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def _confirm(self, deck_id: str, yes, no, skip, other: str = "", base: str = "") -> tuple[int, Dict[str, Any]]:
        return self._post(
            f"{base or self.base}/api/confirm",
            {"deck": deck_id, "picks": {"yes": yes, "no": no, "skip": skip}, "other_text": other},
        )


class TestSchemaLoopFields(unittest.TestCase):
    def test_optional_loop_fields_and_backward_compat(self) -> None:
        old = validate_deck({"id": "legacy", "title": "Legacy", "cards": [{"id": "a", "label": "A"}]})
        for key in ("target_approvals", "round", "parent_deck_id", "locked_ids"):
            self.assertNotIn(key, old)
        self.assertEqual(
            compute_target_progress(old, ["a"]),
            {"target_approvals": None, "approved_count": 1, "remaining_slots": 0, "status": "complete"},
        )
        deck = validate_deck(ROUND2)
        self.assertEqual(deck["target_approvals"], 3)
        self.assertEqual(deck["round"], 2)
        self.assertEqual(deck["parent_deck_id"], "posts-round-1")
        self.assertEqual(deck["locked_ids"], ["p1"])
        dedup = validate_deck(dict(ROUND2, locked_ids=["p1", "p1"]))
        self.assertEqual(dedup["locked_ids"], ["p1"])

    def test_reject_invalid_loop_fields(self) -> None:
        base = {"id": "bad", "title": "Bad", "cards": [{"id": "a", "label": "A"}]}
        for patch in (
            {"target_approvals": 0},
            {"target_approvals": -2},
            {"target_approvals": "3"},
            {"target_approvals": True},
            {"target_approvals": 1.5},
            {"round": 0},
            {"parent_deck_id": "Bad Slug!"},
            {"locked_ids": "p1"},
            {"locked_ids": ["../x"]},
        ):
            with self.subTest(patch=patch), self.assertRaises(DeckValidationError):
                validate_deck(dict(base, **patch))


class TestTasteAndLoop(TasteLoopBase):
    def test_taste_profile_created_on_confirm_and_log_omits_other_text(self) -> None:
        self.store.create_deck(ROUND1)
        note = "PRIVATE-NOTE-keep-serif-but-less-orange-4242"
        code, body = self._confirm("posts-round-1", ["p1"], ["p3"], ["p2"], note)
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(body["taste_updated"])

        taste_path = self.cfg.data_dir / "taste.json"
        md_path = self.cfg.data_dir / "TASTE.md"
        self.assertTrue(taste_path.is_file())
        self.assertTrue(md_path.is_file())
        # Taste files live in data dir, outside site/
        self.assertFalse((self.cfg.site_dir / "taste.json").exists())
        self.assertNotIn(self.cfg.site_dir.resolve(), taste_path.resolve().parents)

        taste = json.loads(taste_path.read_text(encoding="utf-8"))
        w = taste["tag_weights"]
        self.assertEqual(w["editorial"], 1)
        self.assertEqual(w["warm"], 1)
        self.assertEqual(w["bold"], -1)
        self.assertEqual(w["poster"], -1)
        self.assertNotIn("minimal", w)  # skipped card p2 stays neutral
        self.assertNotIn("grid", w)
        self.assertEqual([c["label"] for c in taste["liked"]], ["Warm Editorial"])
        self.assertEqual([c["label"] for c in taste["rejected"]], ["Bold Poster"])
        self.assertEqual(taste["notes"][0]["text"], note)

        md = md_path.read_text(encoding="utf-8")
        for heading in ("# Taste Profile", "## Top Liked Directions/Tags", "## Avoid / Rejected Tags",
                        "## Recent Direction Notes", "## Session History"):
            self.assertIn(heading, md)
        self.assertIn("editorial (weight +1)", md)
        self.assertIn("poster (weight -1)", md)
        self.assertIn(note, md)
        self.assertIn("| posts-round-1 | 1 |", md)

        log_text = self.cfg.confirm_log.read_text(encoding="utf-8")
        self.assertIn("confirm deck=posts-round-1", log_text)
        self.assertNotIn(note, log_text)

        # Static allow-list never serves taste files or data/
        for path in ("/taste.json", "/TASTE.md", "/data/taste.json", "/data/TASTE.md",
                     "/swipe/taste.json", "/swipe/decks/../../data/taste.json", "/data/confirms.jsonl"):
            code, _ = self._get(self.base + path)
            self.assertIn(code, (403, 404), path)

    def test_multi_round_target_progress(self) -> None:
        self.store.create_deck(ROUND1)
        # Pending picks already report progress shape
        code, raw = self._get(f"{self.base}/api/picks/posts-round-1")
        self.assertEqual(code, 200)
        pending = json.loads(raw.decode("utf-8"))
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(pending["target_progress"]["target_approvals"], 3)

        code, body = self._confirm("posts-round-1", ["p1"], ["p3"], ["p2", "p4"])
        self.assertEqual(code, 200)
        self.assertEqual(
            body["target_progress"],
            {"target_approvals": 3, "approved_count": 1, "remaining_slots": 2, "status": "needs_more"},
        )
        picks = json.loads(self._get(f"{self.base}/api/picks/posts-round-1")[1].decode("utf-8"))
        self.assertEqual(picks["target_progress"]["status"], "needs_more")
        self.assertEqual(picks["target_progress"]["remaining_slots"], 2)

        # Round 2 keeps p1 locked and approves two more
        self.store.create_deck(ROUND2)
        code, body = self._confirm("posts-round-2", ["q1", "q2"], ["q3"], [], "More warm editorial.")
        self.assertEqual(code, 200)
        self.assertEqual(
            body["target_progress"],
            {"target_approvals": 3, "approved_count": 3, "remaining_slots": 0, "status": "complete"},
        )
        taste = json.loads((self.cfg.data_dir / "taste.json").read_text(encoding="utf-8"))
        self.assertEqual(taste["confirm_count"], 2)
        self.assertEqual([(s["deck_id"], s["round"], s["approved_count"]) for s in taste["sessions"]],
                         [("posts-round-1", 1, 1), ("posts-round-2", 2, 3)])
        self.assertEqual(taste["tag_weights"]["editorial"], 2)
        self.assertEqual(taste["tag_weights"]["warm"], 2)
        self.assertEqual(taste["sessions"][1]["parent_deck_id"], "posts-round-1")

        # Locked id repeated in yes is counted once
        self.assertEqual(compute_target_progress(validate_deck(ROUND2), ["p1", "q1"])["approved_count"], 2)

    def test_deck_without_target_reports_complete(self) -> None:
        self.store.create_deck({"id": "plain", "title": "Plain", "cards": [{"id": "a", "label": "A"}]})
        code, body = self._confirm("plain", ["a"], [], [])
        self.assertEqual(code, 200)
        self.assertEqual(
            body["target_progress"],
            {"target_approvals": None, "approved_count": 1, "remaining_slots": 0, "status": "complete"},
        )

    def test_cli_taste_json_and_reset(self) -> None:
        self.store.create_deck(ROUND1)
        self._confirm("posts-round-1", ["p1"], ["p3"], [], "Keep it warm.")
        with mock.patch.dict(os.environ, self.env, clear=False):
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli_main(["taste"]), 0)
            self.assertIn("# Taste Profile", buf.getvalue())
            self.assertIn("Keep it warm.", buf.getvalue())

            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli_main(["taste", "--json"]), 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["tag_weights"]["editorial"], 1)

            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli_main(["taste", "--reset"]), 0)
            self.assertTrue(json.loads(buf.getvalue())["reset"])
            self.assertFalse((self.cfg.data_dir / "taste.json").exists())
            self.assertFalse((self.cfg.data_dir / "TASTE.md").exists())

            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli_main(["taste", "--json"]), 0)
            self.assertEqual(json.loads(buf.getvalue())["confirm_count"], 0)

    def test_mcp_get_taste_profile_and_get_picks_target_progress(self) -> None:
        self.store.create_deck(ROUND1)
        self._confirm("posts-round-1", ["p1"], ["p3"], [], "More serif.")
        env = dict(os.environ)
        env.update(self.env)
        env["PYTHONPATH"] = str(REPO_ROOT)
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "get_taste_profile", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "get_picks", "arguments": {"deck_id": "posts-round-1"}}},
        ]
        proc = subprocess.run(
            [sys.executable, "-m", "packages.mcp.server"],
            input=("\n".join(json.dumps(r) for r in requests) + "\n").encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(REPO_ROOT),
            timeout=10, check=True,
        )
        lines = [json.loads(l) for l in proc.stdout.decode("utf-8").splitlines() if l.strip()]
        profile = lines[0]["result"]["structuredContent"]
        self.assertIn("# Taste Profile", profile["taste_md"])
        self.assertEqual(profile["taste"]["tag_weights"]["editorial"], 1)
        self.assertTrue(profile["has_profile"])
        picks = lines[1]["result"]["structuredContent"]
        self.assertEqual(picks["yes"], ["p1"])
        self.assertEqual(picks["target_progress"]["status"], "needs_more")
        self.assertEqual(picks["target_progress"]["remaining_slots"], 2)

    def test_guest_view_only_confirm_403_leaves_taste_untouched(self) -> None:
        self.store.create_deck(ROUND1)
        self._confirm("posts-round-1", ["p1"], ["p3"], [], "Owner note.")
        taste_path = self.cfg.data_dir / "taste.json"
        md_path = self.cfg.data_dir / "TASTE.md"
        before = (taste_path.read_bytes(), md_path.read_bytes(), self.cfg.confirms_jsonl.read_bytes())

        proxy = SwipeProxyServer(self.cfg, upstream_url=self.base, view_only=True,
                                 bind_host="127.0.0.1", bind_port=0)
        pport = proxy.server_address[1]
        t = threading.Thread(target=proxy.serve_forever, daemon=True)
        t.start()
        try:
            pbase = f"http://127.0.0.1:{pport}"
            code, _ = self._get(f"{pbase}/swipe/?deck=posts-round-1")
            self.assertEqual(code, 200)
            code, body = self._confirm("posts-round-1", ["p2", "p4"], [], [], "Guest tries to finish.", base=pbase)
            self.assertEqual(code, 403)
            self.assertIn("View-only", body["error"])
            code, _ = self._confirm("posts-round-1", ["p2"], [], [], base=pbase + "/swipe")
            self.assertEqual(code, 403)
        finally:
            proxy.shutdown()
            proxy.server_close()

        after = (taste_path.read_bytes(), md_path.read_bytes(), self.cfg.confirms_jsonl.read_bytes())
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()

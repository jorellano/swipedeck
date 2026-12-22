"""Unit and smoke tests for deck schema validation and the swipe-deck CLI."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from packages.cli.main import main as cli_main
from packages.core.deck_schema import (
    DeckValidationError,
    validate_confirm_payload,
    validate_deck,
)


class TestSchemaAndCLI(unittest.TestCase):
    def test_validate_deck_and_slugify(self) -> None:
        deck = validate_deck(
            {
                "title": "Landing Page Ideas!",
                "cards": [
                    {"id": "c1", "label": "Warm Editorial", "tags": ["editorial", "warm"]},
                    {"id": "c2", "label": "Swiss Minimal"},
                ],
            }
        )
        self.assertEqual(deck["id"], "landing-page-ideas")
        self.assertEqual(len(deck["cards"]), 2)

    def test_reject_duplicate_and_unsafe_image(self) -> None:
        with self.assertRaises(DeckValidationError):
            validate_deck(
                {
                    "id": "dup-test",
                    "title": "Dup",
                    "cards": [
                        {"id": "a", "label": "One"},
                        {"id": "a", "label": "Two"},
                    ],
                }
            )
        with self.assertRaises(DeckValidationError):
            validate_deck(
                {
                    "id": "bad-img",
                    "title": "Bad",
                    "cards": [{"id": "a", "label": "One", "image": "../etc/passwd"}],
                }
            )

    def test_validate_confirm_with_skip_and_overlap_guard(self) -> None:
        deck = validate_deck(
            {
                "id": "sample",
                "title": "Sample",
                "cards": [
                    {"id": "c1", "label": "One"},
                    {"id": "c2", "label": "Two"},
                    {"id": "c3", "label": "Three"},
                ],
            }
        )
        yes, no, skip, other = validate_confirm_payload(
            {"deck": "sample", "picks": {"yes": ["c1"], "no": ["c2"], "skip": ["c3"]}, "other_text": "Nice"},
            deck,
        )
        self.assertEqual((yes, no, skip, other), (["c1"], ["c2"], ["c3"], "Nice"))

        with self.assertRaises(DeckValidationError):
            validate_confirm_payload(
                {"deck": "sample", "picks": {"yes": ["c1"], "no": ["c1"], "skip": []}},
                deck,
            )

    def test_cli_init_create_link_picks_doctor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env_patch = {
                "SWIPE_BACKEND": "home",
                "SWIPE_BASE_URL": "https://home.private.example:8443",
                "SWIPE_DATA_DIR": str(tmp_path / "data"),
                "SWIPE_SITE_DIR": str(tmp_path / "site"),
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main(["init", "--dir", str(tmp_path)])
                self.assertEqual(rc, 0)
                self.assertTrue((tmp_path / ".env").is_file())
                self.assertTrue((tmp_path / "site" / "swipe" / "decks" / "demo-design-direction.json").is_file())

                deck_input = json.dumps(
                    {
                        "id": "cli-test-deck",
                        "title": "CLI Test",
                        "cards": [{"id": "opt1", "label": "Option 1"}],
                    }
                )
                buf = io.StringIO()
                with mock.patch("sys.stdin", io.StringIO(deck_input)), redirect_stdout(buf):
                    rc = cli_main(["create"])
                self.assertEqual(rc, 0)
                created = json.loads(buf.getvalue())
                self.assertEqual(created["deck_id"], "cli-test-deck")
                self.assertEqual(
                    created["swipe_url"],
                    "https://home.private.example:8443/swipe/?deck=cli-test-deck",
                )

                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main(["link", "cli-test-deck"])
                self.assertEqual(rc, 0)
                self.assertEqual(buf.getvalue().strip(), created["swipe_url"])

                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main(["picks", "cli-test-deck", "--jsonl"])
                self.assertEqual(rc, 0)
                picks = json.loads(buf.getvalue().strip())
                self.assertEqual(picks["status"], "pending")

                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main(["doctor"])
                self.assertEqual(rc, 0)
                doc = json.loads(buf.getvalue())
                self.assertEqual(doc["backend"], "home")
                self.assertGreaterEqual(doc["deck_count"], 2)


if __name__ == "__main__":
    unittest.main()

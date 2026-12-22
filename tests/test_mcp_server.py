"""End-to-end stdio JSON-RPC 2.0 tests for the SwipeDeck MCP server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


class TestMCPServer(unittest.TestCase):
    def test_stdio_jsonrpc_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env.update(
                {
                    "SWIPE_BACKEND": "home",
                    "SWIPE_BASE_URL": "https://home.private.example:8443",
                    "SWIPE_DATA_DIR": str(Path(tmp) / "data"),
                    "SWIPE_SITE_DIR": str(Path(tmp) / "site"),
                    "PYTHONPATH": str(REPO_ROOT),
                }
            )
            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "create_deck",
                        "arguments": {
                            "id": "mcp-demo",
                            "title": "MCP Demo Deck",
                            "cards": [{"id": "a1", "label": "Alpha"}],
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "list_decks", "arguments": {}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "get_picks", "arguments": {"deck_id": "mcp-demo"}},
                },
            ]
            stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
            proc = subprocess.run(
                [sys.executable, "-m", "packages.mcp.server"],
                input=stdin_payload.encode("utf-8"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                cwd=str(REPO_ROOT),
                timeout=10,
                check=True,
            )
            lines = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines() if line.strip()]
            self.assertEqual(len(lines), 5)

            # 1: initialize
            self.assertEqual(lines[0]["id"], 1)
            self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "swipe-deck")

            # 2: tools/list
            tool_names = [t["name"] for t in lines[1]["result"]["tools"]]
            self.assertEqual(tool_names, ["create_deck", "get_picks", "list_decks", "get_taste_profile"])

            # 3: create_deck
            created = lines[2]["result"]["structuredContent"]
            self.assertEqual(created["deck_id"], "mcp-demo")
            self.assertEqual(created["swipe_url"], "https://home.private.example:8443/swipe/?deck=mcp-demo")

            # 4: list_decks
            decks = lines[3]["result"]["structuredContent"]["decks"]
            self.assertEqual(len(decks), 1)
            self.assertEqual(decks[0]["deck_id"], "mcp-demo")

            # 5: get_picks
            picks = lines[4]["result"]["structuredContent"]
            self.assertEqual(picks["status"], "pending")
            self.assertEqual(picks["yes"], [])


if __name__ == "__main__":
    unittest.main()

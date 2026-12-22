"""Pure-Python stdio MCP server for SwipeDeck (JSON-RPC 2.0).

Exposes four tools backed directly by DeckStore:
- create_deck
- get_picks
- list_decks
- get_taste_profile

Works with zero external dependencies over stdio (supports both newline-delimited
JSON-RPC and Content-Length framed messages).
"""

from __future__ import annotations

import json
import sys
from typing import Any, BinaryIO, Dict, Optional, Tuple

from ..core.config import Config, load_config
from ..core.deck_schema import DeckValidationError
from ..core.store import DeckStore

SERVER_INFO = {"name": "swipe-deck", "version": "0.1.0"}
PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "create_deck",
        "description": "Create a mobile swipe review deck and return its deck_id and swipe_url.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Optional lowercase slug id."},
                "title": {"type": "string", "description": "Short deck title shown in the viewer."},
                "summary": {"type": "string", "description": "Optional intro summary shown before card 1."},
                "intro_title": {"type": "string", "description": "Optional heading for the intro screen."},
                "owner": {"type": "string", "description": "Optional neutral owner/assistant label."},
                "target_approvals": {"type": "integer", "minimum": 1, "description": "Optional target number of approved picks across rounds."},
                "round": {"type": "integer", "minimum": 1, "description": "Optional round number (default 1)."},
                "parent_deck_id": {"type": "string", "description": "Optional deck id of the previous round."},
                "locked_ids": {"type": "array", "items": {"type": "string"}, "description": "Optional card ids approved and locked in earlier rounds."},
                "cards": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "label": {"type": "string"},
                            "note": {"type": "string"},
                            "image": {"type": "string"},
                            "other": {"type": "boolean"},
                            "tags": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["id", "label"],
                    },
                },
            },
            "required": ["title", "cards"],
        },
    },
    {
        "name": "get_picks",
        "description": "Read structured Yes/No/Skip picks, optional Other text, and target_progress for a deck.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "deck_id": {"type": "string", "description": "Deck id returned by create_deck."},
            },
            "required": ["deck_id"],
        },
    },
    {
        "name": "list_decks",
        "description": "List swipe decks with their status (pending or confirmed) and swipe URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["pending", "confirmed"],
                    "description": "Optional status filter.",
                }
            },
        },
    },
    {
        "name": "get_taste_profile",
        "description": "Read the automatic taste profile built from Confirms: TASTE.md text plus structured taste.json data.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


class SwipeDeckMCPServer:
    """Stateless JSON-RPC 2.0 dispatcher over DeckStore."""

    def __init__(self, config: Optional[Config] = None, store: Optional[DeckStore] = None) -> None:
        self.config = config or load_config()
        self.store = store or DeckStore(self.config)

    def handle_message(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if req_id is None and method in ("notifications/initialized", "notifications/cancelled"):
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            try:
                result = self._call_tool(name, arguments)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                        "structuredContent": result,
                        "isError": False,
                    },
                }
            except (DeckValidationError, ValueError, KeyError) as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _call_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if name == "create_deck":
            return self.store.create_deck(args)
        if name == "get_picks":
            deck_id = args.get("deck_id", "")
            return self.store.get_picks(deck_id)
        if name == "list_decks":
            status = args.get("status")
            return {"decks": self.store.list_decks(status_filter=status)}
        if name == "get_taste_profile":
            from ..core.taste import load_taste, read_taste_md, taste_json_path, taste_md_path

            data_dir = self.store.config.data_dir
            return {
                "taste_md": read_taste_md(data_dir),
                "taste": load_taste(data_dir),
                "has_profile": taste_json_path(data_dir).is_file() or taste_md_path(data_dir).is_file(),
            }
        raise ValueError(f"Unknown tool: {name!r}")


def _read_message(stream: BinaryIO) -> Tuple[Optional[Dict[str, Any]], str]:
    """Read either a Content-Length framed message or a newline-delimited JSON line."""
    while True:
        line = stream.readline()
        if not line:
            return None, "jsonl"
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            length = int(stripped.split(b":", 1)[1].strip())
            while True:
                hdr = stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stream.read(length)
            return json.loads(body.decode("utf-8")), "framed"
        return json.loads(stripped.decode("utf-8")), "jsonl"


def _write_message(stream: BinaryIO, payload: Dict[str, Any], framing: str) -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if framing == "framed":
        header = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
        stream.write(header + raw)
    else:
        stream.write(raw + b"\n")
    stream.flush()


def main() -> int:
    server = SwipeDeckMCPServer()
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        msg, framing = _read_message(stdin)
        if msg is None:
            break
        resp = server.handle_message(msg)
        if resp is not None:
            _write_message(stdout, resp, framing)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

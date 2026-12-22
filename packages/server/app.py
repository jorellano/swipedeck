"""SwipeDeck HTTP server: strict allow-list static serving + Confirm & API endpoints."""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import unquote, urlparse

from ..core.config import Config
from ..core.deck_schema import DECK_ID_RE, DeckValidationError, validate_confirm_payload
from ..core.store import DeckStore
from ..core.taste import compute_target_progress, update_taste_from_confirm
from .webhook import forward_confirm

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
SAFE_FILENAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,120}$")
BUILTIN_VIEWER_DIR = Path(__file__).resolve().parent.parent / "core" / "viewer"


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def resolve_allowed_static(site_dir: Path, req_path: str) -> Tuple[Optional[Path], str]:
    """Resolve an allow-listed static file path, or return (None, reason).

    Blocks dotfiles, .bak, .env, .secret, .jsonl, path traversal, and directory listings.
    """
    clean = unquote(req_path)
    if ".." in clean or "\\" in clean or "\x00" in clean:
        return None, "forbidden"

    # Viewer entrypoints
    if clean in ("/", "/swipe", "/swipe/", "/swipe/index.html"):
        custom = site_dir / "swipe" / "index.html"
        target = custom if custom.is_file() else (BUILTIN_VIEWER_DIR / "index.html")
        return target, "text/html; charset=utf-8"

    if clean == "/swipe/zoom-viewer.js":
        custom = site_dir / "swipe" / "zoom-viewer.js"
        target = custom if custom.is_file() else (BUILTIN_VIEWER_DIR / "zoom-viewer.js")
        return target, "application/javascript; charset=utf-8"

    # Deck JSON: /swipe/decks/<deck_id>.json
    if clean.startswith("/swipe/decks/") and clean.endswith(".json"):
        rel = clean[len("/swipe/decks/"):]
        if "/" in rel:
            return None, "forbidden"
        deck_id = rel[:-5]
        if not DECK_ID_RE.match(deck_id):
            return None, "forbidden"
        candidate = (site_dir / "swipe" / "decks" / f"{deck_id}.json").resolve()
        decks_root = (site_dir / "swipe" / "decks").resolve()
        if decks_root not in candidate.parents or not candidate.is_file():
            return None, "not_found"
        return candidate, "application/json; charset=utf-8"

    # Images under /swipe/decks/... or /swipe/images/...
    for prefix in ("/swipe/decks/", "/swipe/images/"):
        if clean.startswith(prefix):
            rel = clean[len(prefix):]
            parts = [p for p in rel.split("/") if p]
            if not parts or any(p.startswith(".") or not SAFE_FILENAME_RE.match(p) for p in parts):
                return None, "forbidden"
            ext = Path(parts[-1]).suffix.lower()
            if ext not in ALLOWED_IMAGE_EXTS:
                return None, "forbidden"
            root = (site_dir / prefix.lstrip("/")).resolve()
            candidate = (root.joinpath(*parts)).resolve()
            if root not in candidate.parents or not candidate.is_file():
                return None, "not_found"
            mime = "image/svg+xml" if ext == ".svg" else (mimetypes.guess_type(str(candidate))[0] or "application/octet-stream")
            return candidate, mime

    return None, "forbidden"


class SwipeDeckHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, config: Config, store: Optional[DeckStore] = None) -> None:
        self.config = config
        self.store = store or DeckStore(config)
        super().__init__((config.host, config.port), SwipeDeckHandler)


class SwipeDeckHandler(BaseHTTPRequestHandler):
    server: SwipeDeckHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress default stderr chatter; operational events go to store.log_event.
        return

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > self.server.config.max_body_bytes:
            raise ValueError("Invalid or oversized request body.")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _check_api_auth(self) -> bool:
        expected_hash = self.server.config.api_key_hash
        if not expected_hash:
            return True
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return False
        token = auth[7:].strip()
        return hmac.compare_digest(_sha256_hex(token), expected_hash.lower())

    def _update_taste(
        self,
        deck: Dict[str, Any],
        yes_ids: list,
        no_ids: list,
        skip_ids: list,
        other_text: str,
        payload: Dict[str, Any],
    ) -> bool:
        """Update the private taste profile after a Confirm (never logs free text)."""
        try:
            update_taste_from_confirm(
                self.server.config.data_dir,
                deck,
                yes_ids,
                no_ids,
                skip_ids,
                other_text,
                confirm_id=payload.get("confirm_id", ""),
                confirmed_at=payload.get("confirmed_at", ""),
            )
            return True
        except Exception as exc:  # keep the confirm successful even if taste write fails
            self.server.store.log_event(
                f"taste_update_fail id={payload.get('confirm_id')} error={type(exc).__name__}"
            )
            return False

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "backend": self.server.config.backend,
                    "mode": self.server.config.mode,
                },
            )
            return

        if path in ("/api/decks", "/api/v1/decks"):
            if not self._check_api_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            self._send_json(200, {"decks": self.server.store.list_decks()})
            return

        # GET /api/picks/<deck_id> or /api/v1/decks/<deck_id>/picks
        picks_match = re.match(r"^/api/picks/([a-z0-9][a-z0-9-]{0,60})$", path) or re.match(
            r"^/api/v1/decks/([a-z0-9][a-z0-9-]{0,60})/picks$", path
        )
        if picks_match:
            if not self._check_api_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            try:
                picks = self.server.store.get_picks(picks_match.group(1))
                self._send_json(200, picks)
            except DeckValidationError as exc:
                self._send_json(404, {"error": str(exc)})
            return

        # GET /api/v1/decks/<deck_id>
        deck_match = re.match(r"^/api/v1/decks/([a-z0-9][a-z0-9-]{0,60})$", path)
        if deck_match:
            if not self._check_api_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            deck = self.server.store.get_deck(deck_match.group(1))
            if deck is None:
                self._send_json(404, {"error": "Deck not found"})
                return
            self._send_json(200, deck)
            return

        # Allow-listed static files only
        target, info = resolve_allowed_static(self.server.config.site_dir, path)
        if target is None:
            code = 404 if info == "not_found" else 403
            self._send_json(code, {"error": "Not found" if code == 404 else "Forbidden"})
            return

        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", info)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        # Confirm endpoint (both /api/confirm and /swipe/api/confirm)
        if path in ("/api/confirm", "/swipe/api/confirm"):
            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
                return
            deck_id = body.get("deck")
            if not isinstance(deck_id, str) or not DECK_ID_RE.match(deck_id):
                self._send_json(400, {"error": "Invalid or missing deck id."})
                return
            deck = self.server.store.get_deck(deck_id)
            if deck is None:
                self._send_json(404, {"error": "Deck not found."})
                return
            try:
                yes_ids, no_ids, skip_ids, other_text = validate_confirm_payload(body, deck)
            except DeckValidationError as exc:
                self._send_json(400, {"error": str(exc)})
                return

            payload = self.server.store.record_confirm(deck, yes_ids, no_ids, skip_ids, other_text)
            target_progress = compute_target_progress(deck, yes_ids)
            payload["target_progress"] = target_progress
            payload["round"] = deck.get("round", 1)
            taste_updated = self._update_taste(deck, yes_ids, no_ids, skip_ids, other_text, payload)
            forwarded, status = forward_confirm(
                self.server.config,
                self.server.store,
                payload,
                override_url=deck.get("webhook_url", ""),
            )
            self._send_json(
                200,
                {
                    "ok": True,
                    "confirm_id": payload["confirm_id"],
                    "forwarded": forwarded,
                    "forward_status": status,
                    "target_progress": target_progress,
                    "taste_updated": taste_updated,
                },
            )
            return

        # API mode: POST /api/decks or /api/v1/decks
        if path in ("/api/decks", "/api/v1/decks"):
            if not self.server.config.api_enabled:
                self._send_json(403, {"error": "API deck creation is disabled. Set SWIPE_API_ENABLED=1 or SWIPE_BACKEND=api."})
                return
            if not self._check_api_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            try:
                body = self._read_json_body()
                created = self.server.store.create_deck(body)
                self._send_json(201, created)
            except (ValueError, DeckValidationError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        # API mode: POST /api/v1/decks/<deck_id>/links
        links_match = re.match(r"^/api/v1/decks/([a-z0-9][a-z0-9-]{0,60})/links$", path)
        if links_match:
            if not self.server.config.api_enabled:
                self._send_json(403, {"error": "API mode is disabled."})
                return
            if not self._check_api_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            try:
                body = self._read_json_body()
                link = self.server.store.create_review_link(
                    links_match.group(1),
                    role=str(body.get("role", "owner")),
                    ttl_seconds=int(body.get("ttl_seconds", 86400)),
                )
                self._send_json(201, link)
            except (ValueError, DeckValidationError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        self._send_json(404, {"error": "Not found"})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        deck_match = re.match(r"^/api/v1/decks/([a-z0-9][a-z0-9-]{0,60})$", parsed.path)
        if deck_match:
            if not self.server.config.api_enabled:
                self._send_json(403, {"error": "API mode is disabled."})
                return
            if not self._check_api_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            if self.server.store.delete_deck(deck_match.group(1)):
                self._send_json(200, {"deleted": True, "deck_id": deck_match.group(1)})
            else:
                self._send_json(404, {"error": "Deck not found"})
            return
        self._send_json(404, {"error": "Not found"})


def create_server(config: Config, store: Optional[DeckStore] = None) -> SwipeDeckHTTPServer:
    return SwipeDeckHTTPServer(config, store=store)

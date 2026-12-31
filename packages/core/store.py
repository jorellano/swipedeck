"""Deck storage, confirm log, privacy-safe logging, and HMAC-SHA256 webhook signing."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import Config
from .deck_schema import DECK_ID_RE, DeckValidationError, validate_deck


def utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sign_payload(raw_body: bytes, secret: bytes, timestamp: Optional[int] = None) -> str:
    """Create an X-Swipe-Signature header value: t=<unix>,v1=<hmac-sha256-hex>."""
    t = int(time.time()) if timestamp is None else int(timestamp)
    msg = f"{t}.".encode("utf-8") + raw_body
    digest = hmac.new(secret, msg, hashlib.sha256).hexdigest()
    return f"t={t},v1={digest}"


def verify_signature(
    raw_body: bytes,
    header_value: str,
    secret: bytes,
    max_age_seconds: int = 300,
    now: Optional[int] = None,
) -> bool:
    """Verify an X-Swipe-Signature header with constant-time comparison and replay window."""
    if not header_value or not secret:
        return False
    parts: Dict[str, str] = {}
    for item in header_value.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            parts[k.strip()] = v.strip()
    t_str = parts.get("t")
    v1 = parts.get("v1")
    if not t_str or not v1 or not t_str.isdigit():
        return False
    t = int(t_str)
    current = int(time.time()) if now is None else int(now)
    if abs(current - t) > max_age_seconds:
        return False
    expected = sign_payload(raw_body, secret, timestamp=t).split("v1=", 1)[1]
    return hmac.compare_digest(expected, v1)


class DeckStore:
    """File-backed store for SwipeDeck decks, confirms, and review links."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._lock = threading.Lock()
        self.ensure_dirs()

    def ensure_dirs(self) -> None:
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self.config.decks_dir.mkdir(parents=True, exist_ok=True)

    def log_event(self, message: str) -> None:
        """Write a privacy-safe operational log line (never include user free-text or secrets)."""
        line = f"{utc_now_iso()} {message}\n"
        with self._lock:
            self.config.data_dir.mkdir(parents=True, exist_ok=True)
            with self.config.confirm_log.open("a", encoding="utf-8") as fh:
                fh.write(line)

    def create_deck(self, deck_data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and save a deck JSON file."""
        deck = validate_deck(deck_data)
        deck_id = deck["id"]
        deck_path = self.config.decks_dir / f"{deck_id}.json"
        with self._lock:
            self.config.decks_dir.mkdir(parents=True, exist_ok=True)
            deck_path.write_text(json.dumps(deck, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return {
            "deck_id": deck_id,
            "title": deck["title"],
            "card_count": len(deck["cards"]),
            "swipe_url": self.config.deck_url(deck_id),
            "path": str(deck_path),
        }

    def get_deck(self, deck_id: str) -> Optional[Dict[str, Any]]:
        """Read a deck JSON by id."""
        if not DECK_ID_RE.match(deck_id):
            return None
        deck_path = self.config.decks_dir / f"{deck_id}.json"
        if not deck_path.is_file():
            return None
        return json.loads(deck_path.read_text(encoding="utf-8"))

    def delete_deck(self, deck_id: str) -> bool:
        """Delete a deck JSON file by id."""
        if not DECK_ID_RE.match(deck_id):
            return False
        deck_path = self.config.decks_dir / f"{deck_id}.json"
        with self._lock:
            if not deck_path.is_file():
                return False
            deck_path.unlink()
            return True

    def read_confirms(self, deck_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Read all confirm records (optionally filtered by deck_id)."""
        if not self.config.confirms_jsonl.is_file():
            return []
        records: List[Dict[str, Any]] = []
        for line in self.config.confirms_jsonl.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if deck_id is None or rec.get("deck_id") == deck_id:
                records.append(rec)
        return records

    def list_decks(self, status_filter: Optional[str] = None) -> List[Dict[str, Any]]:
        """List all decks with their latest confirm status."""
        latest_by_deck: Dict[str, Dict[str, Any]] = {}
        for rec in self.read_confirms():
            did = rec.get("deck_id")
            if isinstance(did, str):
                latest_by_deck[did] = rec

        items: List[Dict[str, Any]] = []
        if self.config.decks_dir.is_dir():
            for path in sorted(self.config.decks_dir.glob("*.json")):
                deck_id = path.stem
                if not DECK_ID_RE.match(deck_id):
                    continue
                try:
                    deck = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                latest = latest_by_deck.get(deck_id)
                status = "confirmed" if latest else "pending"
                if status_filter and status != status_filter:
                    continue
                items.append(
                    {
                        "deck_id": deck_id,
                        "title": deck.get("title", deck_id),
                        "card_count": len(deck.get("cards", [])),
                        "status": status,
                        "confirmed_at": latest.get("confirmed_at") if latest else None,
                        "swipe_url": self.config.deck_url(deck_id),
                    }
                )
        return items

    def record_confirm(
        self,
        deck: Dict[str, Any],
        yes_ids: List[str],
        no_ids: List[str],
        skip_ids: List[str],
        other_text: str,
    ) -> Dict[str, Any]:
        """Build and append a confirm record to confirms.jsonl."""
        deck_id = deck["id"]
        cards = deck.get("cards", [])
        card_map = {c["id"]: c for c in cards}
        decided = set(yes_ids) | set(no_ids) | set(skip_ids)
        undecided = [c["id"] for c in cards if c["id"] not in decided]

        confirm_id = f"cfm_{secrets.token_hex(8)}"
        owner = deck.get("owner") or self.config.owner_label
        payload: Dict[str, Any] = {
            "confirm_id": confirm_id,
            "deck_id": deck_id,
            "title": deck.get("title", deck_id),
            "owner": owner,
            "confirmed_ids": list(yes_ids),
            "rejected": list(no_ids),
            "skipped": list(skip_ids),
            "undecided": undecided,
            "picks": {
                "yes": [{"id": cid, "label": card_map[cid]["label"]} for cid in yes_ids],
                "no": [{"id": cid, "label": card_map[cid]["label"]} for cid in no_ids],
                "skip": [{"id": cid, "label": card_map[cid]["label"]} for cid in skip_ids],
            },
            "other_text": other_text,
            "has_other_text": bool(other_text),
            "confirmed_at": utc_now_iso(),
            "forwarded": False,
            "forward_status": None,
        }

        with self._lock:
            self.config.data_dir.mkdir(parents=True, exist_ok=True)
            with self.config.confirms_jsonl.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False) + "\n")

        # Privacy-safe log: IDs and counts only; NEVER log other_text content.
        self.log_event(
            f"confirm deck={deck_id} id={confirm_id} yes={len(yes_ids)} no={len(no_ids)} "
            f"skip={len(skip_ids)} has_other={bool(other_text)}"
        )
        return payload

    def update_forward_status(self, confirm_id: str, forwarded: bool, status_code: Any) -> None:
        """Update forwarded status for a specific confirm_id in confirms.jsonl."""
        with self._lock:
            if not self.config.confirms_jsonl.is_file():
                return
            lines = self.config.confirms_jsonl.read_text(encoding="utf-8").splitlines()
            updated: List[str] = []
            for line in lines:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    updated.append(line)
                    continue
                if rec.get("confirm_id") == confirm_id:
                    rec["forwarded"] = forwarded
                    rec["forward_status"] = status_code
                updated.append(json.dumps(rec, ensure_ascii=False))
            self.config.confirms_jsonl.write_text("\n".join(updated) + "\n", encoding="utf-8")

    def get_picks(self, deck_id: str) -> Dict[str, Any]:
        """Return latest picks for a deck, or pending status if unconfirmed."""
        deck = self.get_deck(deck_id)
        if deck is None:
            raise DeckValidationError(f"Deck not found: {deck_id!r}")
        records = self.read_confirms(deck_id=deck_id)
        if not records:
            from .taste import compute_target_progress

            pending = {
                "deck_id": deck_id,
                "title": deck.get("title", deck_id),
                "status": "pending",
                "confirm_id": None,
                "yes": [],
                "no": [],
                "skip": [],
                "other_text": "",
                "confirmed_at": None,
                "confirm_count": 0,
            }
            pending["round"] = deck.get("round", 1)
            pending["locked_ids"] = list(deck.get("locked_ids", []) or [])
            pending["target_progress"] = compute_target_progress(deck, [])
            return pending
        from .taste import compute_target_progress

        latest = records[-1]
        result = {
            "deck_id": deck_id,
            "title": deck.get("title", deck_id),
            "status": "confirmed",
            "confirm_id": latest.get("confirm_id"),
            "yes": latest.get("confirmed_ids", []),
            "no": latest.get("rejected", []),
            "skip": latest.get("skipped", []),
            "other_text": latest.get("other_text", ""),
            "confirmed_at": latest.get("confirmed_at"),
            "confirm_count": len(records),
        }
        result["round"] = deck.get("round", 1)
        result["locked_ids"] = list(deck.get("locked_ids", []) or [])
        result["target_progress"] = compute_target_progress(deck, latest.get("confirmed_ids", []))
        return result

    def create_review_link(self, deck_id: str, role: str = "owner", ttl_seconds: int = 86400) -> Dict[str, Any]:
        """Create a tokenised review link record (used in API mode)."""
        if role not in ("owner", "guest"):
            raise DeckValidationError("Review link role must be 'owner' or 'guest'.")
        if self.get_deck(deck_id) is None:
            raise DeckValidationError(f"Deck not found: {deck_id!r}")
        token = secrets.token_urlsafe(24)
        expires_at = int(time.time()) + max(60, int(ttl_seconds))
        entry = {
            "token": token,
            "deck_id": deck_id,
            "role": role,
            "expires_at": expires_at,
            "url": f"{self.config.deck_url(deck_id)}&token={token}",
        }
        with self._lock:
            links: Dict[str, Any] = {}
            if self.config.review_links_file.is_file():
                try:
                    links = json.loads(self.config.review_links_file.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    links = {}
            links[token] = entry
            self.config.review_links_file.write_text(json.dumps(links, indent=2) + "\n", encoding="utf-8")
        return entry

    def check_review_link(self, token: str, deck_id: str, now: Optional[int] = None) -> bool:
        """Return True when token is a stored review link for deck_id that is not expired.

        An empty, unknown, or expired token returns False. A token for a different
        deck returns False. The comparison of the stored token is constant time.
        """
        if not token or not deck_id or not DECK_ID_RE.match(deck_id):
            return False
        if not self.config.review_links_file.is_file():
            return False
        try:
            links = json.loads(self.config.review_links_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        if not isinstance(links, dict):
            return False
        entry = None
        for stored_token, candidate in links.items():
            if hmac.compare_digest(stored_token.encode("utf-8"), token.encode("utf-8")):
                entry = candidate
        if not isinstance(entry, dict) or entry.get("deck_id") != deck_id:
            return False
        try:
            expires_at = int(entry.get("expires_at"))
        except (TypeError, ValueError):
            return False
        current = int(time.time()) if now is None else int(now)
        return current < expires_at

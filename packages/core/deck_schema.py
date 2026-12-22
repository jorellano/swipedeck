"""Validation for SwipeDeck deck JSON and confirm payloads."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Set, Tuple

DECK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
CARD_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
MAX_CARDS = 200
MAX_OTHER_TEXT = 4000
MAX_TARGET = 1000


class DeckValidationError(ValueError):
    """Raised when a deck or confirm payload fails schema validation."""


def slugify_deck_id(text: str) -> str:
    """Convert a deck title into a valid lowercase slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:60].strip("-")
    return slug or "deck"


def validate_deck(data: Any) -> Dict[str, Any]:
    """Validate and normalize a deck dictionary."""
    if not isinstance(data, dict):
        raise DeckValidationError("Deck must be a JSON object.")

    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        raise DeckValidationError("Deck requires a non-empty string 'title'.")
    title = title.strip()

    raw_id = data.get("id")
    if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
        deck_id = slugify_deck_id(title)
    elif isinstance(raw_id, str):
        deck_id = raw_id.strip()
    else:
        raise DeckValidationError("Deck 'id' must be a string.")

    if not DECK_ID_RE.match(deck_id):
        raise DeckValidationError(
            f"Invalid deck id {deck_id!r}: use lowercase letters, digits, and hyphens (1-61 chars)."
        )

    raw_cards = data.get("cards")
    if not isinstance(raw_cards, list) or not raw_cards:
        raise DeckValidationError("Deck requires a non-empty 'cards' array.")
    if len(raw_cards) > MAX_CARDS:
        raise DeckValidationError(f"Deck cannot exceed {MAX_CARDS} cards.")

    seen_ids: Set[str] = set()
    cards: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_cards):
        if not isinstance(item, dict):
            raise DeckValidationError(f"Card at index {idx} must be an object.")
        cid = item.get("id")
        if not isinstance(cid, str) or not CARD_ID_RE.match(cid.strip()):
            raise DeckValidationError(
                f"Card at index {idx} has invalid 'id': {cid!r}."
            )
        cid = cid.strip()
        if cid in seen_ids:
            raise DeckValidationError(f"Duplicate card id: {cid!r}.")
        seen_ids.add(cid)

        label = item.get("label")
        if not isinstance(label, str) or not label.strip():
            raise DeckValidationError(f"Card {cid!r} requires a non-empty 'label'.")

        card: Dict[str, Any] = {
            "id": cid,
            "label": label.strip(),
        }
        if isinstance(item.get("note"), str) and item["note"].strip():
            card["note"] = item["note"].strip()
        if isinstance(item.get("image"), str) and item["image"].strip():
            img = item["image"].strip()
            if ".." in img or img.startswith("//"):
                raise DeckValidationError(f"Card {cid!r} has unsafe image path: {img!r}.")
            card["image"] = img
        if item.get("other") is True:
            card["other"] = True
        if isinstance(item.get("tags"), list):
            card["tags"] = [str(t).strip() for t in item["tags"] if str(t).strip()]
        cards.append(card)

    normalized: Dict[str, Any] = {
        "id": deck_id,
        "title": title,
        "cards": cards,
    }
    for opt in ("summary", "intro_title", "intro_style", "owner", "webhook_url"):
        val = data.get(opt)
        if isinstance(val, str) and val.strip():
            normalized[opt] = val.strip()

    # Optional iterative target-count loop fields. Omitted fields stay omitted
    # so existing decks remain unchanged (backward compatible).
    for key in ("target_approvals", "round"):
        if key in data and data[key] is not None:
            val = data[key]
            if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                raise DeckValidationError(f"Deck '{key}' must be a positive integer.")
            if val > MAX_TARGET:
                raise DeckValidationError(f"Deck '{key}' cannot exceed {MAX_TARGET}.")
            normalized[key] = val

    parent = data.get("parent_deck_id")
    if parent is not None:
        if not isinstance(parent, str) or not DECK_ID_RE.match(parent.strip()):
            raise DeckValidationError(
                "Deck 'parent_deck_id' must be a lowercase slug (letters, digits, hyphens)."
            )
        normalized["parent_deck_id"] = parent.strip()

    locked = data.get("locked_ids")
    if locked is not None:
        if not isinstance(locked, list):
            raise DeckValidationError("Deck 'locked_ids' must be a list of card IDs.")
        if len(locked) > MAX_CARDS:
            raise DeckValidationError(f"Deck 'locked_ids' cannot exceed {MAX_CARDS} items.")
        clean_locked: List[str] = []
        for lid in locked:
            if not isinstance(lid, str) or not CARD_ID_RE.match(lid.strip()):
                raise DeckValidationError(f"Invalid card id in 'locked_ids': {lid!r}.")
            if lid.strip() not in clean_locked:
                clean_locked.append(lid.strip())
        normalized["locked_ids"] = clean_locked

    return normalized


def validate_confirm_payload(
    body: Any,
    deck: Dict[str, Any],
) -> Tuple[List[str], List[str], List[str], str]:
    """Validate a confirm request against a known deck.

    Returns (yes_ids, no_ids, skip_ids, other_text).
    """
    if not isinstance(body, dict):
        raise DeckValidationError("Confirm body must be a JSON object.")

    picks = body.get("picks")
    if not isinstance(picks, dict):
        raise DeckValidationError("Confirm body requires a 'picks' object.")

    known_ids = {c["id"] for c in deck.get("cards", [])}

    def _clean_list(key: str) -> List[str]:
        raw = picks.get(key, [])
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise DeckValidationError(f"picks.{key} must be a list of card IDs.")
        out: List[str] = []
        seen: Set[str] = set()
        for cid in raw:
            if not isinstance(cid, str) or cid not in known_ids:
                raise DeckValidationError(f"Unknown card id in picks.{key}: {cid!r}.")
            if cid not in seen:
                seen.add(cid)
                out.append(cid)
        return out

    yes_ids = _clean_list("yes")
    no_ids = _clean_list("no")
    skip_ids = _clean_list("skip")

    overlap = (set(yes_ids) & set(no_ids)) | (set(yes_ids) & set(skip_ids)) | (set(no_ids) & set(skip_ids))
    if overlap:
        raise DeckValidationError(f"Card IDs cannot appear in multiple pick buckets: {sorted(overlap)}")

    other_raw = body.get("other_text", "")
    if other_raw is None:
        other_text = ""
    elif isinstance(other_raw, str):
        other_text = other_raw.strip()[:MAX_OTHER_TEXT]
    else:
        raise DeckValidationError("other_text must be a string.")

    return yes_ids, no_ids, skip_ids, other_text

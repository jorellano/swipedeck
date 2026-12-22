"""Automatic taste profile and target-count progress for SwipeDeck.

After every Confirm, SwipeDeck updates two private files in SWIPE_DATA_DIR:
- taste.json: structured state (tag weights, liked and rejected cards, notes, sessions).
- TASTE.md: a short, agent-ready Markdown summary of taste.json.

Both files stay outside site/ and are never served by the static allow-list.
Every Confirm updates them, including Confirms sent through the share proxy in vote mode.
The optional view-only preview mode blocks Confirm and never writes here.
Zero external dependencies (Python standard library only).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .store import utc_now_iso

TASTE_VERSION = 1
MAX_NOTES = 10
MAX_NOTE_CHARS = 280
MAX_CARD_ENTRIES = 50
MAX_SESSIONS = 50

_taste_lock = threading.Lock()


def taste_json_path(data_dir: Path) -> Path:
    return Path(data_dir) / "taste.json"


def taste_md_path(data_dir: Path) -> Path:
    return Path(data_dir) / "TASTE.md"


def empty_taste() -> Dict[str, Any]:
    return {
        "version": TASTE_VERSION,
        "updated_at": None,
        "confirm_count": 0,
        "tag_weights": {},
        "liked": [],
        "rejected": [],
        "notes": [],
        "sessions": [],
    }


def load_taste(data_dir: Path) -> Dict[str, Any]:
    """Read taste.json, or return an empty profile if it is missing or unreadable."""
    path = taste_json_path(data_dir)
    taste = empty_taste()
    if not path.is_file():
        return taste
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return taste
    if not isinstance(raw, dict):
        return taste
    for key in taste:
        if key in raw and isinstance(raw[key], type(taste[key])):
            taste[key] = raw[key]
    return taste


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _clean_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _card_entry(card: Dict[str, Any], deck_id: str, round_no: int) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "id": card.get("id", ""),
        "label": _clean_text(card.get("label", ""), 120),
        "tags": [str(t) for t in card.get("tags", []) if str(t).strip()],
        "deck_id": deck_id,
        "round": round_no,
    }
    note = _clean_text(card.get("note", ""), 160)
    if note:
        entry["note"] = note
    return entry


def compute_target_progress(
    deck: Dict[str, Any],
    yes_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Compute target-count progress for a deck from locked_ids and approved yes_ids."""
    locked = [x for x in deck.get("locked_ids", []) or [] if isinstance(x, str)]
    approved = set(locked) | set(yes_ids or [])
    approved_count = len(approved)
    target = deck.get("target_approvals")
    if isinstance(target, bool) or not isinstance(target, int) or target < 1:
        return {
            "target_approvals": None,
            "approved_count": approved_count,
            "remaining_slots": 0,
            "status": "complete",
        }
    return {
        "target_approvals": target,
        "approved_count": approved_count,
        "remaining_slots": max(0, target - approved_count),
        "status": "complete" if approved_count >= target else "needs_more",
    }


def apply_confirm(
    taste: Dict[str, Any],
    deck: Dict[str, Any],
    yes_ids: List[str],
    no_ids: List[str],
    skip_ids: List[str],
    other_text: str,
    confirm_id: str = "",
    confirmed_at: str = "",
) -> Dict[str, Any]:
    """Update taste state in place from one Confirm. Skip ids stay neutral."""
    deck_id = str(deck.get("id", ""))
    round_no = deck.get("round", 1)
    if isinstance(round_no, bool) or not isinstance(round_no, int) or round_no < 1:
        round_no = 1
    card_map = {c.get("id"): c for c in deck.get("cards", []) if isinstance(c, dict)}
    weights: Dict[str, int] = dict(taste.get("tag_weights", {}))

    for cid in yes_ids:
        card = card_map.get(cid)
        if not card:
            continue
        for tag in card.get("tags", []) or []:
            tag = str(tag).strip()
            if tag:
                weights[tag] = int(weights.get(tag, 0)) + 1
        taste["liked"].append(_card_entry(card, deck_id, round_no))

    for cid in no_ids:
        card = card_map.get(cid)
        if not card:
            continue
        for tag in card.get("tags", []) or []:
            tag = str(tag).strip()
            if tag:
                weights[tag] = int(weights.get(tag, 0)) - 1
        taste["rejected"].append(_card_entry(card, deck_id, round_no))

    # skip_ids are neutral: no weight change and no liked/rejected entry.
    del skip_ids

    note = _clean_text(other_text, MAX_NOTE_CHARS)
    if note:
        taste["notes"].append({"text": note, "deck_id": deck_id, "round": round_no})

    progress = compute_target_progress(deck, yes_ids)
    session: Dict[str, Any] = {
        "deck_id": deck_id,
        "round": round_no,
        "approved_count": progress["approved_count"],
        "yes_count": len(yes_ids),
        "no_count": len(no_ids),
        "target_approvals": progress["target_approvals"],
        "status": progress["status"],
        "confirm_id": confirm_id,
        "confirmed_at": confirmed_at or utc_now_iso(),
    }
    if deck.get("parent_deck_id"):
        session["parent_deck_id"] = deck["parent_deck_id"]
    taste["sessions"].append(session)

    taste["tag_weights"] = dict(sorted(weights.items(), key=lambda kv: (-kv[1], kv[0])))
    taste["liked"] = taste["liked"][-MAX_CARD_ENTRIES:]
    taste["rejected"] = taste["rejected"][-MAX_CARD_ENTRIES:]
    taste["notes"] = taste["notes"][-MAX_NOTES:]
    taste["sessions"] = taste["sessions"][-MAX_SESSIONS:]
    taste["confirm_count"] = int(taste.get("confirm_count", 0)) + 1
    taste["updated_at"] = utc_now_iso()
    taste["version"] = TASTE_VERSION
    return taste


def _md(text: Any) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def render_taste_md(taste: Dict[str, Any]) -> str:
    """Render the taste profile as plain Markdown for AI agents."""
    weights: Dict[str, int] = taste.get("tag_weights", {}) or {}
    liked_tags = sorted(
        ((t, w) for t, w in weights.items() if w > 0), key=lambda kv: (-kv[1], kv[0])
    )
    rejected_tags = sorted(
        ((t, w) for t, w in weights.items() if w < 0), key=lambda kv: (kv[1], kv[0])
    )

    lines: List[str] = [
        "# Taste Profile",
        "",
        "SwipeDeck updates this file after every Confirm.",
        "Read it before you generate the next round of designs.",
        "",
        f"- Confirms recorded: {int(taste.get('confirm_count', 0))}",
        f"- Last update: {taste.get('updated_at') or 'never'}",
        "",
        "## Top Liked Directions/Tags",
        "",
    ]
    if liked_tags:
        lines += [f"- {_md(t)} (weight +{w})" for t, w in liked_tags[:15]]
    else:
        lines.append("- No liked tags yet.")
    liked_cards = taste.get("liked", []) or []
    if liked_cards:
        lines += ["", "Liked cards (most recent last):", ""]
        for c in liked_cards[-10:]:
            tags = ", ".join(c.get("tags", []) or [])
            suffix = f" [{_md(tags)}]" if tags else ""
            lines.append(f"- {_md(c.get('label', ''))} ({_md(c.get('deck_id', ''))}, round {c.get('round', 1)}){suffix}")

    lines += ["", "## Avoid / Rejected Tags", ""]
    if rejected_tags:
        lines += [f"- {_md(t)} (weight {w})" for t, w in rejected_tags[:15]]
    else:
        lines.append("- No rejected tags yet.")
    rejected_cards = taste.get("rejected", []) or []
    if rejected_cards:
        lines += ["", "Rejected cards (most recent last):", ""]
        for c in rejected_cards[-10:]:
            tags = ", ".join(c.get("tags", []) or [])
            suffix = f" [{_md(tags)}]" if tags else ""
            lines.append(f"- {_md(c.get('label', ''))} ({_md(c.get('deck_id', ''))}, round {c.get('round', 1)}){suffix}")

    lines += ["", "## Recent Direction Notes", ""]
    notes = taste.get("notes", []) or []
    if notes:
        for n in notes:
            lines.append(f"- {_md(n.get('text', ''))} ({_md(n.get('deck_id', ''))}, round {n.get('round', 1)})")
    else:
        lines.append("- No direction notes yet.")

    lines += ["", "## Session History", ""]
    sessions = taste.get("sessions", []) or []
    if sessions:
        lines.append("| Deck ID | Round | Approved | Target | Status |")
        lines.append("|---|---|---|---|---|")
        for s in sessions:
            target = s.get("target_approvals")
            lines.append(
                f"| {_md(s.get('deck_id', ''))} | {s.get('round', 1)} | {s.get('approved_count', 0)} | "
                f"{target if target is not None else '-'} | {_md(s.get('status', ''))} |"
            )
    else:
        lines.append("- No sessions yet.")
    lines.append("")
    return "\n".join(lines)


def update_taste_from_confirm(
    data_dir: Path,
    deck: Dict[str, Any],
    yes_ids: List[str],
    no_ids: List[str],
    skip_ids: List[str],
    other_text: str,
    confirm_id: str = "",
    confirmed_at: str = "",
) -> Dict[str, Any]:
    """Apply one Confirm and write taste.json and TASTE.md atomically."""
    with _taste_lock:
        taste = load_taste(data_dir)
        apply_confirm(taste, deck, yes_ids, no_ids, skip_ids, other_text, confirm_id, confirmed_at)
        _atomic_write(taste_json_path(data_dir), json.dumps(taste, indent=2, ensure_ascii=False) + "\n")
        _atomic_write(taste_md_path(data_dir), render_taste_md(taste))
        return taste


def read_taste_md(data_dir: Path) -> str:
    path = taste_md_path(data_dir)
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return render_taste_md(load_taste(data_dir))


def reset_taste(data_dir: Path) -> List[str]:
    """Delete taste.json and TASTE.md. Return the names of removed files."""
    removed: List[str] = []
    with _taste_lock:
        for path in (taste_json_path(data_dir), taste_md_path(data_dir)):
            if path.is_file():
                path.unlink()
                removed.append(path.name)
    return removed

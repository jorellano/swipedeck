"""HMAC-SHA256 signed webhook delivery with SSRF guard and retry support."""

from __future__ import annotations

import ipaddress
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Tuple

from ..core.config import Config
from ..core.store import DeckStore, sign_payload


def is_allowed_webhook_url(url: str, allow_private: bool = False) -> Tuple[bool, str]:
    """Validate webhook URL scheme and guard against SSRF to private ranges."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("https", "http"):
        return False, "Webhook URL must use https (or http when private webhooks are allowed)."
    if not parsed.hostname:
        return False, "Webhook URL is missing a hostname."
    if not allow_private:
        if parsed.scheme != "https":
            return False, "Webhook URL must use https unless SWIPE_ALLOW_PRIVATE_WEBHOOK=1."
        host = parsed.hostname.lower()
        if host in ("localhost", "localhost.localdomain"):
            return False, "Private/loopback webhook URLs are blocked by default."
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False, "Private IP webhook targets are blocked by default."
        except ValueError:
            pass
    return True, ""


def post_webhook_once(url: str, payload: Dict[str, Any], secret: bytes, timeout: int = 10) -> Any:
    """POST JSON payload once with X-Swipe-Signature header."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "swipedeck/0.1",
    }
    if secret:
        headers["X-Swipe-Signature"] = sign_payload(raw, secret)
    req = urllib.request.Request(url, data=raw, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception as exc:
        return f"error:{type(exc).__name__}"


def forward_confirm(
    config: Config,
    store: DeckStore,
    payload: Dict[str, Any],
    override_url: str = "",
) -> Tuple[bool, Any]:
    """Forward a confirm payload to the configured webhook with 2 attempts."""
    target = override_url or config.webhook_url
    if not target:
        return False, "no-webhook"

    ok_url, reason = is_allowed_webhook_url(target, allow_private=config.allow_private_webhook)
    if not ok_url:
        store.log_event(f"webhook_blocked id={payload.get('confirm_id')} reason={reason}")
        return False, f"blocked:{reason}"

    secret = config.resolve_webhook_secret()
    status: Any = None
    for attempt in (1, 2):
        status = post_webhook_once(target, payload, secret)
        if isinstance(status, int) and 200 <= status < 300:
            store.update_forward_status(payload["confirm_id"], True, status)
            store.log_event(f"webhook_ok id={payload['confirm_id']} status={status} attempt={attempt}")
            return True, status
        if attempt == 1:
            time.sleep(0.5)

    store.update_forward_status(payload["confirm_id"], False, status)
    store.log_event(f"webhook_fail id={payload['confirm_id']} status={status}")
    return False, status


def resend_failed(config: Config, store: DeckStore) -> Dict[str, int]:
    """Retry forwarding all confirm records with forwarded=False."""
    attempted = 0
    succeeded = 0
    failed = 0
    for rec in store.read_confirms():
        if rec.get("forwarded"):
            continue
        attempted += 1
        ok, _ = forward_confirm(config, store, rec)
        if ok:
            succeeded += 1
        else:
            failed += 1
    return {"attempted": attempted, "succeeded": succeeded, "failed": failed}

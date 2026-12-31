"""Password-gated share proxy for SwipeDeck.

There is one Confirm flow: whoever opens a deck link swipes and taps Confirm,
and the Confirm is saved to confirms.jsonl and updates the taste profile.

Modes:
- vote (default): optional scrypt password gate + signed HttpOnly cookie + rate
  limiting. Confirm (POST /api/confirm) is forwarded to the local SwipeDeck server.
  Admin and picks API routes are blocked.
- view-only (alias: guest-view-only): optional read-only preview. Blocks all write
  methods (POST /api/confirm returns 403), blocks admin/picks APIs, and injects
  guest-copy.js to remove Confirm controls.
- public-password: backward-compatible alias for vote.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import ipaddress
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.config import Config

GUEST_COPY_JS_PATH = Path(__file__).resolve().parent / "static" / "guest-copy.js"
VIEW_ONLY_MODES = {"view-only", "guest-view-only"}
VOTE_MODES = {"vote", "public-password"}
CONFIRM_PATHS = {"/api/confirm", "/swipe/api/confirm"}


def is_view_only_mode(mode: str) -> bool:
    """Return True for view-only preview modes (including the legacy alias)."""
    if mode not in VIEW_ONLY_MODES | VOTE_MODES:
        raise ValueError(f"Unknown proxy mode: {mode!r}")
    return mode in VIEW_ONLY_MODES
COOKIE_NAME = "swipedeck_session"
MAX_FAILED_ATTEMPTS = 8
WINDOW_SECONDS = 300


def hash_password(password: str) -> str:
    """Create a portable scrypt password hash: scrypt$<salt_hex>$<dk_hex>."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a scrypt$<salt>$<dk> hash."""
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
    return hmac.compare_digest(dk, expected)


def sign_session(cookie_secret: str, ttl_seconds: int = 86400) -> str:
    exp = int(time.time()) + ttl_seconds
    nonce = secrets.token_hex(8)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(cookie_secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session(cookie_value: str, cookie_secret: str) -> bool:
    if not cookie_value or not cookie_secret:
        return False
    parts = cookie_value.split(".")
    if len(parts) != 3:
        return False
    exp_s, nonce, sig = parts
    if not exp_s.isdigit() or int(exp_s) < int(time.time()):
        return False
    payload = f"{exp_s}.{nonce}"
    expected = hmac.new(cookie_secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


LOGIN_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SwipeDeck Access</title>
<style>
  body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0b0c10;color:#f5f7fa;font-family:-apple-system,BlinkMacSystemFont,sans-serif}
  form{width:100%;max-width:340px;background:#151821;padding:24px;border-radius:16px;box-shadow:0 12px 32px rgba(0,0,0,.45)}
  h1{margin:0 0 12px;font-size:20px}
  input{width:100%;box-sizing:border-box;padding:12px;border-radius:10px;border:1px solid #2f3648;background:#10131a;color:#fff;font-size:16px;margin-bottom:12px}
  button{width:100%;padding:12px;border:0;border-radius:10px;background:#22c55e;color:#06130a;font-size:16px;font-weight:700;cursor:pointer}
  p{color:#ef4444;font-size:14px;margin:8px 0 0}
</style>
</head>
<body>
<form method="POST" action="/_auth/login">
  <h1>Enter password</h1>
  <input type="hidden" name="next" value="{next_url}">
  <input type="password" name="password" placeholder="Password" required autofocus>
  <button type="submit">Continue</button>
  {error_html}
</form>
</body>
</html>
"""


DEFAULT_NEXT_URL = "/swipe/"


def _has_control_chars(value: str) -> bool:
    """Return True when value contains an ASCII control character or DEL."""
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _safe_next_url(raw: str) -> str:
    """Return raw only when it is a same-origin path. Otherwise return /swipe/.

    A safe value starts with one slash. It does not start with two slashes.
    It does not start with a slash and a backslash. It has no
    backslash, no control character, and an empty scheme and network location.
    """
    if not raw or _has_control_chars(raw) or "\\" in raw:
        return DEFAULT_NEXT_URL
    if not raw.startswith("/") or raw.startswith("//"):
        return DEFAULT_NEXT_URL
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme or parts.netloc:
        return DEFAULT_NEXT_URL
    decoded = urllib.parse.unquote(raw)
    if decoded != raw and (_has_control_chars(decoded) or "\\" in decoded):
        return DEFAULT_NEXT_URL
    return raw


def _upstream_target(upstream_url: str, request_target: str) -> Optional[str]:
    """Build the upstream URL from a request target in origin form.

    Return None when the target is not a path that starts with one slash, or
    when it contains a backslash, a space, or a control character, before or
    after percent-decoding. The result
    always uses the scheme and the host of upstream_url.
    """
    if not request_target.startswith("/") or request_target.startswith("//"):
        return None
    if _has_control_chars(request_target) or "\\" in request_target or " " in request_target:
        return None
    base = urllib.parse.urlsplit(upstream_url)
    if base.scheme not in ("http", "https") or not base.netloc:
        return None
    target = urllib.parse.urlsplit(request_target)
    if target.scheme or target.netloc:
        return None
    decoded = urllib.parse.unquote(request_target)
    if decoded.startswith("//") or "\\" in decoded or _has_control_chars(decoded) or " " in decoded:
        return None
    return urllib.parse.urlunsplit((base.scheme, base.netloc, target.path or "/", target.query, ""))


def is_loopback_bind(host: str) -> bool:
    """Return True when host is localhost or a loopback IP address."""
    value = (host or "").strip().strip("[]").lower()
    if value == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(value)
    except ValueError:
        return False
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        return mapped.is_loopback
    return addr.is_loopback


class ShareProxyConfigError(ValueError):
    """Raised when the share proxy must not start with the given settings."""


class SwipeProxyServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        config: Config,
        upstream_url: Optional[str] = None,
        view_only: bool = True,
        bind_host: Optional[str] = None,
        bind_port: Optional[int] = None,
        mode: Optional[str] = None,
    ) -> None:
        self.config = config
        self.upstream_url = (upstream_url or f"http://{config.host}:{config.port}").rstrip("/")
        if mode is not None:
            view_only = is_view_only_mode(mode)
            self.mode = "view-only" if view_only else "vote"
        else:
            self.mode = "view-only" if view_only else "vote"
        self.view_only = view_only
        self.cookie_secret = config.cookie_secret or secrets.token_hex(32)
        self.failed_logins: Dict[str, List[float]] = {}
        host = bind_host if bind_host is not None else config.guest_host
        port = bind_port if bind_port is not None else config.guest_port
        if not config.guest_password_hash and not is_loopback_bind(host):
            raise ShareProxyConfigError(
                f"Refusing to start the share proxy on {host!r} with no password. "
                "Set SWIPE_GUEST_PASSWORD_HASH (run: swipe-deck hash-password), "
                "or bind the proxy to 127.0.0.1."
            )
        super().__init__((host, port), SwipeProxyHandler)

    def is_rate_limited(self, ip: str) -> bool:
        now = time.time()
        recent = [t for t in self.failed_logins.get(ip, []) if now - t < WINDOW_SECONDS]
        self.failed_logins[ip] = recent
        return len(recent) >= MAX_FAILED_ATTEMPTS

    def record_failure(self, ip: str) -> None:
        self.failed_logins.setdefault(ip, []).append(time.time())


class SwipeProxyHandler(BaseHTTPRequestHandler):
    server: SwipeProxyServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _is_authenticated(self) -> bool:
        if not self.server.config.guest_password_hash:
            return True
        raw_cookie = self.headers.get("Cookie", "")
        cookie = SimpleCookie()
        cookie.load(raw_cookie)
        morsel = cookie.get(COOKIE_NAME)
        if not morsel:
            return False
        return verify_session(morsel.value, self.server.cookie_secret)

    def _send_login_page(self, next_url: str = "/swipe/", error: str = "") -> None:
        err_html = f"<p>{html.escape(error, quote=True)}</p>" if error else ""
        safe_next = html.escape(_safe_next_url(next_url), quote=True)
        # Use literal replacement. str.format fails on the CSS braces in LOGIN_HTML.
        page = LOGIN_HTML.replace("{error_html}", err_html).replace("{next_url}", safe_next)
        body = page.encode("utf-8")
        self.send_response(401 if error else 200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_content_length(self) -> Optional[int]:
        """Return the Content-Length value, or None when it is not a valid number.

        A missing header is 0. A value that is not an integer, or is below 0,
        is not valid.
        """
        raw = self.headers.get("Content-Length", "0").strip()
        if not re.fullmatch(r"[0-9]+", raw):
            return None
        return int(raw)

    def _proxy_request(self, method: str, body: Optional[bytes] = None) -> None:
        url = _upstream_target(self.server.upstream_url, self.path)
        if url is None:
            self._send_json(400, {"error": "Bad request path."})
            return
        headers: Dict[str, str] = {}
        if "Content-Type" in self.headers:
            headers["Content-Type"] = self.headers["Content-Type"]
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                status = resp.status
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
                data = resp.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            ctype = exc.headers.get("Content-Type", "application/json")
            data = exc.read()
        except Exception as exc:
            self._send_json(502, {"error": f"Upstream error: {type(exc).__name__}"})
            return

        if self.server.view_only and "text/html" in ctype and b"</body>" in data:
            inject = b'<script src="/swipe/guest-copy.js"></script></body>'
            data = data.replace(b"</body>", inject, 1)

        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/health":
            self._send_json(200, {"ok": True, "proxy": True, "mode": self.server.mode, "view_only": self.server.view_only})
            return

        if path == "/_auth/login":
            self._send_login_page()
            return

        if not self._is_authenticated():
            self._send_login_page(next_url=self.path)
            return

        if self.server.view_only and path == "/swipe/guest-copy.js":
            data = GUEST_COPY_JS_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path.startswith("/api/"):
            msg = "View-only preview mode: API access is disabled." if self.server.view_only else "Share proxy: API access is disabled."
            self._send_json(403, {"error": msg})
            return

        self._proxy_request("GET")

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/_auth/login":
            ip = self.client_address[0]
            if self.server.is_rate_limited(ip):
                self._send_login_page(error="Too many attempts. Try again later.")
                return
            length = self._read_content_length()
            if length is None:
                self.close_connection = True
                self._send_json(400, {"error": "Bad Content-Length."})
                return
            raw = self.rfile.read(min(length, 4096)).decode("utf-8", errors="ignore")
            form = urllib.parse.parse_qs(raw)
            pwd = (form.get("password") or [""])[0]
            nxt = (form.get("next") or ["/swipe/"])[0]
            if verify_password(pwd, self.server.config.guest_password_hash):
                token = sign_session(self.server.cookie_secret)
                self.send_response(302)
                self.send_header(
                    "Set-Cookie",
                    f"{COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax",
                )
                self.send_header("Location", _safe_next_url(nxt))
                self.end_headers()
                return
            self.server.record_failure(ip)
            self._send_login_page(next_url=nxt, error="Invalid password.")
            return

        if self.server.view_only:
            self._send_json(403, {"error": "View-only preview mode: confirm and writes are disabled."})
            return

        if not self._is_authenticated():
            self._send_json(401, {"error": "Authentication required."})
            return

        if path not in CONFIRM_PATHS:
            self._send_json(403, {"error": "Share proxy: only Confirm is allowed."})
            return

        length = self._read_content_length()
        if length is None:
            self.close_connection = True
            self._send_json(400, {"error": "Bad Content-Length."})
            return
        body = self.rfile.read(min(length, self.server.config.max_body_bytes))
        self._proxy_request("POST", body=body)

    def do_DELETE(self) -> None:
        if self.server.view_only:
            self._send_json(403, {"error": "Share proxy: writes are disabled."})
            return
        self._send_json(405, {"error": "Method not allowed"})

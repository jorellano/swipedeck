"""Environment-driven configuration for SwipeDeck.

All settings come from environment variables or an optional .env file.
Zero hardcoded personal paths, hostnames, ports, or secrets.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping, Optional


def parse_env_file(env_path: Path) -> Dict[str, str]:
    """Parse a simple KEY=VALUE .env file without modifying os.environ."""
    values: Dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def _bool_env(val: Optional[str], default: bool = False) -> bool:
    if val is None or val == "":
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Config:
    backend: str
    host: str
    port: int
    base_url: str
    data_dir: Path
    site_dir: Path
    owner_label: str
    mode: str
    webhook_url: str
    webhook_secret: str
    webhook_secret_file: Optional[Path]
    allow_private_webhook: bool
    api_enabled: bool
    api_key_hash: str
    guest_host: str
    guest_port: int
    guest_password_hash: str
    cookie_secret: str
    guest_sms_number: str
    max_body_bytes: int = 64 * 1024

    @property
    def decks_dir(self) -> Path:
        return self.site_dir / "swipe" / "decks"

    @property
    def viewer_dir(self) -> Path:
        return self.site_dir / "swipe"

    @property
    def confirms_jsonl(self) -> Path:
        return self.data_dir / "confirms.jsonl"

    @property
    def confirm_log(self) -> Path:
        return self.data_dir / "confirm.log"

    @property
    def review_links_file(self) -> Path:
        return self.data_dir / "review_links.json"

    def resolve_webhook_secret(self) -> bytes:
        """Return signing secret bytes from env or external secret file."""
        if self.webhook_secret:
            return self.webhook_secret.encode("utf-8")
        if self.webhook_secret_file and self.webhook_secret_file.is_file():
            return self.webhook_secret_file.read_bytes().strip()
        return b""

    def deck_url(self, deck_id: str) -> str:
        base = self.base_url.rstrip("/")
        return f"{base}/swipe/?deck={deck_id}"


def load_config(
    env: Optional[Mapping[str, str]] = None,
    env_file: Optional[Path] = None,
    cwd: Optional[Path] = None,
) -> Config:
    """Load SwipeDeck configuration from env vars and optional .env file."""
    base_dir = Path(cwd) if cwd else Path.cwd()
    file_vars: Dict[str, str] = {}
    candidate_env = env_file if env_file is not None else (base_dir / ".env")
    if candidate_env.is_file():
        file_vars = parse_env_file(candidate_env)

    merged: Dict[str, str] = dict(file_vars)
    source = os.environ if env is None else env
    for k, v in source.items():
        if k.startswith("SWIPE_"):
            merged[k] = v

    backend = merged.get("SWIPE_BACKEND", "home").strip().lower() or "home"
    if backend not in ("home", "server", "api"):
        raise ValueError(f"Unsupported SWIPE_BACKEND: {backend!r} (expected home, server, or api)")

    host = merged.get("SWIPE_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(merged.get("SWIPE_PORT", "8080"))
    default_base = f"http://{host}:{port}"
    base_url = merged.get("SWIPE_BASE_URL", default_base).strip() or default_base

    data_raw = merged.get("SWIPE_DATA_DIR", str(base_dir / "data")).strip()
    site_raw = merged.get("SWIPE_SITE_DIR", str(base_dir / "site")).strip()
    data_dir = Path(data_raw).expanduser()
    site_dir = Path(site_raw).expanduser()
    if not data_dir.is_absolute():
        data_dir = (base_dir / data_dir).resolve()
    if not site_dir.is_absolute():
        site_dir = (base_dir / site_dir).resolve()

    default_mode = "public-password" if backend == "server" else "private"
    mode = merged.get("SWIPE_MODE", default_mode).strip().lower() or default_mode

    secret_file_raw = merged.get("SWIPE_WEBHOOK_SECRET_FILE", "").strip()
    secret_file = Path(secret_file_raw).expanduser() if secret_file_raw else None

    api_enabled = _bool_env(merged.get("SWIPE_API_ENABLED"), default=(backend == "api"))
    allow_private_webhook = _bool_env(
        merged.get("SWIPE_ALLOW_PRIVATE_WEBHOOK"),
        default=(backend == "home"),
    )

    return Config(
        backend=backend,
        host=host,
        port=port,
        base_url=base_url,
        data_dir=data_dir,
        site_dir=site_dir,
        owner_label=merged.get("SWIPE_OWNER_LABEL", "assistant").strip() or "assistant",
        mode=mode,
        webhook_url=merged.get("SWIPE_WEBHOOK_URL", "").strip(),
        webhook_secret=merged.get("SWIPE_WEBHOOK_SECRET", "").strip(),
        webhook_secret_file=secret_file,
        allow_private_webhook=allow_private_webhook,
        api_enabled=api_enabled,
        api_key_hash=merged.get("SWIPE_API_KEY_HASH", "").strip(),
        guest_host=merged.get("SWIPE_GUEST_HOST", "127.0.0.1").strip() or "127.0.0.1",
        guest_port=int(merged.get("SWIPE_GUEST_PORT", "8081")),
        guest_password_hash=merged.get("SWIPE_GUEST_PASSWORD_HASH", "").strip(),
        cookie_secret=merged.get("SWIPE_COOKIE_SECRET", "").strip(),
        guest_sms_number=merged.get("SWIPE_GUEST_SMS_NUMBER", "").strip(),
    )

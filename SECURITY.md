# Security Policy

## Default security posture

- **Loopback bind by default:** `SWIPE_HOST` defaults to `127.0.0.1`. Expose Swipe Slop over a private network overlay (Tailscale, WireGuard, ZeroTier, Cloudflare Tunnel + Access) or behind a TLS reverse proxy.
- **Strict static allow-list:** Only viewer assets, validated deck JSON files, and image files under `/swipe/decks/` or `/swipe/images/` are served. Backup files (`.bak`), `.env`, `.secret`, `.jsonl`, dotfiles, path traversal, and directory listings are rejected.
- **Privacy-safe logging:** Operational logs in `confirm.log` record timestamps, deck IDs, confirm IDs, pick counts, and webhook HTTP status codes. Free-text `other_text`, passwords, and secrets are never logged.
- **Signed webhooks:** Outgoing webhooks include an HMAC-SHA256 `X-Swipe-Signature` header with a Unix timestamp to prevent forgery and replay attacks.
- **SSRF guard:** In `server` and `api` backends, webhook URLs must use `https://` and cannot target loopback or private IP ranges unless `SWIPE_ALLOW_PRIVATE_WEBHOOK=1` is explicitly set.
- **API routes without a key:** When `SWIPE_API_KEY_HASH` is empty, the API routes accept only direct requests from this machine (loopback client, no forwarding header, loopback `Host`). Other requests get `401`. Set an API key for remote API access.
- **Share proxy password:** When `SWIPE_GUEST_PASSWORD_HASH` is empty, the share proxy has no password. In that case it starts only on a loopback address and refuses to start on any other address. Set a password before you expose the proxy with a tunnel or on a network address.
- **Share proxy:** The default `vote` mode forwards only `POST /api/confirm` (after the optional password gate) and blocks admin and picks API routes. The optional `view-only` preview mode blocks all `POST`/`DELETE` requests with `403` and hides Confirm controls in the UI.
- **Secret storage:** Keep `.env` and secret files outside `SWIPE_SITE_DIR` with `chmod 600`.

## Reporting a vulnerability

Please open a private security advisory on the repository host instead of filing a public issue.

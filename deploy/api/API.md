# API Mode (Advanced Backend)

Set `SWIPE_BACKEND=api` (or `SWIPE_API_ENABLED=1`) to let remote services, bots, and CI pipelines create decks and read picks over HTTP without shared filesystem access.

## Authentication

Generate an API key and store only its SHA-256 hex digest in `.env`:
```bash
KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
echo "Client key (keep secret): $KEY"
python3 -c "import hashlib, sys; print('SWIPE_API_KEY_HASH=' + hashlib.sha256(sys.argv[1].encode()).hexdigest())" "$KEY"
```

Send the key in the `Authorization: Bearer <KEY>` header.

When `SWIPE_API_KEY_HASH` is empty, the API routes accept only direct requests from this machine. The client address must be loopback, the request must have no forwarding header (for example `X-Forwarded-For`), and the `Host` header must be a loopback name. Any other request gets `401`. A reverse proxy or a tunnel on the same machine counts as not direct. Set an API key before you use the API from another machine, through a reverse proxy, or through a tunnel.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/api/v1/decks` | Create a deck from JSON; returns `deck_id` and `swipe_url` |
| `GET` | `/api/v1/decks` | List decks and status |
| `GET` | `/api/v1/decks/{id}` | Read a deck JSON |
| `GET` | `/api/v1/decks/{id}/picks` | Read latest structured picks (`yes`, `no`, `skip`, `other_text`) |
| `POST` | `/api/v1/decks/{id}/links` | Create an owner or guest review link with an expiry time |
| `DELETE` | `/api/v1/decks/{id}` | Delete a deck |
| `POST` | `/api/confirm` | Viewer confirm endpoint |

## Review links

A review link has the form `/swipe/?deck={id}&token={token}`. The link record stores `expires_at`.

The server checks the token when a request for the viewer page or the deck JSON has a `token` parameter. The viewer sends the token with its deck JSON request. The server returns `403` when the token is unknown, expired, or made for a different deck.

Limits:

- A deck link with no `token` parameter still opens the deck. The token does not replace the deck link. Anyone who knows the deck id can open `/swipe/?deck={id}`.
- The check does not apply to `POST /api/confirm`.
- The `role` value (`owner` or `guest`) is stored. It does not change access.

## Verifying signed webhooks

Every outgoing webhook includes `X-Swipe-Signature: t=<unix>,v1=<hex>`.
Verify it in Python using `swipedeck.core.store.verify_signature(raw_body, header, secret_bytes)` (checks constant-time HMAC-SHA256 and rejects timestamps older than 5 minutes).

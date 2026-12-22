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

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/api/v1/decks` | Create a deck from JSON; returns `deck_id` and `swipe_url` |
| `GET` | `/api/v1/decks` | List decks and status |
| `GET` | `/api/v1/decks/{id}` | Read a deck JSON |
| `GET` | `/api/v1/decks/{id}/picks` | Read latest structured picks (`yes`, `no`, `skip`, `other_text`) |
| `POST` | `/api/v1/decks/{id}/links` | Create an expiring owner or guest review link |
| `DELETE` | `/api/v1/decks/{id}` | Delete a deck |
| `POST` | `/api/confirm` | Viewer confirm endpoint |

## Verifying signed webhooks

Every outgoing webhook includes `X-Swipe-Signature: t=<unix>,v1=<hex>`.
Verify it in Python using `swipedeck.core.store.verify_signature(raw_body, header, secret_bytes)` (checks constant-time HMAC-SHA256 and rejects timestamps older than 5 minutes).

# <img src="docs/logo.svg" width="32" height="32" alt="Swipe Slop" align="absmiddle" /> Swipe Slop

**Swipe Yes or No to find the direction.**

**Instead of reprompting over and over or copying websites you kind of like, you start with designs or a design direction and get a swipe deck.**

> **Try the live demo in your browser:** [https://jorellano.github.io/swipedeck/](https://jorellano.github.io/swipedeck/) (static page, zero backend required). The source for the demo page is in [`docs/`](docs/) in this repo.

Swipe Slop is an open-source, skill-first mobile review tool for AI agents. Any agent can create a swipe deck of visual designs, layouts, or drafts, hand you one link, and read back your structured Yes / No / Skip / Other picks after you swipe on your phone and tap Confirm.

The command-line tool keeps its old name: the CLI command is still `swipe-deck`.

## Install the Agent Skill

To install the Swipe Slop CLI and server, clone the repo first:

```bash
git clone https://github.com/jorellano/swipedeck && cd swipedeck && pip install -e .
```

Optional: install the agent skill with the open Agent Skills CLI. `SKILL.md` is plain Markdown with zero bundled remote scripts.


```bash
npx skills add jorellano/swipedeck
```

### Copy-paste install by agent

<details>
<summary><strong>Claude Code</strong></summary>

```bash
npx skills add jorellano/swipedeck
# Or copy skills/swipe-deck/ into ~/.claude/skills/swipe-deck/
pip install -e .
```
</details>

<details>
<summary><strong>Cursor</strong></summary>

```bash
npx skills add jorellano/swipedeck
# Or copy skills/swipe-deck/ into .cursor/skills/swipe-deck/
# Add examples/agent-configs/cursor-mcp.json to .cursor/mcp.json
pip install -e .
```
</details>

<details>
<summary><strong>OpenClaw</strong></summary>

```bash
npx skills add jorellano/swipedeck
# Or copy skills/swipe-deck/ into your OpenClaw skills directory
pip install -e .
```
</details>

## Why I built this

> Honestly, I was too lazy to go home or get back to my computer. I could only code or see designs from my machine at home, so while I was out and about I couldn't work on designs for my projects. Instead of waiting all that time, I built phone-to-home-computer access so I could review and approve things from my phone — and accidentally created this swipe deck system.

## Why Swipe Slop?

| Capability | Swipe Slop | Typical chat / text review tools |
|---|---|---|
| **Runtime** | Zero-dependency Python 3.10+ (MIT, no Node 24 required) | Heavy Node/Docker stacks |
| **Built for** | Visual design direction & creative picking (9:16 mobile cards + zoom) | Text questions or dev QA checklists |
| **Client / teammate sharing** | Share proxy with an optional password and direct Confirm voting (`vote` mode, default); optional read-only `view-only` preview. A password is required when the proxy does not bind to loopback | Owner-only or full write access |
| **Agent callback** | One-tap Confirm with HMAC-SHA256 signed webhook + `resend` | Manual copy-paste or polling only |
| **Phone access from home** | First-class private network overlay guide (zero open public ports) | Public cloud hosting required |

## How it works (skill-first)

Swipe Slop has one lightweight Python core and three ways an AI agent talks to it:

1. **Agent skill (`skills/swipe-deck/SKILL.md`)** — Follows the open Agent Skills convention for Grok Bot, Claude Code, Cursor, OpenClaw, and local agents.
2. **CLI (`swipe-deck`)** — Pipe deck JSON in, get a swipe link back, and read structured picks as JSON or JSONL.
3. **MCP server (`swipe-deck-mcp`)** — Exposes `create_deck`, `get_picks`, `list_decks`, and `get_taste_profile` over stdio JSON-RPC 2.0 with zero external dependencies.

Under the hood, the backend (mobile viewer, HTTP server, confirm log, taste profile, signed webhook, optional share proxy) is one core controlled by `SWIPE_BACKEND` in `.env`:
- **Default main path (`SWIPE_BACKEND=home`):** Home machine + general private network overlay for phone access with no open public ports.
- **Advanced alternative (`SWIPE_BACKEND=server`):** Own server with Docker Compose and Caddy or Nginx.
- **Advanced alternative (`SWIPE_BACKEND=api`):** HTTP API mode with Bearer API keys and review links for remote agents and services.

## Quick start (5 minutes)

Requires **Python 3.10+** (pure Python standard library; zero required third-party packages).

```bash
# 1. Clone the repo and install the CLI and MCP server
git clone https://github.com/jorellano/swipedeck && cd swipedeck && pip install -e .

# 2. Initialize folders, .env with random secrets, and the 5-card neutral demo deck
swipe-deck init --dir ./my-swipedeck
cd ./my-swipedeck

# 3. Start the local server (binds to 127.0.0.1:8080 by default)
swipe-deck serve
```

Open `http://127.0.0.1:8080/swipe/?deck=demo-design-direction` to try the 5-card design-direction demo deck.

### CLI example for agents

```bash
cat deck.json | swipe-deck create
swipe-deck picks demo-design-direction --json
```

## Swipe from your phone in 30 seconds (no Tailscale required)

Pick whichever path fits right now:

1. **Desktop or laptop (`localhost`):** Run `swipe-deck serve` and open `http://127.0.0.1:8080/swipe/?deck=demo-design-direction` in your browser.
2. **Same home Wi-Fi:** Set `SWIPE_HOST=0.0.0.0` in `.env` (or pass `--host 0.0.0.0`), start `swipe-deck serve`, and open `http://<your-computer-lan-ip>:8080/swipe/?deck=demo-design-direction` on your phone.
3. **Away from home in one command (temporary HTTPS):** First set a password on the share proxy. Run `swipe-deck hash-password` and paste the output into `SWIPE_GUEST_PASSWORD_HASH` in `.env`. Then start the proxy with `swipe-deck proxy --mode vote` on port `8081`. The proxy binds to `127.0.0.1` by default. Without a password, it runs open, and it refuses to start on a non-loopback address. **Warning:** set the password before you expose the proxy with a tunnel or on another address. Then expose it with one command:
   ```bash
   cloudflared tunnel --url http://127.0.0.1:8081
   ```
   *(Do not point the tunnel directly at `http://127.0.0.1:8080`. The main server has no password, so anyone with the tunnel URL could open your decks and confirm picks. Stop the tunnel when done.)*
4. **Permanent private setup:** Use a private network overlay (**Tailscale**, **WireGuard**, or **ZeroTier**) or deploy on your own server with Docker + Caddy/Nginx (`deploy/docker/`).

## Default setup: home machine + phone access

The recommended way to use Swipe Slop is on a home computer (Mac, Linux PC, or small home server) paired with a **private network overlay** so your phone reaches `127.0.0.1:8080` over private HTTPS with **no open router ports**.

1. Keep `SWIPE_BACKEND=home` and `SWIPE_HOST=127.0.0.1`.
2. Connect your home machine and phone with a private overlay such as **Tailscale**, **WireGuard**, **ZeroTier**, or **Cloudflare Tunnel + Access**.
3. Set `SWIPE_BASE_URL` in `.env` to your private overlay HTTPS address.
4. Run `swipe-deck doctor` to verify your config.

See `deploy/home/PRIVATE-OVERLAY-GUIDE.md` for step-by-step instructions and `deploy/home/` for macOS `launchd` and Linux `systemd` service templates.

### Share links with direct Confirm

There is one Confirm flow. Whoever opens a deck link — you, or a client or teammate you share it with — swipes Yes / No / Skip / Other and taps **Confirm** directly. Every Confirm is saved to `confirms.jsonl`, updates the taste profile (`taste.json` and `TASTE.md`), and returns `target_progress`. No copy-paste step is needed.

To share a deck through a password-protected link, set a password and run the share proxy on a separate port:

```bash
swipe-deck hash-password
# Paste the output into SWIPE_GUEST_PASSWORD_HASH in .env
swipe-deck proxy            # same as: swipe-deck proxy --mode vote
```

- **`--mode vote` (default):** Reviewers tap Confirm directly. The proxy forwards `POST /api/confirm` to the Swipe Slop server. Admin and picks API routes stay blocked.
- **`--mode view-only` (optional read-only preview):** Confirm is removed from the page and `POST /api/confirm` returns `403`. Reviewers can swipe and use **Copy picks**. `--mode guest-view-only` is accepted as an alias.

## Automatic taste profile and target-count loop

Swipe Slop builds a taste profile for you automatically. After every Confirm, it updates two private files in `SWIPE_DATA_DIR` (outside `site/`, never served by the static allow-list):

- `taste.json` — structured tag weights, liked and rejected cards, recent Other notes, and session history.
- `TASTE.md` — a short Markdown summary that your AI agent reads before it generates the next round.

Each Yes adds `+1` to the tags of that card, each No adds `-1`, and skipped cards stay neutral. Other notes are kept as recent direction notes.

Read or reset the profile:

```bash
swipe-deck taste          # print TASTE.md
swipe-deck taste --json   # print taste.json
swipe-deck taste --reset  # clear the taste profile
```

MCP agents call `get_taste_profile`, which returns `taste_md` and the structured `taste` object.

### Iterative target-count loop

Set `target_approvals` on a deck (for example `10`) when you need a fixed number of approved picks. Every confirm response, webhook payload, and `get_picks` result includes `target_progress`:

```json
{"target_approvals": 10, "approved_count": 5, "remaining_slots": 5, "status": "needs_more"}
```

1. The agent reads the taste profile and creates round 1.
2. The reviewer swipes and taps Confirm on the deck link.
3. If `status` is `needs_more`, the agent keeps the approved picks, reads the updated `TASTE.md`, and creates the next round (`round`, `parent_deck_id`, and `locked_ids`) for the remaining slots.
4. The loop ends when `status` is `complete`.

Decks without `target_approvals` work as before and report `status: "complete"` after Confirm. The summary screen shows a quiet progress line only when a deck sets `target_approvals`.

### Loop-until-finished rule for agents

An agent that uses Swipe Slop keeps going until the review is finished:

- **0 selections:** If the human confirms a deck with no picks (all rejected or none picked), the agent does not stall or ask whether to try again. It reads the rejections in the updated `TASTE.md` and generates a fresh deck with contrasting new directions.
- **Fewer than N selections:** If the request needs N selections (for example `target_approvals: 5`) and the confirmed picks are fewer than N, the agent loops with fresh decks until it reaches N. Each new deck uses `TASTE.md` and carries `round`, `parent_deck_id`, and `locked_ids`.

## Configuration (`.env`)

Copy `.env.example` to `.env` or run `swipe-deck init`.

| Variable | Default | Purpose |
|---|---|---|
| `SWIPE_BACKEND` | `home` | Backend mode: `home` (default), `server`, or `api` |
| `SWIPE_HOST` | `127.0.0.1` | Bind address for the HTTP server |
| `SWIPE_PORT` | `8080` | Bind port for the HTTP server |
| `SWIPE_BASE_URL` | `http://127.0.0.1:8080` | Base URL used when printing swipe links |
| `SWIPE_DATA_DIR` | `./data` | Folder for `confirms.jsonl`, `confirm.log`, `taste.json`, and `TASTE.md` (kept outside `site/`) |
| `SWIPE_SITE_DIR` | `./site` | Folder containing `swipe/decks/` |
| `SWIPE_OWNER_LABEL` | `assistant` | Default neutral owner label in confirm payloads |
| `SWIPE_WEBHOOK_URL` | *(empty)* | Optional URL to receive signed confirm webhooks |
| `SWIPE_WEBHOOK_SECRET` | *(empty)* | HMAC-SHA256 signing secret (or use `SWIPE_WEBHOOK_SECRET_FILE`) |
| `SWIPE_API_ENABLED` | `0` (`1` in `api`) | Enable `POST /api/v1/decks` and review link routes |
| `SWIPE_API_KEY_HASH` | *(empty)* | SHA-256 hex digest of Bearer API key for API routes. When empty, API routes accept only direct requests from this machine (loopback) |
| `SWIPE_GUEST_PORT` | `8081` | Bind port for the optional share proxy |
| `SWIPE_GUEST_PASSWORD_HASH` | *(empty)* | `scrypt` password hash for the share proxy password gate. When empty, the proxy has no password and starts only on a loopback address |
| `SWIPE_COOKIE_SECRET` | *(random)* | Signing key for proxy session cookies |

## Advanced backends

- **Own server (Docker + Caddy / Nginx):** Set `SWIPE_BACKEND=server`. See `deploy/docker/` for `Dockerfile`, `docker-compose.yml`, `Caddyfile`, and `nginx.conf.example`.
- **API mode:** Set `SWIPE_BACKEND=api`. See `deploy/api/API.md` and `deploy/api/openapi.yaml`.

## Webhook signature verification

When `SWIPE_WEBHOOK_URL` is set, Swipe Slop signs every POST with:
```text
X-Swipe-Signature: t=<unix_timestamp>,v1=<hmac_sha256_hex>
```
The HMAC-SHA256 digest is computed over `"<unix_timestamp>." + raw_request_body`. Use `swipedeck.core.store.verify_signature()` on the receiver to verify the signature in constant time and reject replays older than 5 minutes. Failed deliveries stay marked `forwarded: false` in `confirms.jsonl` and can be retried with `swipe-deck resend`.

## Security notes

- Static file serving uses a strict **allow-list** (viewer files, valid deck JSON, and allowed image extensions only). Backup files, dotfiles, `.env`, `.jsonl`, and directory listings are blocked.
- Server logs record deck IDs, counts, and HTTP statuses only. Free-text `other_text` input and secrets are never written to `confirm.log`.
- See `SECURITY.md` for full details.

## Limitations & Security

- **Storage:** Swipe Slop stores decks and picks in JSONL files on one machine. It is not multi-tenant.
- **Taste scoring:** `TASTE.md` scoring uses deterministic tag weights. It does not use machine learning or embeddings.
- **No built-in auth on port 8080:** The main server on `:8080` has no built-in authentication. Bind it to `127.0.0.1` and reach it through Tailscale or another private overlay, or put it behind the share proxy with a password set. When no API key is set, the API read routes (`/api/v1/decks`, `/api/picks/...`) answer only direct requests from this machine. Never expose it on `0.0.0.0` on an untrusted network.

## v2 Roadmap

Planned after v1 stabilizes:
- **Live per-swipe re-ranking:** Re-rank the remaining cards while you swipe, using the taste profile.
- **Random wildcard button:** Jump to a random remaining card to explore fresh directions and avoid echo chambers.
- **Human-in-the-loop plugins:** Drop-in adapters for LangGraph, CrewAI, n8n, Slack, Discord, and Telegram (see `extras/README.md`).

## Contributing

Pull requests, bug fixes, and doc improvements are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md) for the fork/PR workflow, zero-dependency Python style rules, and how to run the test suite.

## License

MIT — see `LICENSE`.

---

Want a hosted version with instant phone links and no self-hosting? Leave a note in [GitHub Discussions](https://github.com/jorellano/swipedeck/discussions).

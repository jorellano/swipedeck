# Changelog

## 0.1.0 — Initial open-source release

- Skill-first v1 architecture: portable `SKILL.md`, `swipe-deck` CLI, and zero-dependency stdio MCP server (`create_deck`, `get_picks`, `list_decks`).
- Mobile-first 9:16 swipe viewer with Yes / No / Skip / Other, optional deck intro screen, Copy picks, and pinch/wheel zoom viewer.
- Strict allow-list static HTTP server, privacy-safe operational logging, and HMAC-SHA256 signed webhook delivery with retry and `resend`.
- Optional password-gated share proxy. Default `--mode vote` allows direct Confirm; optional `--mode view-only` (alias `guest-view-only`) is a read-only preview that blocks Confirm with `403`. One Confirm flow for everyone who opens a deck link.
- Default home-machine + private network overlay deployment guide and service templates, plus advanced Docker/Caddy and API mode configs.
- Neutral 4-card design-direction demo deck with generated SVG visuals.
- Automatic taste profile (`taste.json` and `TASTE.md` in the data folder) updated after every Confirm, `swipe-deck taste [--json|--reset]`, MCP `get_taste_profile`, and the iterative target-count loop (`target_approvals`, `round`, `parent_deck_id`, `locked_ids`, `target_progress`).

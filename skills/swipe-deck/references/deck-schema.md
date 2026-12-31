# Swipe Slop Data Schemas

## Deck JSON

Save as `<site_dir>/swipe/decks/<deck_id>.json` or pass directly to `swipe-deck create` / MCP `create_deck`.

```json
{
  "id": "demo-design-direction",
  "title": "Landing Page — Design Direction",
  "intro_title": "Pick a visual direction",
  "summary": "Swipe right for Yes, left for No, or down to Skip. Confirm at the end.",
  "owner": "assistant",
  "cards": [
    {
      "id": "card-1",
      "label": "Warm Editorial",
      "note": "Cream paper background, serif headlines, terracotta accent.",
      "image": "/swipe/decks/images/01-warm-editorial.svg",
      "tags": ["editorial", "warm", "serif"]
    },
    {
      "id": "other",
      "label": "Other direction",
      "note": "Swipe Yes to add your own note on the summary screen.",
      "other": true
    }
  ]
}
```

### Field rules
- `id`: lowercase letters, digits, and hyphens (`^[a-z0-9][a-z0-9-]{0,60}$`). Optional on create; slugified from `title` if omitted.
- `title`: required non-empty string.
- `cards`: required array (1 to 200 items). Each card requires unique `id` (`^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$`) and non-empty `label`.
- `image`: optional relative path under `/swipe/decks/...` or `/swipe/images/...`. Allowed extensions: `.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.svg`.
- `target_approvals`: optional positive integer. The number of approved picks the user wants across all rounds (for example `10`). Enables the target-count loop.
- `round`: optional positive integer. The round number. Default `1` when omitted.
- `parent_deck_id`: optional deck id (lowercase slug) of the previous round.
- `locked_ids`: optional list of card ids approved in earlier rounds. These count toward `approved_count`.
- Card `tags`: optional list of short direction tags. The taste profile learns from these tags.

Decks that omit these fields stay valid and behave as before.

### Example: follow-up round

```json
{
  "id": "weekly-posts-round-2",
  "title": "Weekly Posts — Round 2",
  "target_approvals": 10,
  "round": 2,
  "parent_deck_id": "weekly-posts-round-1",
  "locked_ids": ["post-1", "post-3", "post-4", "post-7", "post-9"],
  "cards": [
    {"id": "r2-1", "label": "Warm editorial quote card", "tags": ["editorial", "warm"]}
  ]
}
```

## Picks JSON (returned by `get_picks` and `swipe-deck picks`)

```json
{
  "deck_id": "demo-design-direction",
  "title": "Landing Page — Design Direction",
  "status": "confirmed",
  "confirm_id": "cfm_0123456789abcdef",
  "yes": ["card-1"],
  "no": ["card-2"],
  "skip": ["card-3"],
  "other_text": "Try combining card-1 typography with card-3 contrast.",
  "confirmed_at": "2026-12-18T09:15:00Z",
  "confirm_count": 1,
  "round": 1,
  "locked_ids": [],
  "target_progress": {
    "target_approvals": 10,
    "approved_count": 5,
    "remaining_slots": 5,
    "status": "needs_more"
  }
}
```

`target_progress.approved_count` is the number of unique ids in `locked_ids` plus `yes`. When `target_approvals` is not set, `target_progress` is `{"target_approvals": null, "approved_count": A, "remaining_slots": 0, "status": "complete"}`.

## Confirm response and webhook additions

A successful `POST /api/confirm` returns `target_progress` and `taste_updated`. The signed webhook payload also includes `target_progress` and `round`.

## Taste profile files (private, in `SWIPE_DATA_DIR`)

- `taste.json`: `tag_weights`, `liked`, `rejected`, `notes` (recent Other notes), and `sessions` (deck id, round, approved count).
- `TASTE.md`: Markdown summary with the sections Top Liked Directions/Tags, Avoid / Rejected Tags, Recent Direction Notes, and Session History.

Every Confirm updates these files, including Confirms sent through the share proxy in `vote` mode. The optional `view-only` preview mode blocks Confirm with `403` and never writes them.

## Webhook payload (`POST SWIPE_WEBHOOK_URL`)

Signed with header `X-Swipe-Signature: t=<unix_timestamp>,v1=<hmac_sha256_hex>` computed over `"<unix_timestamp>." + raw_json_body`.

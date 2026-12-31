---
name: swipe-deck
description: Create a mobile swipe review deck (Yes / No / Skip / Other) when a human needs to pick among visual designs, layouts, copy drafts, or candidate options from their phone or browser, then read back the structured picks.
---

# Swipe Slop Agent Skill

Use this skill whenever a human needs to review a batch of options (designs, screenshots, palettes, copy drafts, or ideas) and give fast Yes / No / Skip / Other picks from a phone or browser.

Instead of sending many separate chat messages or asking the user to reprompt over and over, create one swipe deck, return one link, and read the structured picks after they tap Confirm.

## When to use

- You have 2 or more design directions, visual mockups, layouts, or text options for the user to approve or reject.
- The user wants to review items on their phone without sitting at their computer.
- You want structured Yes / No / Skip / Other feedback you can act on programmatically.

## Workflow

1. **Build the deck JSON** following `references/deck-schema.md`.
   - Give every card a short `id`, a clear `label`, an optional `note`, and an optional `image` path under `/swipe/decks/images/...`.
   - Include an optional `"other": true` card (or let the user write a note on the summary screen) so they can always choose an alternative direction.
2. **Create the deck** using either the MCP tool or the CLI:
   - **MCP tool:** call `create_deck` with `title`, `cards`, and optional `summary`.
   - **CLI:** pipe JSON into `swipe-deck create`:
     ```bash
     cat deck.json | swipe-deck create
     ```
3. **Send the `swipe_url`** to the user in your chat.
   - On the default home-machine setup, `SWIPE_BASE_URL` points to the user's private network overlay address (Tailscale, WireGuard, ZeroTier, or Cloudflare Tunnel), so the user opens the link directly on their phone with no public ports exposed.
4. **Read the structured picks** after the user taps Confirm (or when your webhook notifies you):
   - **MCP tool:** call `get_picks` with `deck_id`.
   - **CLI:** run `swipe-deck picks <deck_id> --json` (or `--jsonl`).
5. **Continue the work** using `yes`, `no`, `skip`, and `other_text`.

## Iterative taste and target-count loop

Every Confirm updates the automatic taste profile (`taste.json` and `TASTE.md` in the data folder). Use it when the user wants a fixed number of approved picks, set by `target_approvals` on the deck.

1. **Read the taste profile** before you generate designs:
   - **MCP tool:** call `get_taste_profile`. It returns `taste_md` and the structured `taste` object.
   - **CLI:** run `swipe-deck taste` (or `swipe-deck taste --json`).
2. **Generate the deck** with `target_approvals` (for example `10`), `round: 1`, and card `tags` that describe each direction.
3. **Send the `swipe_url`** to the reviewer. Whoever opens the link swipes and taps Confirm directly. For a password-protected share link, run `swipe-deck proxy` (default `--mode vote`), which allows direct Confirm.
4. **Read the picks and `target_progress`** with `get_picks` or `swipe-deck picks <deck_id> --json` after the reviewer taps Confirm.
5. **If `target_progress.status` is `needs_more`:**
   - Keep the approved picks from this round.
   - Read the updated taste profile.
   - Generate the next round for the `remaining_slots`. Set `round` to the next number, set `parent_deck_id` to the previous deck id, and put all approved card ids so far in `locked_ids`. Use the liked tags and recent direction notes, and avoid the rejected tags.
   - Send the new link and repeat step 4.
6. **Stop when `target_progress.status` is `complete`.** The approved picks across all rounds are locked in.

Decks without `target_approvals` always report `status: "complete"` after Confirm.

## Loop-until-finished rule

Do not stop a review early, and do not ask the human whether to try again. Keep going until the review is finished.

1. **The human confirms a deck with 0 selections** (all cards rejected, or no card picked):
   - Do not stall. Do not ask "Do you want me to try again?".
   - Read the updated `TASTE.md`. The Confirm already recorded the rejections there.
   - Generate a fresh deck with new directions that contrast with the rejected ones. Avoid the rejected tags.
   - Send the new `swipe_url` and wait for the next Confirm.
2. **The request needs N selections** (for example `target_approvals: 5`) and the confirmed picks are fewer than N:
   - Keep the approved picks so far.
   - Read the updated `TASTE.md`.
   - Generate the next fresh deck for the remaining slots. Set `round` to the next number, set `parent_deck_id` to the previous deck id, and put all approved card ids so far in `locked_ids`.
   - Send the new link and repeat after the next Confirm.
   - Continue the loop until the approved picks reach N (`target_progress.status` is `complete`).

Note: decks without `target_approvals` report `status: "complete"` after Confirm. For these decks, treat 0 selections as "not finished" and apply rule 1.

## Available tools

### MCP tools
- `create_deck`: Create a deck and return `deck_id` and `swipe_url`.
- `get_picks`: Return `status` (`pending` or `confirmed`), `yes`, `no`, `skip`, `other_text`, and `target_progress`.
- `list_decks`: List existing decks and their review status.
- `get_taste_profile`: Return `taste_md` (the `TASTE.md` text) and the structured `taste` object.

### CLI commands
- `swipe-deck create [deck.json]`: Create a deck from a file or stdin.
- `swipe-deck link <deck_id>`: Print the swipe link.
- `swipe-deck picks <deck_id> [--json | --jsonl]`: Read structured picks.
- `swipe-deck list [--status pending|confirmed]`: List decks.
- `swipe-deck watch [--jsonl]`: Stream incoming confirms as JSONL.
- `swipe-deck doctor`: Verify backend, overlay URL, and webhook settings.
- `swipe-deck taste [--json | --reset]`: Read `TASTE.md`, print `taste.json`, or clear the taste profile.

## Safety rules

- Never put private customer data, credentials, or secrets inside a guest-shared deck.
- Keep deck links on the private overlay or behind a password gate when they should not be public.
- Use the share proxy (`swipe-deck proxy`, default `--mode vote`) when sharing a deck with someone outside your private network. Reviewers tap Confirm directly.
- Use `--mode view-only` only when you want a read-only preview with no Confirm.
- Every Confirm is saved to `confirms.jsonl` and updates the taste profile.

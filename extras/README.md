# Optional Extras (Phase 2+)

These modules are planned as optional add-ons that sit on top of the core Swipe Slop CLI, MCP server, or API backend without changing the minimal viewer or server.

## 1. Human-in-the-loop (HITL) plugins
Drop-in approval steps for agent frameworks and chat bots:
- **Workflow frameworks:** LangGraph, CrewAI, n8n
- **Chat bots:** Slack, Discord, Telegram

Pattern: batch a set of drafts (visual creatives, PR reviews, copy options) into one swipe link instead of spamming chat, pause until the signed webhook fires (or poll `get_picks`), and continue with the confirmed IDs.

## 2. Preference-learning log
Structured append-only log of Yes / No / Skip outcomes paired with card `tags` and timestamps, plus a summary exporter that generates a local taste profile your AI agent can read before proposing the next batch of designs.

# Home Machine Phone Access: Private Network Overlay Guide

The default Swipe Slop setup (`SWIPE_BACKEND=home`) runs on a Mac, Linux PC, or small home server and binds strictly to `127.0.0.1:8080`.

To open swipe links from your phone while you are away from home **without opening public router ports**, expose the local server over a **private network overlay**.

## Core principle

1. **Private deck link (one-tap Confirm):** Your overlay gives your home machine a private HTTPS address reachable only by your own devices. Set `SWIPE_BASE_URL` in `.env` to that address. When an agent creates a deck, it hands you a link you can open on your phone and tap Confirm with zero public exposure.
2. **Optional share link (direct Confirm):** If you want someone outside your private network to review a deck, run the separate share proxy (`swipe-deck proxy`, default `--mode vote`) on a different port with a password gate (`SWIPE_GUEST_PASSWORD_HASH`). Reviewers swipe and tap Confirm directly. Use `--mode view-only` if you want a read-only preview instead; then `POST /api/confirm` returns `403`.

## Supported overlay approaches

### 1. Tailscale (private HTTPS serve)
Install Tailscale on your home machine and your phone, then publish the local Swipe Slop port to your private tailnet only:
```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8080
```
Set `SWIPE_BASE_URL` in `.env` to the private HTTPS address Tailscale prints. Only devices signed into your tailnet can reach it.

*(Optional sharing: run `swipe-deck proxy --port 8081` with `SWIPE_GUEST_PASSWORD_HASH` set, and expose only port 8081 if you want password-gated sharing with direct Confirm.)*

### 2. WireGuard
Connect your phone and home machine to the same WireGuard subnet (for example, `10.8.0.2`). Place a local TLS reverse proxy (such as Caddy) on the WireGuard interface forwarding to `127.0.0.1:8080`, and set `SWIPE_BASE_URL` to that private HTTPS address.

### 3. ZeroTier
Join your phone and home machine to the same private ZeroTier network. Bind a local TLS proxy to the ZeroTier IP forwarding to `127.0.0.1:8080`, and set `SWIPE_BASE_URL` accordingly.

### 4. Cloudflare Tunnel + Access
Run `cloudflared` on your home machine pointing a hostname to `http://127.0.0.1:8080`, and attach a **Cloudflare Access** policy restricted to your own email/identity so only approved identities can reach the deck link.

## Verification

Run:
```bash
swipe-deck doctor
```
Open the printed `demo-design-direction` URL on your phone over cellular data (off Wi-Fi) to confirm your overlay works end to end.

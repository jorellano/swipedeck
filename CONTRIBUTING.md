# Contributing to Swipe Slop

Thanks for helping improve Swipe Slop. We welcome bug fixes, tests, documentation updates, and small focused features.

## Quick start

Requires **Python 3.10+** (standard library only, no third-party packages).

```bash
# 1. Fork the repository on GitHub, then clone your fork
git clone https://github.com/<your-username>/swipedeck.git
cd swipedeck

# 2. Install in editable mode
pip install -e .

# 3. Run the test suite
python3 -m unittest discover -s tests -v
```

## Pull request flow

1. **Create a branch** off `main` with a short, clear name (for example, `fix/viewer-zoom` or `docs/overlay-example`).
2. **Keep changes focused.** One bug fix or one feature per pull request makes review fast.
3. **Add or update tests** when you change code in `packages/`.
4. **Run the full test suite** before you open a pull request:
   ```bash
   python3 -m unittest discover -s tests -v
   ```
5. **Open a pull request** against `main`. State what changed, why it matters, and how you tested it. For UI changes in `packages/core/viewer/` or `docs/`, include a short screenshot or screen recording.

For larger features or architecture changes, open an issue or discussion first so we can agree on direction before you write code.

## Code style and design rules

- **Zero runtime dependencies:** Core packages (`packages/core`, `packages/server`, `packages/proxy`, `packages/cli`, `packages/mcp`) must stay pure Python 3.10+ standard library. Do not add third-party packages to `pyproject.toml`.
- **Static demo stays zero-backend:** Files in `docs/` must run as plain static HTML, CSS, JS, and SVG with no build step and no backend.
- **Python style:** Follow PEP 8, use type hints where helpful, and keep functions small and readable.
- **Security and privacy first:**
  - Preserve the strict static file allow-list in `packages/server`.
  - Never log secrets, tokens, or free-text `other_text` input.
  - Never commit `.env` files, API keys, credentials, or personal data.
- **Plain documentation:** Write docs in clear, simple English.

## Security issues

Do not open a public issue for a security vulnerability. See `SECURITY.md` for reporting steps.

## License

By contributing, you agree that your contributions will be licensed under the MIT License in `LICENSE`.

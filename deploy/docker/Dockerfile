FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY packages ./packages
COPY examples ./examples
COPY skills ./skills

RUN pip install --no-cache-dir --no-build-isolation . \
    && useradd -m -u 10001 swipedeck \
    && mkdir -p /data /site/swipe/decks \
    && chown -R swipedeck:swipedeck /data /site

USER swipedeck
ENV SWIPE_BACKEND=server \
    SWIPE_HOST=0.0.0.0 \
    SWIPE_PORT=8080 \
    SWIPE_DATA_DIR=/data \
    SWIPE_SITE_DIR=/site

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)"

CMD ["swipe-deck", "serve"]

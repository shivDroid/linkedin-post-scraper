"""
Enrich LinkedIn post JSON (produced by the browser extension) with full post
text + comments fetched from the public post pages.

Critically: we NEVER use the operator's IP or LinkedIn account. All traffic
goes through the IPRoyal residential proxy, and we run unauthenticated
(no cookies).

Usage:
    python3 enrich.py <input.json> [--out <enriched.json>] [--limit N] [--ip-check]

First run: use --ip-check to confirm we're exiting through the proxy,
not your real IP.
"""

import argparse
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


def _load_dotenv(path: Path = Path(__file__).with_name(".env")) -> None:
    """Minimal .env loader — no python-dotenv dependency."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def _build_proxy_pool():
    """
    Reads proxy config from env. Two supported shapes:

    1) PROXY_POOL = "user:pass@host:port,user:pass@host:port,..."
    2) PROXY_USER, PROXY_PASS, PROXY_HOSTS="host:port,host:port,..."

    LinkedIn blocks IPRoyal residential — use datacenter proxies.
    """
    pool_raw = os.environ.get("PROXY_POOL")
    if pool_raw:
        entries = [e.strip() for e in pool_raw.split(",") if e.strip()]
        out = []
        for e in entries:
            creds, _, host = e.partition("@")
            user, _, pw = creds.partition(":")
            out.append({"server": f"http://{host}", "username": user, "password": pw})
        return out

    user = os.environ.get("PROXY_USER")
    pw = os.environ.get("PROXY_PASS")
    hosts = os.environ.get("PROXY_HOSTS", "")
    if user and pw and hosts:
        return [
            {"server": f"http://{h.strip()}", "username": user, "password": pw}
            for h in hosts.split(",")
            if h.strip()
        ]

    sys.exit(
        "No proxy configured. Set PROXY_POOL or (PROXY_USER + PROXY_PASS + PROXY_HOSTS) "
        "in a .env file. See .env.example."
    )


# Lazy: only resolved when main() runs, so --help works without a .env.
PROXY_POOL = None

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
]


def ip_check(context):
    page = context.new_page()
    try:
        page.goto("https://api.ipify.org?format=json", timeout=30_000)
        body = page.evaluate("() => document.body.innerText")
        print(f"[ip-check] exit IP: {body.strip()}")
    finally:
        page.close()


def fetch_post(context, url: str) -> dict:
    page = context.new_page()
    result = {"url": url, "text": None, "comments": [], "error": None}
    try:
        page.goto(url, timeout=45_000, wait_until="domcontentloaded")
        # If LinkedIn bounces us to an auth wall, the URL will redirect to
        # /checkpoint/ or /login. Detect that and bail.
        final = page.url
        if "/checkpoint/" in final or "/login" in final or "/authwall" in final:
            result["error"] = f"auth wall (redirected to {urlparse(final).path})"
            return result

        # Give JS a moment to hydrate.
        page.wait_for_timeout(2500)

        # Extract main post text. Public post pages expose a
        # .feed-shared-update-v2 or attributed-text-segment container.
        text = page.evaluate(
            """() => {
              const sels = [
                '.feed-shared-update-v2__description .update-components-text',
                '.feed-shared-update-v2__description',
                'div[data-test-id="main-feed-activity-card"] .attributed-text-segment-list__content',
                '.attributed-text-segment-list__content',
              ];
              for (const s of sels) {
                const el = document.querySelector(s);
                if (el && el.innerText.trim()) return el.innerText.trim();
              }
              return null;
            }"""
        )
        result["text"] = text

        # Comments: lazy-loaded, so scroll the comments list into view and
        # extract top-level entries. This is best-effort.
        comments = page.evaluate(
            """() => {
              const nodes = document.querySelectorAll('.comments-comment-item .comments-comment-item__main-content, .comments-comment-entity');
              return [...nodes].map(n => n.innerText.trim()).filter(Boolean);
            }"""
        )
        result["comments"] = comments
    except Exception as e:
        result["error"] = str(e)[:200]
    finally:
        page.close()
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", type=Path, help="JSON produced by the extension")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--limit", type=int, default=None, help="process only first N posts")
    ap.add_argument("--ip-check", action="store_true", help="verify proxy IP and exit")
    args = ap.parse_args()

    global PROXY_POOL
    PROXY_POOL = _build_proxy_pool()

    if not args.input.exists() and not args.ip_check:
        sys.exit(f"input not found: {args.input}")

    out_path = args.out or args.input.with_suffix(".enriched.json")

    with sync_playwright() as p:
        if args.ip_check:
            browser = p.chromium.launch(headless=True, proxy=random.choice(PROXY_POOL))
            context = browser.new_context(user_agent=random.choice(USER_AGENTS))
            ip_check(context)
            browser.close()
            return

        data = json.loads(args.input.read_text())
        posts = data["posts"][: args.limit] if args.limit else data["posts"]
        print(f"enriching {len(posts)} posts from {args.input.name}")

        results = []
        for i, post in enumerate(posts):
            url = post.get("url")
            if not url:
                continue
            proxy = PROXY_POOL[i % len(PROXY_POOL)]
            browser = p.chromium.launch(headless=True, proxy=proxy)
            context = browser.new_context(
                user_agent=random.choice(USER_AGENTS),
                viewport={"width": 1280, "height": 900},
                locale="en-US",
            )
            t0 = time.time()
            info = fetch_post(context, url)
            dt = time.time() - t0
            browser.close()

            merged = {**post, "enriched": info}
            results.append(merged)
            status = "ok" if not info["error"] else f"ERR ({info['error']})"
            preview = (info["text"] or "")[:80].replace("\n", " ")
            print(f"[{i+1}/{len(posts)}] {dt:.1f}s {status} | {preview}")
            time.sleep(2.5 + random.random() * 2.0)

        out = {**data, "posts": results, "enriched_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False))
        print(f"\nwrote {out_path} ({len(results)} posts)")


if __name__ == "__main__":
    main()

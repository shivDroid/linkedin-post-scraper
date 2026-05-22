# LinkedIn Post Scraper

Scrapes all posts from a LinkedIn profile's activity page into a clean text
file you can hand to an LLM as training data for writing in that person's voice.

## Why an extension (and not Playwright on your machine)?

LinkedIn requires login to view profiles, aggressively detects automation,
and bans accounts that get caught scraping. A browser extension piggybacks
on your already-authenticated session in your real Chrome — no Playwright
on a profile page, no proxy juggling, no risk to your account beyond
normal browsing.

A separate `enrich.py` (Playwright + datacenter proxy, no cookies, never your
IP) is included only for fetching public post pages — useful if you want
comments. It is **not needed for post text**; the extension captures the
full text already.

## Repo layout

```
linkedin-scraper/
├── extension/        # Chrome MV3 extension — scrapes the activity page
│   ├── manifest.json
│   ├── content.js    # auto-scroll + DOM extraction
│   ├── popup.html
│   └── popup.js
├── clean.py          # JSON → readable .txt (or JSONL for training)
├── enrich.py         # OPTIONAL: hit public post URLs via proxy for comments
└── README.md
```

## End-to-end workflow

### 1. Install the extension (unpacked)

1. Open `chrome://extensions`
2. Toggle **Developer mode** (top-right)
3. **Load unpacked** → pick the `extension/` directory
4. Pin the extension for easy access

### 2. Scrape a profile

1. Navigate to a profile's activity page, e.g.
   `https://www.linkedin.com/in/<slug>/recent-activity/all/`
2. Click the extension icon → **Start**
3. Leave the tab foregrounded; it auto-scrolls and harvests posts.
   - Click any `…more` buttons as it goes, so full text is captured
   - Stops automatically when no new posts load for 8 consecutive scrolls
4. Status shows `stopped — N posts collected` → click **Download JSON**

Output lands in your Downloads folder as
`linkedin-<profile>-<timestamp>.json`.

### 3. Clean into readable text

```bash
python3 clean.py ~/Downloads/linkedin-<profile>-<timestamp>.json
```

Writes a `.txt` file next to the input, formatted like:

```
# LinkedIn posts — rourke-sefton-minns-85684424b
# 226 posts

---
[1w] 51 reactions · 7 comments · 1 reposts
https://www.linkedin.com/feed/update/urn:li:activity:7448741292802539520

I tell people inside GenHQ all the time - "Don't try to get famous, try to get found."
...
```

Paste this into Claude / ChatGPT as context, or fine-tune on it.

For structured training data instead:

```bash
python3 clean.py <input.json> --format jsonl
```

One post per line: `{author, url, text, reactions, comments, reposts, has_media}`.

### 4. (Optional) Enrich with comments via proxy

Skip unless you specifically want comments as engagement signal.

**Setup**:

```bash
pip3 install playwright
playwright install chromium

# Configure proxy creds — never use your own IP for LinkedIn scraping.
cp .env.example .env
# edit .env and fill in PROXY_USER / PROXY_PASS / PROXY_HOSTS
```

`.env` contents (template in `.env.example`):

```
PROXY_USER=your_proxy_user
PROXY_PASS=your_proxy_password
PROXY_HOSTS=ip1.example.com:6754,ip2.example.com:6540,ip3.example.com:6837
```

⚠️ **IPRoyal residential blocks LinkedIn.** Use datacenter proxies
(sslprivateproxy / proxy-cheap / smartproxy datacenter pools work).

**Run**:

```bash
# Verify proxy is live & masks your IP before hitting LinkedIn
python3 enrich.py /dev/null --ip-check

# Enrich (no cookies, never your IP)
python3 enrich.py <input.json> --limit 10 --out enriched.json
```

## Known limitations

- **LinkedIn caps activity history** — `/recent-activity/all/` typically only
  surfaces ~6-12 months of posts even for prolific profiles. There is no
  known way to page further back via the UI.
- **DOM selectors drift** — LinkedIn obfuscates class names and rotates them
  occasionally. The current code matches `…more` and "see more" by visible
  text rather than class, which is more resilient but not bulletproof.
- **Videos**: only URLs captured (often blob URLs that aren't directly
  downloadable). Images: direct URLs, downloadable.
- **IPRoyal residential proxy blocks LinkedIn.** Configure datacenter proxies
  in `.env` for `enrich.py`. See `.env.example`.

## Data schema (extension output)

```jsonc
{
  "profile": "<url-slug>",
  "count": 226,
  "posts": [
    {
      "urn": "urn:li:activity:7448741292802539520",
      "url": "https://www.linkedin.com/feed/update/urn:li:activity:...",
      "author": {
        "name": "Rourke Sefton-Minns",
        "headline": "Founder @ GenHQ ...",
        "postedRelative": "1w"
      },
      "text": "I tell people inside GenHQ ...",
      "media": {
        "images": ["https://media.licdn.com/..."],
        "videos": [],
        "article": null
      },
      "social": { "reactions": 51, "comments": 7, "reposts": 1 },
      "scrapedAt": "2026-04-22T..."
    }
  ]
}
```

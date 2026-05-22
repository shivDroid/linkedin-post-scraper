// Content script: runs on LinkedIn recent-activity pages.
// Listens for messages from the popup to start/stop scraping,
// auto-scrolls to load posts, and extracts post data from the DOM.

const STATE = {
  running: false,
  posts: new Map(), // key: urn, value: post object
  stuckScrolls: 0,
};

function log(...args) {
  console.log("[LI-Scraper]", ...args);
}

function getPostUrn(card) {
  return (
    card.getAttribute("data-urn") ||
    card.getAttribute("data-id") ||
    card.querySelector("[data-urn]")?.getAttribute("data-urn") ||
    null
  );
}

function expandSeeMore(root) {
  // LinkedIn keeps renaming the see-more button class. Match by visible text
  // instead: the button reads "…more", "...more", or "see more".
  const buttons = root.querySelectorAll("button");
  let clicked = 0;
  buttons.forEach((b) => {
    if (b.dataset.liExpanded) return;
    if (b.offsetParent === null) return; // not visible
    const label = (b.getAttribute("aria-label") || b.innerText || "").trim().toLowerCase();
    if (/(^|\s)(…\s*more|\.{3}\s*more|see more)\s*$/.test(label)) {
      b.dataset.liExpanded = "1";
      b.click();
      clicked++;
    }
  });
  return clicked;
}

function isTruncated(text) {
  return /(…|\.{3})\s*more\s*$/i.test(text);
}

function extractText(card) {
  const textEl = card.querySelector(
    ".feed-shared-update-v2__description, .update-components-text, .feed-shared-text"
  );
  if (!textEl) return "";
  // Prefer innerText (respects <br>) over textContent.
  return textEl.innerText.trim();
}

function extractAuthor(card) {
  const nameEl = card.querySelector(
    ".update-components-actor__title span[aria-hidden='true'], .feed-shared-actor__name span[aria-hidden='true']"
  );
  const subEl = card.querySelector(
    ".update-components-actor__description, .feed-shared-actor__description"
  );
  const timeEl = card.querySelector(
    ".update-components-actor__sub-description span[aria-hidden='true'], .feed-shared-actor__sub-description span[aria-hidden='true']"
  );
  return {
    name: nameEl?.innerText.trim() || "",
    headline: subEl?.innerText.trim() || "",
    postedRelative: (timeEl?.innerText.trim() || "").replace(/\s*[•·]\s*$/, "").trim(),
  };
}

function extractMedia(card) {
  const images = [...card.querySelectorAll(".update-components-image img, .feed-shared-image img")]
    .map((i) => i.src)
    .filter(Boolean);
  const videos = [...card.querySelectorAll("video")]
    .map((v) => v.src || v.querySelector("source")?.src)
    .filter(Boolean);
  const articleEl = card.querySelector(".update-components-article, .feed-shared-article");
  const article = articleEl
    ? {
        title: articleEl.querySelector("a span[dir='ltr']")?.innerText?.trim() || "",
        url: articleEl.querySelector("a")?.href || "",
      }
    : null;
  return { images, videos, article };
}

function extractSocial(card) {
  const parseNum = (s) => {
    if (!s) return null;
    const m = s.replace(/,/g, "").match(/([\d.]+)\s*([KMB])?/i);
    if (!m) return null;
    let n = parseFloat(m[1]);
    const suffix = (m[2] || "").toUpperCase();
    if (suffix === "K") n *= 1e3;
    else if (suffix === "M") n *= 1e6;
    else if (suffix === "B") n *= 1e9;
    return Math.round(n);
  };
  const reactionsEl = card.querySelector(
    ".social-details-social-counts__reactions-count, .social-details-social-counts__social-proof-fallback-number"
  );
  // Comments + reposts: match the action buttons' aria-label, which reliably
  // reads like "19 comments" / "2 reposts". Falling back to text scraping on
  // <li> elements double-counted because a single <li> contains both words.
  const findByAria = (re) => {
    const el = [...card.querySelectorAll("[aria-label], button")].find((e) => {
      const label = e.getAttribute("aria-label") || e.textContent;
      return label && re.test(label);
    });
    if (!el) return null;
    const label = el.getAttribute("aria-label") || el.textContent;
    return parseNum(label);
  };
  return {
    reactions: parseNum(reactionsEl?.innerText),
    comments: findByAria(/^\s*\d[\d,.KMB]*\s+comments?\b/i),
    reposts: findByAria(/^\s*\d[\d,.KMB]*\s+reposts?\b/i),
  };
}

function extractPostUrl(card) {
  // The "more options" menu usually has a copy-link action, but the URN is
  // enough to reconstruct: https://www.linkedin.com/feed/update/{urn}
  const urn = getPostUrn(card);
  if (urn && urn.startsWith("urn:li:activity:")) {
    return `https://www.linkedin.com/feed/update/${urn}`;
  }
  const anchor = card.querySelector("a.update-components-actor__sub-description-link, a[href*='/posts/']");
  return anchor?.href || null;
}

function extractPost(card) {
  const urn = getPostUrn(card);
  if (!urn) return null;
  return {
    urn,
    url: extractPostUrl(card),
    author: extractAuthor(card),
    text: extractText(card),
    media: extractMedia(card),
    social: extractSocial(card),
    scrapedAt: new Date().toISOString(),
  };
}

function harvest() {
  const cards = document.querySelectorAll(
    "div.feed-shared-update-v2, div.occludable-update, li.profile-creator-shared-feed-update__container"
  );
  let added = 0;
  let updated = 0;
  cards.forEach((card) => {
    const urn = getPostUrn(card);
    if (!urn) return;
    const existing = STATE.posts.get(urn);
    // Skip if we already have a non-truncated version captured.
    if (existing && !isTruncated(existing.text)) return;
    const post = extractPost(card);
    if (!post || !post.text) return;
    if (!existing) {
      STATE.posts.set(urn, post);
      added++;
    } else if (post.text.length > existing.text.length) {
      STATE.posts.set(urn, post);
      updated++;
    }
  });
  if (added || updated) log(`+${added} new, ${updated} expanded (total ${STATE.posts.size})`);
  return added + updated;
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function scrollLoop() {
  let lastHeight = 0;
  while (STATE.running) {
    const clicked = expandSeeMore(document);
    if (clicked) await sleep(500);
    harvest();
    const prevCount = STATE.posts.size;
    window.scrollTo(0, document.body.scrollHeight);
    await sleep(2500 + Math.random() * 1000);
    const clicked2 = expandSeeMore(document);
    if (clicked2) await sleep(500);
    harvest();
    const newHeight = document.body.scrollHeight;
    if (newHeight === lastHeight && STATE.posts.size === prevCount) {
      STATE.stuckScrolls++;
      log(`no new content (stuck ${STATE.stuckScrolls}/8)`);
      if (STATE.stuckScrolls >= 8) {
        log("finished — no more posts loading");
        STATE.running = false;
        break;
      }
    } else {
      STATE.stuckScrolls = 0;
      lastHeight = newHeight;
    }
  }
}

function download() {
  const posts = [...STATE.posts.values()];
  const profile = location.pathname.split("/in/")[1]?.split("/")[0] || "profile";
  const blob = new Blob([JSON.stringify({ profile, count: posts.length, posts }, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `linkedin-${profile}-${Date.now()}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.cmd === "start") {
    if (!STATE.running) {
      STATE.running = true;
      STATE.stuckScrolls = 0;
      scrollLoop();
    }
    sendResponse({ ok: true, count: STATE.posts.size });
  } else if (msg.cmd === "stop") {
    STATE.running = false;
    sendResponse({ ok: true, count: STATE.posts.size });
  } else if (msg.cmd === "status") {
    sendResponse({ running: STATE.running, count: STATE.posts.size });
  } else if (msg.cmd === "download") {
    download();
    sendResponse({ ok: true, count: STATE.posts.size });
  } else if (msg.cmd === "reset") {
    STATE.posts.clear();
    STATE.running = false;
    STATE.stuckScrolls = 0;
    sendResponse({ ok: true });
  }
  return true;
});

log("content script loaded");

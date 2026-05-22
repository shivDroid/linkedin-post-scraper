"""
Clean LinkedIn post text captured by the extension into training-ready form.

The extension's innerText capture includes two artifacts from LinkedIn's
a11y markup:
  - each hashtag is prefixed with a "hashtag\n" line (for screen readers)
  - the see-more button's label "…more" sometimes lands at the tail

Default output: human-readable .txt with posts separated by "---".
Use --format jsonl for structured training data.

Usage:
    python3 clean.py <input.json>                   # writes <input>.txt
    python3 clean.py <input.json> --format jsonl    # writes <input>.jsonl
    python3 clean.py <input.json> --out foo.txt
"""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote


def clean_text(text: str) -> str:
    if not text:
        return ""
    # "hashtag\n#Foo" -> "#Foo"
    text = re.sub(r"\bhashtag\n(#\S+)", r"\1", text)
    # drop trailing see-more button label
    text = re.sub(r"\s*(…|\.{3})\s*more\s*$", "", text)
    # collapse multi-space
    text = re.sub(r"[ \t]+", " ", text)
    # collapse 3+ blank lines to 2
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def write_txt(path: Path, data: dict) -> int:
    author = unquote(data.get("profile", "unknown"))
    posts = data["posts"]
    lines = [f"# LinkedIn posts — {author}", f"# {len(posts)} posts", ""]
    kept = 0
    for post in posts:
        text = clean_text(post.get("text", ""))
        if not text:
            continue
        s = post.get("social", {}) or {}
        meta = f"{s.get('reactions') or 0} reactions · {s.get('comments') or 0} comments · {s.get('reposts') or 0} reposts"
        when = (post.get("author") or {}).get("postedRelative", "")
        lines.append("---")
        lines.append(f"[{when}] {meta}")
        url = post.get("url")
        if url:
            lines.append(url)
        lines.append("")
        lines.append(text)
        lines.append("")
        kept += 1
    path.write_text("\n".join(lines), encoding="utf-8")
    return kept


def write_jsonl(path: Path, data: dict) -> int:
    author = unquote(data.get("profile", "unknown"))
    kept = 0
    with path.open("w") as f:
        for post in data["posts"]:
            text = clean_text(post.get("text", ""))
            if not text:
                continue
            row = {
                "author": author,
                "url": post.get("url"),
                "text": text,
                "reactions": post.get("social", {}).get("reactions"),
                "comments": post.get("social", {}).get("comments"),
                "reposts": post.get("social", {}).get("reposts"),
                "has_media": bool(
                    post.get("media", {}).get("images") or post.get("media", {}).get("videos")
                ),
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            kept += 1
    return kept


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--format", choices=["txt", "jsonl"], default="txt")
    args = ap.parse_args()

    if not args.input.exists():
        sys.exit(f"input not found: {args.input}")

    data = json.loads(args.input.read_text())
    # Use a decoded slug for the default filename so weird URL-encoded profile
    # names don't bleed into the output filename.
    safe_slug = re.sub(r"[^\w.-]+", "-", unquote(data.get("profile", "profile"))).strip("-")
    default_suffix = f".{args.format}"
    out = args.out or args.input.with_name(f"linkedin-{safe_slug}{default_suffix}")

    if args.format == "txt":
        kept = write_txt(out, data)
    else:
        kept = write_jsonl(out, data)

    print(f"wrote {out} ({kept} posts)")


if __name__ == "__main__":
    main()

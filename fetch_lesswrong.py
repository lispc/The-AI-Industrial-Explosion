#!/usr/bin/env python3
"""Fetch LessWrong posts and extract article HTML from embedded JSON."""
import json
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

URLS = [
    "https://www.lesswrong.com/posts/rpqGWRoRWvqJ4Hqgn/ai-industrial-takeoff-part-1-maximum-growth-rates-with",
    "https://www.lesswrong.com/posts/HHrwDFhwZFmACeBRS/the-ai-industrial-explosion-part-2-transition-dynamics",
    "https://www.lesswrong.com/posts/drvdPzHysdiDEpoQE/the-ai-industrial-explosion-part-3-going-faster",
    "https://www.lesswrong.com/posts/6fgfn72zoRDomgvrT/the-ai-industrial-explosion-part-4-cheap-power",
    "https://www.lesswrong.com/posts/o7tPavFtSzPa6Hy8P/the-ai-industrial-explosion-part-5-given-agi-automating",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}

OUT_DIR = Path("articles")
OUT_DIR.mkdir(exist_ok=True)


def decode_json_string(s: str) -> str:
    """Parse a JSON string literal (with surrounding quotes) and return the decoded text."""
    return json.loads(s)


def extract_html_from_page(text: str) -> str:
    # The post body lives in a JSON object field named "html".
    # JSON strings may contain escaped quotes (\"), so we locate each "html": and
    # let the json parser read the string literal starting at the opening quote.
    candidates = []
    search_start = 0
    while True:
        idx = text.find('"html":"', search_start)
        if idx == -1:
            break
        # Move idx to the opening quote of the string value.
        idx += len('"html":')
        try:
            decoded, consumed = json.JSONDecoder().raw_decode(text, idx)
        except json.JSONDecodeError:
            search_start = idx + 1
            continue
        if isinstance(decoded, str) and (decoded.startswith("<p>") or decoded.startswith("<div") or "<h" in decoded):
            candidates.append(decoded)
        search_start = idx + consumed

    if not candidates:
        raise ValueError("No html candidates found")

    # The article body is the largest / richest candidate (not a comment preview).
    def score(c):
        return c.count("<p>") + c.count("<h") + c.count("<li>") + c.count("<table")
    best = max(candidates, key=score)
    return best


def html_to_text(html_body: str) -> str:
    soup = BeautifulSoup(html_body, "html.parser")
    # Convert tables to readable text
    for table in soup.find_all("table"):
        rows = []
        for tr in table.find_all("tr"):
            cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
            rows.append(" | ".join(cells))
        table.replace_with(BeautifulSoup("\n".join(rows), "html.parser"))
    # Get text with reasonable spacing
    text = soup.get_text("\n", strip=True)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n\n".join(lines)


def main():
    for i, url in enumerate(URLS, 1):
        slug = url.rsplit("/", 1)[1]
        print(f"Fetching Part {i}: {slug} ...", file=sys.stderr)
        resp = requests.get(url, headers=HEADERS, timeout=60)
        resp.raise_for_status()
        text = resp.text
        print(f"  page size: {len(text)} chars", file=sys.stderr)
        html_body = extract_html_from_page(text)
        print(f"  extracted html: {len(html_body)} chars", file=sys.stderr)
        plain = html_to_text(html_body)
        out_path = OUT_DIR / f"part{i}_{slug}.txt"
        out_path.write_text(plain, encoding="utf-8")
        print(f"  saved: {out_path} ({len(plain)} chars)", file=sys.stderr)


if __name__ == "__main__":
    main()

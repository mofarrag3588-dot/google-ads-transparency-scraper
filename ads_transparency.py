#!/usr/bin/env python3
"""Pull ads from the public Google Ads Transparency Center. Standard library only.

Examples:
    python3 ads_transparency.py --domain stripe.com --limit 50 --out stripe.csv
    python3 ads_transparency.py --advertiser "HubSpot" --limit 20
    python3 ads_transparency.py --advertiser-id AR16951989901585285121 --limit 10

The Transparency Center is a public Google product. This script reads its public
JSON backend (SearchService/SearchSuggestions and SearchService/SearchCreatives).
It is not affiliated with, endorsed by, or supported by Google.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html import unescape
from typing import Any, Iterable

RPC = "https://adstransparency.google.com/anji/_/rpc/SearchService/"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
FORMATS = {1: "text", 2: "image", 3: "video"}
IMG_RE = re.compile(r"""<img\b[^>]*?\ssrc\s*=\s*(["'])(.*?)\1""", re.I | re.S)
ADVERTISER_ID_RE = re.compile(r"^AR\d{8,}$")
DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*\.[a-z]{2,}$", re.I)
PAGE_SIZE = 40
FIELDS = [
    "query", "query_type", "advertiser_id", "advertiser_name", "matched_domain",
    "creative_id", "ad_format", "first_shown_at", "last_shown_at", "days_active",
    "preview_url", "preview_type", "transparency_url", "scraped_at",
]


def post(method: str, payload: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
    body = urllib.parse.urlencode({"f.req": json.dumps(payload)}).encode()
    request = urllib.request.Request(
        RPC + method + "?authuser=",
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": UA,
            "Accept": "*/*",
            "Origin": "https://adstransparency.google.com",
            "Referer": "https://adstransparency.google.com/",
        },
    )
    backoff = (3, 8, 20)
    for attempt in range(len(backoff) + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503) and attempt < len(backoff):
                print(f"  HTTP {exc.code} from Google, retrying in {backoff[attempt]}s", file=sys.stderr)
                time.sleep(backoff[attempt])
                continue
            raise
    return {}


def timestamp(box: Any) -> str | None:
    if isinstance(box, dict) and isinstance(box.get("1"), (str, int)):
        try:
            return datetime.fromtimestamp(int(box["1"]), timezone.utc).isoformat(timespec="seconds")
        except (ValueError, OSError, OverflowError):
            return None
    return None


def preview(box: Any) -> tuple[str | None, str | None]:
    if not isinstance(box, dict):
        return None, None
    image_box = box.get("3")
    html = image_box.get("2") if isinstance(image_box, dict) else None
    if isinstance(html, str):
        match = IMG_RE.search(html)
        if match:
            return unescape(match.group(2)), "image"
    script_box = box.get("1")
    url = script_box.get("4") if isinstance(script_box, dict) else None
    if isinstance(url, str) and url.strip():
        return url.strip(), "dynamic"
    return None, None


def suggestions(name: str, limit: int = 3) -> list[dict[str, Any]]:
    data = post("SearchSuggestions", {"1": name, "2": max(1, min(limit, 20))})
    out = []
    for entry in data.get("1", []) or []:
        inner = entry.get("1") if isinstance(entry, dict) else None
        if isinstance(inner, dict) and isinstance(inner.get("2"), str):
            out.append({"id": inner["2"], "name": inner.get("1"), "country": inner.get("3")})
    return out


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def rank_matches(query: str, matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    wanted = norm(query)
    if not wanted:
        return matches

    def score(match: dict[str, Any]) -> float:
        name = norm(str(match.get("name") or ""))
        if not name:
            return 0.0
        if name == wanted:
            return 3.0
        if name.startswith(wanted + " "):
            return 2.5
        if f" {wanted} " in f" {name} ":
            return 2.0
        return 1.0 if wanted in name else 0.0

    keep = [m for m in matches if score(m) >= 1.0]
    return sorted(keep or matches[:1], key=lambda m: -score(m))


def creatives(target: dict[str, Any], limit: int) -> Iterable[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    cursors: set[str] = set()
    cursor = None
    count = 0
    while count < limit:
        payload: dict[str, Any] = {"2": min(PAGE_SIZE, limit - count), "3": target, "7": {"1": 1, "2": 0}}
        if cursor:
            payload["4"] = cursor
        data = post("SearchCreatives", payload)
        page = data.get("1") or []
        if not page:
            return
        for item in page:
            if not isinstance(item, dict):
                continue
            key = (str(item.get("1")), str(item.get("2")))
            if not all(key) or key in seen:
                continue
            seen.add(key)
            count += 1
            yield item
            if count >= limit:
                return
        next_cursor = data.get("2")
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor in cursors:
            return
        cursors.add(next_cursor)
        cursor = next_cursor


def row(item: dict[str, Any], query: str, query_type: str, scraped_at: str) -> dict[str, Any]:
    advertiser_id = str(item.get("1"))
    creative_id = str(item.get("2"))
    first_shown = timestamp(item.get("6"))
    last_shown = timestamp(item.get("7"))
    days = item.get("13") if isinstance(item.get("13"), int) else None
    if days is None and first_shown and last_shown:
        days = max(1, (datetime.fromisoformat(last_shown) - datetime.fromisoformat(first_shown)).days)
    preview_url, preview_type = preview(item.get("3"))
    return {
        "query": query,
        "query_type": query_type,
        "advertiser_id": advertiser_id,
        "advertiser_name": item.get("12"),
        "matched_domain": item.get("14"),
        "creative_id": creative_id,
        "ad_format": FORMATS.get(item.get("4"), "unknown"),
        "first_shown_at": first_shown,
        "last_shown_at": last_shown,
        "days_active": days,
        "preview_url": preview_url,
        "preview_type": preview_type,
        "transparency_url": (
            "https://adstransparency.google.com/advertiser/"
            f"{urllib.parse.quote(advertiser_id, safe='')}/creative/{urllib.parse.quote(creative_id, safe='')}"
        ),
        "scraped_at": scraped_at,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Pull ads from the public Google Ads Transparency Center.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--domain", help="domain, e.g. stripe.com")
    group.add_argument("--advertiser", help="advertiser name, e.g. HubSpot")
    group.add_argument("--advertiser-id", help="Google advertiser ID, e.g. AR16951989901585285121")
    parser.add_argument("--limit", type=int, default=50, help="max ads (default 50)")
    parser.add_argument("--advertisers", type=int, default=3, help="max advertisers for a name search (default 3)")
    parser.add_argument("--out", help="write CSV to this path instead of stdout")
    args = parser.parse_args()

    if args.domain:
        query, query_type = args.domain, "domain"
        domain = query.lower()
        for prefix in ("https://", "http://", "www."):
            if domain.startswith(prefix):
                domain = domain[len(prefix):]
        targets = [{"12": {"1": domain.split("/")[0], "2": True}}]
    elif args.advertiser_id:
        query, query_type = args.advertiser_id, "advertiserId"
        targets = [{"13": {"1": [query]}}]
    else:
        query, query_type = args.advertiser, "advertiserName"
        matches = rank_matches(query, suggestions(query, args.advertisers))
        targets = [{"13": {"1": [m["id"]]}} for m in matches]
        if not targets:
            print(f"No advertiser found for {query!r}", file=sys.stderr)
            return 1

    scraped_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    remaining = args.limit
    for target in targets:
        if remaining <= 0:
            break
        batch = [row(item, query, query_type, scraped_at) for item in creatives(target, remaining)]
        rows.extend(batch)
        remaining -= len(batch)

    if not rows:
        print("No ads returned.", file=sys.stderr)
        return 1

    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        print(f"{len(rows)} ads written to {args.out}", file=sys.stderr)
    else:
        writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

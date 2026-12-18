#!/usr/bin/env python3
"""Build data/artist_links.json from the artist-search master.

Source: the master spreadsheet's local JSON sync
(~/workspace/goals/goal-15/hidden_files/artist_search_data.json).
Only acts whose region is not 岡山 (近県・県外・海外) and that have
a confirmed official Instagram or X link are exported (user
decisions, 2026-12-18: Okayama acts get no schedule links -- a
link-covered lineup looks dirty, and the public schedule must not
turn into a band encyclopedia competitors can mine; 近県 is treated
the same as 県外 for now). Instagram wins over X when both exist.
Handles (@name) are expanded to URLs.

The schedule generator reads the exported file from the repo, so
refreshing the public links is: re-run this script, push the JSON.
"""
import json
import pathlib
import re
import sys

DEFAULT_SRC = pathlib.Path.home() / (
    "workspace/goals/goal-15/hidden_files/artist_search_data.json")
DEFAULT_OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "artist_links.json"
REGIONS = ("近県", "県外", "海外")


def to_url(value, service):
    v = (value or "").strip()
    if not v:
        return ""
    if v.startswith("http://") or v.startswith("https://"):
        return v.rstrip("/")
    handle = v.lstrip("@").strip()
    if not handle or re.search(r"\s", handle):
        return ""
    if service == "instagram":
        return "https://www.instagram.com/%s/" % handle
    return "https://x.com/%s" % handle


def build(src_path):
    data = json.loads(pathlib.Path(src_path).read_text(encoding="utf-8"))
    out = []
    for it in data:
        if it.get("region") not in REGIONS:
            continue
        url = to_url(it.get("instagram"), "instagram") or to_url(it.get("x"), "x")
        if not url:
            continue
        raw_variants = it.get("variants") or ""
        if isinstance(raw_variants, list):
            variants = [str(v).strip() for v in raw_variants]
        else:
            variants = [v.strip() for v in str(raw_variants).split("、")]
        # ※-prefixed entries are stage-turnover notes, not name forms.
        variants = [v for v in variants if v and not v.startswith("※")]
        out.append({
            "name": it.get("name", ""),
            "variants": variants,
            "region": it.get("region"),
            "url": url,
        })
    out.sort(key=lambda e: e["name"])
    return out


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else str(DEFAULT_SRC)
    entries = build(src)
    DEFAULT_OUT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUT.write_text(
        json.dumps(entries, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote %d entries -> %s" % (len(entries), DEFAULT_OUT))


if __name__ == "__main__":
    main()

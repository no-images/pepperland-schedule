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
import unicodedata

DEFAULT_SRC = pathlib.Path.home() / (
    "workspace/goals/goal-15/hidden_files/artist_search_data.json")
DEFAULT_OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "artist_links.json"
DEFAULT_UPCOMING = pathlib.Path(__file__).resolve().parent.parent / "data" / "upcoming_artists.json"
DEFAULT_EXCLUDE = pathlib.Path(__file__).resolve().parent.parent / "data" / "site_link_exclude.json"
REGIONS = ("近県", "県外", "海外")


def _norm_key(s):
    s = re.sub(r"[（(][^（）()]*[）)]\s*$", "", (s or "").strip())
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", "", s).lower()


def split_variants(it):
    raw = it.get("variants") or ""
    if isinstance(raw, list):
        variants = [str(v).strip() for v in raw]
    else:
        variants = [v.strip() for v in str(raw).split("、")]
    # ※-prefixed entries are stage-turnover notes, not name forms.
    return [v for v in variants if v and not v.startswith("※")]


def to_url(value, service):
    v = (value or "").strip()
    if not v:
        return ""
    if v.startswith("http://") or v.startswith("https://"):
        return v.rstrip("/")
    if service == "website":
        if "." in v and not re.search(r"\s", v):
            return "https://" + v.rstrip("/")
        return ""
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
        url = (to_url(it.get("instagram"), "instagram") or to_url(it.get("x"), "x")
               or to_url(it.get("website"), "website"))
        if not url:
            continue
        out.append({
            "name": it.get("name", ""),
            "variants": split_variants(it),
            "region": it.get("region"),
            "url": url,
        })
    out.sort(key=lambda e: e["name"])
    return out


def merge_upcoming(entries, upcoming_path):
    """Add booked-but-not-yet-played acts from the upcoming ledger.

    The ledger (data/upcoming_artists.json) is maintained from the
    booking rooms for acts the master does not know yet. An entry
    with a URL joins the link table unless the master already covers
    one of its names; once the act has played and entered the
    master, the master entry takes over.
    """
    try:
        upcoming = json.loads(
            pathlib.Path(upcoming_path).read_text(encoding="utf-8"))
    except Exception:
        return entries, 0
    seen = set()
    for e in entries:
        for n in [e.get("name", "")] + list(e.get("variants") or []):
            seen.add(_norm_key(n))
    added = 0
    for it in upcoming:
        url = (it.get("url") or "").strip()
        if not url:
            continue
        variants = split_variants(it)
        names = [it.get("name", "")] + variants
        if any(_norm_key(n) in seen for n in names if n):
            continue
        entries.append({
            "name": it.get("name", ""),
            "variants": variants,
            "region": it.get("region"),
            "url": url,
        })
        added += 1
    entries.sort(key=lambda e: e["name"])
    return entries, added


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else str(DEFAULT_SRC)
    entries = build(src)
    entries, added = merge_upcoming(entries, DEFAULT_UPCOMING)
    print("upcoming merged:", added)
    if DEFAULT_EXCLUDE.exists():
        excluded = {e["name"] for e in json.loads(
            DEFAULT_EXCLUDE.read_text(encoding="utf-8"))}
        before = len(entries)
        entries = [e for e in entries if e["name"] not in excluded]
        print("site-link excluded:", before - len(entries))
    DEFAULT_OUT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUT.write_text(
        json.dumps(entries, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote %d entries -> %s" % (len(entries), DEFAULT_OUT))


if __name__ == "__main__":
    main()

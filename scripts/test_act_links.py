#!/usr/bin/env python3
"""Non-Okayama acts with a master link get linked names (2026-12-18).

The lineup segments built by body_to_html link an act's name to its
official Instagram/X when the act is in data/artist_links.json
（近県・県外・海外 only; Okayama acts never appear in that file).
Matching is conservative: normalized exact key, trailing
parenthetical dropped for the key only, label prefixes (DJ：) link
only the name part, and ambiguous keys are dropped at load time.
"""
import importlib.util
import json
import pathlib
import tempfile

spec = importlib.util.spec_from_file_location(
    "generate", pathlib.Path(__file__).with_name("generate.py"))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

fails = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        fails.append(name)


DATA = [
    {"name": "moon drop", "variants": [], "region": "県外",
     "url": "https://www.instagram.com/moondrop_official/"},
    {"name": "脱線ジョン", "variants": [], "region": "県外",
     "url": "https://x.com/dassenjohn"},
    {"name": "DJ DDcoming", "variants": [], "region": "県外",
     "url": "https://x.com/ddcoming"},
    {"name": "Dup Band", "variants": [], "region": "県外",
     "url": "https://x.com/dup_a"},
    {"name": "DUP BAND", "variants": [], "region": "海外",
     "url": "https://x.com/dup_b"},
    {"name": "Variant Act", "variants": ["バリアントアクト"], "region": "海外",
     "url": "https://www.instagram.com/variantact/"},
]

with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                 encoding="utf-8") as f:
    json.dump(DATA, f, ensure_ascii=False)
    path = f.name

g.ARTIST_LINKS = g.load_artist_links(path)

# 1. Plain match, case/space-insensitive
out = g.body_to_html("MOON DROP／\n岡山バンド")
check("case-insensitive link", '<a class="act-link" href="https://www.instagram.com/moondrop_official/"' in out)
check("unlisted act stays plain", "岡山バンド</span>" in out and "岡山バンド</a>" not in out)

# 2. Trailing parenthetical: key drops it, display keeps it
out = g.body_to_html("脱線ジョン(長崎)／\n岡山バンド")
check("parenthetical act linked", '<a class="act-link" href="https://x.com/dassenjohn" target="_blank" rel="noopener">脱線ジョン(長崎)</a>' in out)

# 3. Label prefix: only the name part is linked
out = g.body_to_html("DJ：DJ DDcoming／\n岡山バンド")
check("label prefix kept outside link", 'DJ：<a class="act-link" href="https://x.com/ddcoming"' in out)

# 4. Variant (alias) name matches
out = g.body_to_html("バリアントアクト／\n岡山バンド")
check("variant name linked", "https://www.instagram.com/variantact/" in out)

# 5. Ambiguous key (two entries, different URLs) is dropped
out = g.body_to_html("Dup Band／\n岡山バンド")
check("ambiguous act not linked", "act-link" not in out)

# 5b. Standalone lines (no ／ convention, e.g. overseas one-offs):
# a line that is exactly a linked act links; prose does not.
out = g.body_to_html("Paolo的説明文です。\nMOON DROP\nただの文章の行")
check("standalone act line linked", '<a class="act-link" href="https://www.instagram.com/moondrop_official/"' in out)
check("prose lines stay plain", "Paolo的説明文です。<br>" in out and "ただの文章の行" in out)
out = g.body_to_html("MOON DROP は素晴らしいバンドです、ぜひ観てください")
check("act name inside a sentence not linked", "act-link" not in out)

# 6. No data loaded: nothing links
g.ARTIST_LINKS = {}
out = g.body_to_html("MOON DROP／\n岡山バンド")
check("empty table: no links", "act-link" not in out)

# 7. CSS carries the act-link treatment (colour only, no underline)
css = pathlib.Path(__file__).with_name("..").joinpath(
    "site_assets", "style.css").read_text(encoding="utf-8")
check("css act-link rule", ".acts-line a.act-link" in css and "text-decoration:none" in css)

print("FAILED:", fails if fails else "none")
raise SystemExit(1 if fails else 0)

#!/usr/bin/env python3
"""Tall-layout wrap: on PC the ARTIST/body text flows beside the floated
flyer and continues full width below it; on phones it returns to the
bordered box below. User-approved 2026-12-11."""
import re
import sys
from datetime import datetime
sys.path.insert(0, ".")
import generate as g

CSS = open("../site_assets/style.css", encoding="utf-8").read()

def ev(layout_size):
    e = {
        "uid": "x", "slug": "2026-12-10-x", "title": "T", "bar": "#123456",
        "open": datetime(2026, 12, 10, 19, 0), "start": datetime(2026, 12, 10, 19, 30),
        "ticket_main": "1900", "ticket_extra": "", "guides": [],
        "body": "Artist A\nIntro text", "flyer": "http://example.com/f.jpg",
        "flyer_size": layout_size, "flyer_copy": None,
    }
    return e

def card_main_inner(html):
    """Return the inner HTML of the .card-main div (depth-matched)."""
    i = html.find('<div class="card-main')
    j = html.find('>', i) + 1
    depth = 1
    for m in re.finditer(r'<div|</div>', html[j:]):
        if m.group(0) == '<div':
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return html[j:j + m.start()]
    raise AssertionError("card-main not closed")

# tall: acts-box inside card-main
tall = g.card_html(ev((600, 900)), "../")
assert "layout-tall" in tall
assert "acts-box" in card_main_inner(tall), "tall: acts-box must be inside card-main"

# wide: acts-box outside card-main
wide = g.card_html(ev((900, 600)), "../")
assert "layout-wide" in wide
assert "acts-box" not in card_main_inner(wide), "wide: acts-box stays outside card-main"
assert "acts-box" in wide

# legacy (dimensions unknown): acts-box inside card-main too (2026-12-11)
leg = g.card_html(ev(None), "../")
assert "layout-legacy" in leg
assert "acts-box" in card_main_inner(leg), "legacy: acts-box must be inside card-main"

# placeholder flyer: square sticker class, legacy wrap
ph = ev(None)
ph["flyer"] = g.FALLBACK_FLYER
ph_html = g.card_html(ph, "../")
assert "flyer-ph" in ph_html, "placeholder flyer must carry flyer-ph"
assert "acts-box" in card_main_inner(ph_html)
# detail page: placeholder also wraps inside card-main
det = g.detail_page(ph, "../", "https://example.com/")
i = det.find('<div class="card-main')
j = det.find('detail-actions')
assert "flyer-ph" in det[i:j] and "acts-box" in det[i:j], "detail: placeholder wraps inside card-main"

# CSS: float wrap in base rules
assert ".card-main.layout-tall{display:block}" in CSS
assert ".layout-tall .flyer-tall{float:left" in CSS
assert ".layout-tall .acts-box{border:none" in CSS
assert ".card-main.layout-legacy{display:block}" in CSS
assert ".layout-legacy .flyer{float:left" in CSS
assert ".layout-legacy .acts-box{border:none" in CSS
# placeholder sticker: square frame, no blurred backdrop
assert ".flyer-ph{aspect-ratio:1/1}" in CSS
assert ".flyer-ph .flyer-bg{display:none}" in CSS
# phone restore inside a max-width:640px block
m = re.search(r"@media \(max-width:640px\)\{(.*?)\n\}", CSS, re.S)
found = False
for mm in re.finditer(r"@media \(max-width:640px\)\{", CSS):
    block = CSS[mm.start():mm.start()+4000]
    if ".layout-tall .acts-box,.layout-legacy .acts-box{clear:both" in block:
        found = True
assert found, "phone: acts-box clear+both restore must be in max-width:640px media"

print("test_wrap_layout: all OK")

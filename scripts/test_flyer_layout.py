#!/usr/bin/env python3
"""Unit tests for the flyer-aspect card layouts and the body-link wrap.

Layout contract (approved previews A4 / P2):
- landscape flyer (w > h) -> "wide": flyer full width on top, then the
  date on its own line, then OPEN / START / TICKET on ONE line, then
  ticket notes and play guides below.
- portrait / square flyer -> "tall": flyer ~48% wide on the left,
  date / OPEN / START / TICKET stacked in the right column.
- no real flyer (50th placeholder, or size unknown) -> "legacy".
Also pins the CSS that keeps long URLs inside the ARTIST box.

Run: python3 test_flyer_layout.py
"""
import datetime as dt
import io
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402

JST = generate.JST
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_event(**kw):
    e = {
        "uid": "test-uid",
        "title": "test event",
        "open": dt.datetime(2026, 12, 4, 18, 30, tzinfo=JST),
        "start": dt.datetime(2026, 12, 4, 19, 0, tzinfo=JST),
        "location": "",
        "description": "",
        "flyer": "http://example.com/flyer.jpg",
        "flyer_copy": "assets/flyers/xxxx.svg",
        "flyer_size": (1000, 713),
        "body": "some artist",
        "ticket_main": "4800 (DRINK\xe4\xbb\xa3\xe5\x88\xa5)",
        "ticket_extra": "presale note line",
        "guides": [{"label": "pia", "url": "https://t.pia.jp/"}],
        "slug": "2026-12-04-1830",
        "bar": "#9c3a1c",
    }
    e.update(kw)
    return e


def test_layout_choice():
    assert generate.flyer_layout(make_event(flyer_size=(1000, 713))) == "wide"
    assert generate.flyer_layout(make_event(flyer_size=(665, 1000))) == "tall"
    assert generate.flyer_layout(make_event(flyer_size=(1000, 1000))) == "tall"
    # placeholder 50th image keeps the legacy layout even with a size
    assert generate.flyer_layout(make_event(
        flyer=generate.FALLBACK_FLYER, flyer_size=(1000, 1000))) == "legacy"
    # unknown size -> legacy
    assert generate.flyer_layout(make_event(flyer_size=None)) == "legacy"
    e = make_event()
    del e["flyer_size"]
    assert generate.flyer_layout(e) == "legacy"


def test_prepare_copies_records_size():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (200, 60, 30)).save(buf, "JPEG")
    e = make_event(_img=buf.getvalue())
    with tempfile.TemporaryDirectory() as tmp:
        generate.prepare_flyer_copies([e], tmp)
    assert e["flyer_copy"] and e["flyer_copy"].endswith(".svg"), e["flyer_copy"]
    assert e["flyer_size"] == (800, 600), e["flyer_size"]
    assert generate.flyer_layout(e) == "wide"


def _order(h, *needles):
    idx = [h.index(n) for n in needles]
    assert idx == sorted(idx), (needles, idx)


def test_card_wide():
    h = generate.card_html(make_event(flyer_size=(1000, 713)), "")
    assert 'class="card-main layout-wide"' in h, h
    assert 'class="flyer flyer-wide"' in h
    assert 'class="facts facts-wide"' in h
    m = re.search(r'<div class="os-line">(.*?)</div>', h, re.S)
    assert m, h
    line = m.group(1)
    _order(line, "OPEN", "18:30", "START", "19:00", "TICKET", "4800")
    # date line first, then the one-liner, then notes, then guides
    _order(h, "ev-date", "os-line", "extra-line", "guides")
    # no stacked rows in the wide layout
    assert "time-row" not in h and 'class="times"' not in h


def test_card_tall():
    h = generate.card_html(make_event(flyer_size=(665, 1000)), "")
    assert 'class="card-main layout-tall"' in h, h
    assert 'class="flyer flyer-tall"' in h
    assert 'class="facts facts-tall"' in h
    assert h.count('class="time-row"') == 2, h
    _order(h, "ev-date", "OPEN", "START", "TICKET", "extra-line", "guides")
    assert "os-line" not in h and 'class="times"' not in h


def test_card_legacy():
    h = generate.card_html(make_event(
        flyer=generate.FALLBACK_FLYER, flyer_size=(1000, 1000)), "")
    # since 2026-12-11 legacy cards also carry their layout class and
    # join the wrap family; the placeholder flyer is a square sticker
    assert 'class="card-main layout-legacy"' in h, h
    assert 'class="flyer flyer-ph"' in h
    assert 'class="times"' in h  # classic OPEN/START combined row
    assert "os-line" not in h and "time-row" not in h


def test_detail_layouts():
    w = generate.detail_page(make_event(flyer_size=(1000, 713)), "../../",
                             generate.DEFAULT_BASE_URL)
    assert 'class="card-main layout-wide"' in w and "os-line" in w, w[:2000]
    t = generate.detail_page(make_event(flyer_size=(665, 1000)), "../../",
                             generate.DEFAULT_BASE_URL)
    assert 'class="card-main layout-tall"' in t
    assert t.count('class="time-row"') == 2
    g = generate.detail_page(make_event(flyer_size=None), "../../",
                             generate.DEFAULT_BASE_URL)
    assert 'class="card-main layout-legacy"' in g


def test_css_rules():
    css = open(os.path.join(ROOT, "site_assets", "style.css"),
               encoding="utf-8").read()
    # long URLs in the body must wrap inside the card
    assert "overflow-wrap:anywhere" in css
    assert ".acts-line" in css and ".acts-line a" in css
    # layout variants
    assert ".flyer-wide" in css and "max-height:520px" in css
    assert ".flyer-tall" in css and "flex:0 0 48%" in css
    assert ".card-main.layout-wide{flex-direction:column}" in css
    assert ".facts-tall .time-row" in css


if __name__ == "__main__":
    test_layout_choice()
    test_prepare_copies_records_size()
    test_card_wide()
    test_card_tall()
    test_card_legacy()
    test_detail_layouts()
    test_css_rules()
    print("all flyer-layout tests passed")

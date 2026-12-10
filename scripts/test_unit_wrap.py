#!/usr/bin/env python3
"""Unit tests for the phone-width wrap fix (unit nowrap + font shrink).

Contract (approved by the owner after phone screenshots):
- "date + weekday", "OPEN + time", "START + time" and each price
  token are nowrap .unit spans: a narrow column may only break
  BETWEEN units, never inside one.
- The (DRINK代別) note is glued to the LAST price token in a single
  unit, so it can neither split mid-word ("(DRINK代/別)") nor be
  orphaned alone on the next line away from any price.
- On <=640px the facts area shrinks a step (.facts 13px, .ev-date
  24px) so most events fit their intended lines; PC is unchanged.

Run: python3 test_unit_wrap.py
"""
import datetime as dt
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402

JST = generate.JST
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRINK = "(DRINK代別)"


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
        "ticket_main": "4800 " + DRINK,
        "ticket_extra": "",
        "guides": [],
        "slug": "2026-12-04-1830",
        "bar": "#9c3a1c",
    }
    e.update(kw)
    return e


def test_ticket_units_simple():
    h = generate.ticket_html(make_event(ticket_main="4800 " + DRINK))
    # price and note share ONE unit; the note span sits inside it
    assert ('<span class="unit">4800 <span class="ticket-note">%s</span></span>'
            % DRINK) in h, h
    assert h.startswith('<span class="tk"><span class="lab">TICKET</span> '), h


def test_ticket_units_long_price():
    # the screenshot case: "前売¥1400 当日¥1900 (DRINK代別)" must break
    # only between tokens, and the note stays glued to the last token
    h = generate.ticket_html(
        make_event(ticket_main="前売¥1400 当日¥1900 " + DRINK))
    assert '<span class="unit">前売¥1400</span>' in h, h
    assert ('<span class="unit">当日¥1900 <span class="ticket-note">%s</span></span>'
            % DRINK) in h, h
    # the note text itself appears exactly once, inside the unit
    assert h.count(DRINK) == 1, h


def test_ticket_units_spaceless_price():
    # the actual 2026-12-02 data has NO spaces at all:
    # "前売¥1400当日¥1900(DRINK代別)" must still split into price
    # segments, with the note glued to the last segment
    h = generate.ticket_html(
        make_event(ticket_main="前売¥1400当日¥1900" + DRINK))
    assert '<span class="unit">前売¥1400</span>' in h, h
    assert ('<span class="unit">当日¥1900 <span class="ticket-note">%s</span></span>'
            % DRINK) in h, h


def test_ticket_no_note_and_slash_price():
    h = generate.ticket_html(make_event(ticket_main="2500/3000"))
    assert '<span class="unit">2500/3000</span>' in h, h
    assert "ticket-note" not in h, h
    # full-width paren variant of the note is recognised too
    h = generate.ticket_html(make_event(ticket_main="3000（DRINK代別）"))
    assert ('<span class="unit">3000 <span class="ticket-note">（DRINK代別）</span></span>'
            in h), h


def _unit_re(label, value):
    return re.compile(
        r'<span class="unit"><span class="lab">%s</span> %s</span>'
        % (label, re.escape(value)))


def test_card_units_all_layouts():
    for size, layout in [((1000, 713), "wide"), ((665, 1000), "tall")]:
        h = generate.card_html(make_event(flyer_size=size), "")
        assert _unit_re("OPEN", "18:30").search(h), (layout, h)
        assert _unit_re("START", "19:00").search(h), (layout, h)
        # date + weekday glued in one unit (2026-12-04 is a Friday)
        assert re.search(
            r'<span class="unit"><a href="[^"]*">.*?</a> '
            r'<span class="wd[^"]*">金</span></span>', h, re.S), (layout, h)
        assert ('<span class="unit">4800 <span class="ticket-note">'
                in h), (layout, h)
    # legacy layout: combined .times row still uses units
    h = generate.card_html(make_event(
        flyer=generate.FALLBACK_FLYER, flyer_size=(1000, 1000)), "")
    assert _unit_re("OPEN", "18:30").search(h), h
    assert _unit_re("START", "19:00").search(h), h


def test_detail_units():
    h = generate.detail_page(make_event(flyer_size=(1000, 713)), "../../",
                             generate.DEFAULT_BASE_URL)
    assert _unit_re("OPEN", "18:30").search(h), h[:3000]
    assert re.search(r'<span class="unit"><span class="yr">2026</span>'
                     r'\.12\.04 <span class="wd[^"]*">金</span></span>',
                     h), h[:3000]


def test_css_rules():
    css = open(os.path.join(ROOT, "site_assets", "style.css"),
               encoding="utf-8").read()
    assert ".unit{white-space:nowrap}" in css
    m = re.search(r"\.ticket-note\{([^}]*)\}", css)
    assert m and "white-space:nowrap" in m.group(1), css
    m = re.search(r"@media \(max-width:640px\)\{(.*?)\n\}", css, re.S)
    assert m, css
    block = m.group(1)
    assert ".ev-date{font-size:24px}" in block, block
    assert ".facts{font-size:13px}" in block, block
    # the shrink must live ONLY inside the phone media query
    outside = css[:m.start()] + css[m.end():]
    assert ".facts{font-size:13px}" not in outside


if __name__ == "__main__":
    test_ticket_units_simple()
    test_ticket_units_long_price()
    test_ticket_units_spaceless_price()
    test_ticket_no_note_and_slash_price()
    test_card_units_all_layouts()
    test_detail_units()
    test_css_rules()
    print("all unit-wrap tests passed")

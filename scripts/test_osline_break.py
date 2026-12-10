#!/usr/bin/env python3
"""Unit tests for the phone-only line break before TICKET in .os-line.

Contract (approved by the owner from previews):
- Wide layout (landscape flyer) shows "OPEN .. START .. TICKET .."
  on ONE line on PC -- that stays untouched.
- At phone widths (the existing max-width:640px media query) the
  TICKET block (.os-line .tk) becomes display:block, so it always
  starts on its own line: line 1 = "OPEN 18:30 START 19:00",
  line 2 = "TICKET 4800 (DRINK代別)".
- The rule must live ONLY inside the max-width:640px media query
  (PC rendering unchanged), and it must be scoped to .os-line so the
  tall/legacy layouts (where .tk is a direct .facts flex item) are
  not affected.
- The unit nowrap spans from test_unit_wrap stay as they are inside
  the os-line; the break happens between the START unit and the
  TICKET block, never inside a unit.

Run: python3 test_osline_break.py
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
RULE = ".os-line .tk{display:block}"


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


def _media_blocks(css):
    """Yield (query, body) for every @media block, brace-matched."""
    for m in re.finditer(r"@media[^{]+\{", css):
        depth = 1
        i = m.end()
        while depth and i < len(css):
            if css[i] == "{":
                depth += 1
            elif css[i] == "}":
                depth -= 1
            i += 1
        yield m.group(0), css[m.end():i - 1]


def _strip_media(css):
    """CSS with every @media block removed (i.e. the PC/base rules)."""
    out = []
    pos = 0
    for m in re.finditer(r"@media[^{]+\{", css):
        depth = 1
        i = m.end()
        while depth and i < len(css):
            if css[i] == "{":
                depth += 1
            elif css[i] == "}":
                depth -= 1
            i += 1
        out.append(css[pos:m.start()])
        pos = i
    out.append(css[pos:])
    return "".join(out)


def test_css_rule_scoped_to_phone_media():
    css = open(os.path.join(ROOT, "site_assets", "style.css"),
               encoding="utf-8").read()
    # the break rule exists inside a max-width:640px media block
    phone = [body for q, body in _media_blocks(css)
             if "max-width:640px" in q]
    assert phone, "no max-width:640px media block found"
    assert any(RULE in b for b in phone), phone
    # and nowhere in the base (PC) rules
    assert RULE not in _strip_media(css)
    assert ".os-line .tk" not in _strip_media(css)


def _os_line(html):
    m = re.search(r'<div class="os-line">(.*?)</div>', html, re.S)
    assert m, html[:2000]
    return m.group(1)


def test_wide_markup_card_and_detail():
    # card (wide): os-line holds OPEN unit, START unit, then .tk
    h = generate.card_html(make_event(flyer_size=(1000, 713)), "")
    line = _os_line(h)
    assert '<span class="unit"><span class="lab">OPEN</span> 18:30</span>' \
        in line, line
    assert '<span class="unit"><span class="lab">START</span> 19:00</span>' \
        in line, line
    assert line.index('class="tk"') > line.index("START"), line
    # the ticket block still carries its glued price+note unit
    assert ('<span class="unit">4800 <span class="ticket-note">%s</span></span>'
            % DRINK) in line, line
    # detail page (wide): same os-line structure
    h = generate.detail_page(make_event(flyer_size=(1000, 713)), "../../",
                             generate.DEFAULT_BASE_URL)
    line = _os_line(h)
    assert '<span class="tk">' in line, line
    assert line.index('class="tk"') > line.index("START"), line


def test_other_layouts_have_no_os_line():
    # tall: ticket is a direct .facts item, not inside .os-line, so the
    # phone break rule cannot touch it
    h = generate.card_html(make_event(flyer_size=(665, 1000)), "")
    assert "os-line" not in h, h[:2000]
    assert '<span class="tk">' in h, h[:2000]
    # legacy: same
    h = generate.card_html(make_event(
        flyer=generate.FALLBACK_FLYER, flyer_size=(1000, 1000)), "")
    assert "os-line" not in h, h[:2000]


if __name__ == "__main__":
    test_css_rule_scoped_to_phone_media()
    test_wide_markup_card_and_detail()
    test_other_layouts_have_no_os_line()
    print("all os-line break tests passed")

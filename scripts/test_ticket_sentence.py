#!/usr/bin/env python3
"""Unit tests for the sentence-style ticket fix.

Contract (approved by the owner after the 2027-03-27 Okayama Yukai
screenshot overflowed the card):
- A ticket main line that is a price pattern (only price parts:
  amounts, ¥/円, / or 〜 ranges, 前売/当日 segments, the (DRINK代別)
  note, ASCII price words like SOLD OUT / Under23) keeps the
  wrap-safe nowrap .unit treatment from test_unit_wrap.py.
- A main line that is free prose (e.g. 参加費は無料（レジュメなどの
  コピー代の実費はいただいております）) is a sentence: NO nowrap
  units, it renders as flowing text (.ticket-text) that wraps inside
  the column.  A (DRINK代別) note inside a sentence is still styled
  and kept whole at the end.

Run: python3 test_ticket_sentence.py
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402

JST = generate.JST
DRINK = "(DRINK代別)"
YUKAI = "参加費は無料（レジュメなどのコピー代の実費はいただいております）"


def make_event(**kw):
    e = {
        "uid": "test-uid",
        "title": "test event",
        "open": dt.datetime(2027, 3, 27, 23, 30, tzinfo=JST),
        "start": dt.datetime(2027, 3, 27, 23, 30, tzinfo=JST),
        "location": "",
        "description": "",
        "flyer": "http://example.com/flyer.jpg",
        "flyer_copy": "assets/flyers/xxxx.svg",
        "flyer_size": (665, 1000),
        "body": "some artist",
        "ticket_main": YUKAI,
        "ticket_extra": "",
        "guides": [],
        "slug": "2027-03-27-2330",
        "bar": "#175d8a",
    }
    e.update(kw)
    return e


def test_classifier():
    price = [
        "2500/3000" + DRINK,
        "前売¥1400当日¥1900" + DRINK,
        "4800 " + DRINK,
        "¥1900" + DRINK,
        "2500" + DRINK + "Under23 ¥1000",
        "3000" + DRINK + " U22 ¥1,500+1d¥600",
        "SOLD OUT!! " + DRINK,
        "SOLDOUT!! 3500／4000" + DRINK,
        "1200",
        DRINK,  # note alone keeps the unit form
    ]
    for s in price:
        assert generate.is_price_main(s), s
    sentence = [
        YUKAI,
        "参加費は無料です " + DRINK,
        "ワンドリンクオーダー",
        "未定" + DRINK,
        "無料" + DRINK,
        "5500" + DRINK + "※未就学児童入場不可",
        "当日券は3000円です",
    ]
    for s in sentence:
        assert not generate.is_price_main(s), s


def test_sentence_ticket_html():
    h = generate.ticket_html(make_event(ticket_main=YUKAI))
    assert 'class="unit"' not in h, h
    assert '<span class="ticket-text">%s</span>' % YUKAI in h, h
    assert h.startswith('<span class="tk"><span class="lab">TICKET</span> '), h


def test_sentence_with_drink_note():
    h = generate.ticket_html(
        make_event(ticket_main="参加費は無料です " + DRINK))
    assert 'class="unit"' not in h, h
    assert ('<span class="ticket-text">参加費は無料です '
            '<span class="ticket-note">%s</span></span>' % DRINK) in h, h


def test_price_ticket_html_unchanged():
    h = generate.ticket_html(make_event(ticket_main="2500/3000" + DRINK))
    assert ('<span class="unit">2500/3000 '
            '<span class="ticket-note">%s</span></span>' % DRINK) in h, h
    assert "ticket-text" not in h, h
    h = generate.ticket_html(
        make_event(ticket_main="前売¥1400当日¥1900" + DRINK))
    assert '<span class="unit">前売¥1400</span>' in h, h
    assert ('<span class="unit">当日¥1900 '
            '<span class="ticket-note">%s</span></span>' % DRINK) in h, h
    assert "ticket-text" not in h, h


def test_sentence_in_card_and_detail():
    e = make_event()
    card = generate.card_html(e, "")
    assert '<span class="ticket-text">%s</span>' % YUKAI in card, card
    assert 'class="unit">参加費' not in card, card
    detail = generate.detail_page(e, "../../", generate.DEFAULT_BASE_URL)
    assert '<span class="ticket-text">%s</span>' % YUKAI in detail, detail


def test_css_rule():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    css = open(os.path.join(root, "site_assets", "style.css"),
               encoding="utf-8").read()
    assert ".ticket-text{overflow-wrap:anywhere}" in css, css


if __name__ == "__main__":
    test_classifier()
    test_sentence_ticket_html()
    test_sentence_with_drink_note()
    test_price_ticket_html_unchanged()
    test_sentence_in_card_and_detail()
    test_css_rule()
    print("all ticket-sentence tests passed")

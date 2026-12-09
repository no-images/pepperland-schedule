#!/usr/bin/env python3
"""Unit tests for the top-page "glide to today" auto-scroll hooks.

The glide itself lives in site_assets/app.js and runs only when the
page sets window.AUTO_SCROLL_TODAY (top page only) and cards carry a
data-date attribute it can match against Asia/Tokyo "today". These
tests pin the generator side of that contract: every card exposes its
date, the flag is emitted on the top page only, and neither month
archive pages nor detail pages carry it.

Run: python3 test_autoscroll.py
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402

JST = generate.JST


def make_event(day=5, **kw):
    e = {
        "uid": "test-uid",
        "title": "test event",
        "open": dt.datetime(2027, 1, day, 18, 0, tzinfo=JST),
        "start": dt.datetime(2027, 1, day, 18, 30, tzinfo=JST),
        "location": "",
        "description": "",
        "flyer": "",
        "flyer_copy": None,
        "body": "",
        "ticket_main": "",
        "ticket_extra": "",
        "guides": [],
        "slug": "2027-01-%02d-1800" % day,
        "bar": "#1f2a44",
    }
    e.update(kw)
    return e


def test_card_has_data_date():
    h = generate.card_html(make_event(day=5), "")
    assert 'data-date="2027-01-05"' in h, h
    h2 = generate.card_html(make_event(day=23), "")
    assert 'data-date="2027-01-23"' in h2, h2


def test_top_page_sets_flag():
    e = make_event()
    page = generate.month_page(2027, 1, [e], {(2027, 1)}, "",
                               generate.DEFAULT_BASE_URL, is_top=True)
    assert "window.AUTO_SCROLL_TODAY = true;" in page, page[:400]
    assert 'data-date="2027-01-05"' in page


def test_month_archive_page_has_no_flag():
    e = make_event()
    page = generate.month_page(2027, 1, [e], {(2027, 1)}, "../../",
                               generate.DEFAULT_BASE_URL)
    assert "AUTO_SCROLL_TODAY" not in page
    # cards still carry their dates (harmless outside the top page)
    assert 'data-date="2027-01-05"' in page


def test_detail_page_has_no_flag():
    page = generate.detail_page(make_event(), "../../",
                                generate.DEFAULT_BASE_URL)
    assert "AUTO_SCROLL_TODAY" not in page


if __name__ == "__main__":
    test_card_has_data_date()
    test_top_page_sets_flag()
    test_month_archive_page_has_no_flag()
    test_detail_page_has_no_flag()
    print("all auto-scroll tests passed")

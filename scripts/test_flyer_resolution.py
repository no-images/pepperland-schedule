#!/usr/bin/env python3
"""Unit tests for flyer resolution in generate.py.

Priority: (1) <a><img> tag URL in the description, (2) a bare filename
marker in the body text (e.g. "2026-12-13-2.jpg", resolved under
_userdata/ap/<year>ap/ and removed from the displayed body),
(3) the date-based standard URL.

Run: python3 test_flyer_resolution.py
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402

JST = dt.timezone(dt.timedelta(hours=9))


def raw(desc, day="2026-12-13"):
    d = dt.datetime.fromisoformat(day + "T18:00:00").replace(tzinfo=JST)
    return [{
        "uid": "t1", "title": "テスト公演", "open": d, "start": d,
        "location": "", "description": desc,
    }]


def test_marker_adopted_and_hidden():
    ev = generate.build_events(raw("出演者いろいろ\n2026-12-13-2.jpg\nよろしく"))[0]
    assert ev["flyer"] == \
        "http://www.pepperland.net/_userdata/ap/2026ap/2026-12-13-2.jpg", ev["flyer"]
    assert "2026-12-13-2.jpg" not in ev["body"], ev["body"]
    assert "出演者いろいろ" in ev["body"]


def test_marker_jpeg_variant():
    ev = generate.build_events(raw("2026-12-13.jpeg"))[0]
    assert ev["flyer"] == \
        "http://www.pepperland.net/_userdata/ap/2026ap/2026-12-13.jpeg", ev["flyer"]
    assert "2026-12-13.jpeg" not in ev["body"]


def test_tag_wins_over_marker():
    desc = ('<a href="http://www.pepperland.net/_userdata/ap/2026ap/2026-12-13.jpg">'
            '<img src="http://www.pepperland.net/_userdata/ap/2026ap/2026-12-13.jpg"></a>'
            "\n2026-12-13-2.jpg")
    ev = generate.build_events(raw(desc))[0]
    assert ev["flyer"] == \
        "http://www.pepperland.net/_userdata/ap/2026ap/2026-12-13.jpg", ev["flyer"]


def test_date_fallback():
    ev = generate.build_events(raw("タグもマーカーも無い本文"))[0]
    assert ev["flyer"] == \
        "http://www.pepperland.net/_userdata/ap/2026ap/2026-12-13.jpg", ev["flyer"]


if __name__ == "__main__":
    test_marker_adopted_and_hidden()
    test_marker_jpeg_variant()
    test_tag_wins_over_marker()
    test_date_fallback()
    print("all flyer resolution tests passed")

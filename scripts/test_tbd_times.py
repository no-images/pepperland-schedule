#!/usr/bin/env python3
"""Unit tests for the "time TBD" sentinel handling in generate.py.

Google Calendar cannot express "time undecided", so staff park such
shows at sentinel times: OPEN 11:11 with START 11:11 / 11:12 / 11:41
(the calendar app auto-picks +30 min). Pages must show
"OPEN TBD / START TBD" (with the Japanese word for TBD) and never the
sentinel digits in the visible text, while normal shows keep their
real times.

Run: python3 test_tbd_times.py
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402

JST = generate.JST
MITEI = "\u672a\u5b9a"


def at(h, m, day=5):
    return dt.datetime(2027, 1, day, h, m, tzinfo=JST)


def make_event(open_dt, start_dt, **kw):
    e = {
        "uid": "test-uid",
        "title": "test event",
        "open": open_dt,
        "start": start_dt,
        "location": "",
        "description": "",
        "flyer": "",
        "flyer_copy": None,
        "body": "",
        "ticket_main": "",
        "ticket_extra": "",
        "guides": [],
        "slug": "2027-01-05-1111",
        "bar": "#1f2a44",
    }
    e.update(kw)
    return e


def test_is_tbd_time():
    for h, m in [(11, 11), (11, 12), (11, 41)]:
        assert generate.is_tbd_time(at(h, m)), (h, m)
    for h, m in [(11, 10), (11, 13), (11, 40), (11, 42), (18, 0), (0, 0)]:
        assert not generate.is_tbd_time(at(h, m)), (h, m)


def test_open_start_text_sentinel_pairs():
    # The pairs staff actually produce: 11:11 -> 11:11 / 11:12 / 11:41.
    for end in [(11, 11), (11, 12), (11, 41)]:
        e = make_event(at(11, 11), at(*end))
        assert generate.open_start_text(e) == (MITEI, MITEI), end


def test_open_start_text_start_only_sentinel():
    # Only the START side parked on a sentinel still means TBD.
    e = make_event(at(18, 0), at(11, 41))
    assert generate.open_start_text(e) == (MITEI, MITEI)


def test_open_start_text_normal():
    e = make_event(at(18, 0), at(18, 30))
    assert generate.open_start_text(e) == ("18:00", "18:30")


def test_card_html_tbd():
    e = make_event(at(11, 11), at(11, 12))
    h = generate.card_html(e, "")
    assert "OPEN</span> " + MITEI in h, h
    assert "START</span> " + MITEI in h, h
    for digits in ("11:11", "11:12", "11:41"):
        assert digits not in h, digits


def test_card_html_normal_unchanged():
    e = make_event(at(18, 0), at(18, 30), slug="2027-01-05-1800")
    h = generate.card_html(e, "")
    assert "OPEN</span> 18:00" in h, h
    assert "START</span> 18:30" in h, h
    assert MITEI not in h, h


def test_detail_page_tbd():
    e = make_event(at(11, 11), at(11, 41))
    h = generate.detail_page(e, "../../", generate.DEFAULT_BASE_URL)
    # The visible times line shows TBD. (JSON-LD / calendar links
    # keep the raw datetimes as data plumbing.)
    assert "OPEN</span> " + MITEI in h, h
    assert "START</span> " + MITEI in h, h
    assert "OPEN</span> 11:11" not in h, h
    assert "START</span> 11:41" not in h, h


def test_detail_description_tbd():
    e = make_event(at(11, 11), at(11, 12))
    d = generate.detail_description(e)
    assert ("OPEN " + MITEI + " / START " + MITEI) in d, d
    assert "11:1" not in d and "11:41" not in d, d


def test_open_start_text_minute_01_rounds_to_00():
    # Windows calendar cannot save start == end, so a 20:00 show is
    # entered as 20:00 / 20:01; display must read 20:00 / 20:00.
    e = make_event(at(20, 0), at(20, 1))
    assert generate.open_start_text(e) == ("20:00", "20:00")


def test_open_start_text_minute_01_on_open_side():
    e = make_event(at(20, 1), at(20, 30))
    assert generate.open_start_text(e) == ("20:00", "20:30")


def test_open_start_text_other_minutes_untouched():
    e = make_event(at(19, 2), at(19, 21))
    assert generate.open_start_text(e) == ("19:02", "19:21")


def test_card_and_detail_minute_01():
    e = make_event(at(20, 0), at(20, 1), slug="2027-01-05-2000")
    h = generate.card_html(e, "")
    assert "OPEN</span> 20:00" in h, h
    assert "START</span> 20:00" in h, h
    assert "20:01" not in h, h
    d = generate.detail_page(e, "../../", generate.DEFAULT_BASE_URL)
    assert "OPEN</span> 20:00" in d, d
    assert "START</span> 20:00" in d, d


if __name__ == "__main__":
    test_is_tbd_time()
    test_open_start_text_sentinel_pairs()
    test_open_start_text_start_only_sentinel()
    test_open_start_text_normal()
    test_card_html_tbd()
    test_card_html_normal_unchanged()
    test_detail_page_tbd()
    test_detail_description_tbd()
    test_open_start_text_minute_01_rounds_to_00()
    test_open_start_text_minute_01_on_open_side()
    test_open_start_text_other_minutes_untouched()
    test_card_and_detail_minute_01()
    print("all TBD time tests passed")

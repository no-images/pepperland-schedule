#!/usr/bin/env python3
"""Unit tests for split_ticket in generate.py.

The calendar location field is the ticket block. Multi-line input
(lines separated by <br> / newlines / literal backslash-n sequences)
keeps its line structure: first line = price as written, URL lines
dropped (they become play-guide pills), remaining lines = extra
notes in order. Single-line input keeps the legacy behaviour.

Run: python3 test_ticket_split.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402

SENKO = "【オフィシャル先行：6/13(土)20:00～7/5(日)23:59】"
IPPAN = "【チケット一般発売：2026年8月29日(土)10:00〜】"
GUIDES = "ぴあ / e＋ / ローチケ"
URL = "https://w.pia.jp/t/afloodofcircle-tour2627/"


def test_multiline_br_input():
    loc = ("4800(DRINK代別)<br>" + URL + "<br>\n" + SENKO + "<br>\n"
           + IPPAN + "<br>\n\n" + GUIDES)
    main, extra = generate.split_ticket(loc)
    assert main == "4800(DRINK代別)", main
    assert extra.split("\n") == [SENKO, IPPAN, GUIDES], extra
    assert "http" not in main + extra


def test_multiline_literal_backslash_n():
    loc = ("4800(DRINK代別)<br>" + URL + "<br>"
           "\\n" + SENKO + "<br>"
           "\\n" + IPPAN + "<br>"
           "\\n\\n" + GUIDES)
    main, extra = generate.split_ticket(loc)
    assert main == "4800(DRINK代別)", main
    assert extra.split("\n") == [SENKO, IPPAN, GUIDES], extra


def test_u25_second_line():
    main, extra = generate.split_ticket("2500/3000(DRINK代別) \\nU-25 1,900(＋1DRINK）")
    assert main == "2500/3000(DRINK代別)", main
    assert extra == "U-25 1,900(＋1DRINK）", extra


def test_legacy_single_line_price_only():
    assert generate.split_ticket("2500/3000(DRINK代別)") == ("2500/3000(DRINK代別)", "")


def test_legacy_single_line_u25():
    main, extra = generate.split_ticket("2500/3000(DRINK代別) U-25 1,900")
    assert main == "2500/3000(DRINK代別)", main
    assert extra == "U-25 1,900", extra


def test_legacy_single_line_bar_split():
    main, extra = generate.split_ticket("3000｜U-25 2,000")
    assert main == "3000", main
    assert extra == "U-25 2,000", extra


def test_empty():
    assert generate.split_ticket("") == ("", "")
    assert generate.split_ticket(None) == ("", "")


def test_extra_html_lines():
    e = {"ticket_extra": "行1\n行2"}
    h = generate.extra_html(e)
    assert h.count('<p class="extra-line">') == 2, h
    assert generate.extra_html({"ticket_extra": ""}) == ""


def test_single_line_inline_url_removed():
    # One line, price + URL + note mixed: the URL token itself is
    # removed from the text (and still feeds the guide pills).
    loc = "3300 https://tiget.net/events/537991 (DRINK\u4ee3\u5225)"
    main, extra = generate.split_ticket(loc)
    assert main == "3300 (DRINK\u4ee3\u5225)", main
    assert extra == "", extra
    guides = generate.find_guide_links("", loc)
    assert guides == [{"url": "https://tiget.net/events/537991", "label": "TIGET"}], guides


def test_single_line_inline_url_real_data():
    # The actual calendar entry for 2027-02-13 (note before the URL,
    # double space): URL removed, remaining text keeps its place.
    loc = "3300(DRINK\u4ee3\u5225)  https://tiget.net/events/537991"
    main, extra = generate.split_ticket(loc)
    assert main == "3300(DRINK\u4ee3\u5225)", main
    assert extra == "", extra


def test_multiline_inline_url_in_first_line():
    loc = "3300 https://tiget.net/events/537991 (DRINK\u4ee3\u5225)<br>U-25 1,900"
    main, extra = generate.split_ticket(loc)
    assert main == "3300 (DRINK\u4ee3\u5225)", main
    assert extra == "U-25 1,900", extra


if __name__ == "__main__":
    test_multiline_br_input()
    test_multiline_literal_backslash_n()
    test_u25_second_line()
    test_legacy_single_line_price_only()
    test_legacy_single_line_u25()
    test_legacy_single_line_bar_split()
    test_empty()
    test_extra_html_lines()
    test_single_line_inline_url_removed()
    test_single_line_inline_url_real_data()
    test_multiline_inline_url_in_first_line()
    print("all ticket split tests passed")

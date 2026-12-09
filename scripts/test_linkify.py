#!/usr/bin/env python3
"""Unit tests for linkify_line in generate.py.

Body text (ARTIST / details) is plain text; URLs and mail addresses
in it become clickable links. Escaping happens per piece, so no
calendar text can inject markup, and sentence punctuation or
brackets after a URL stay outside the link.

Run: python3 test_linkify.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402

linkify = generate.linkify_line
A = '<a href="%s" target="_blank" rel="noopener">%s</a>'


def test_plain_url():
    h = linkify("FC\u4f1a\u54e1\u30db\u30fc\u30e0\u30da\u30fc\u30b8 https://balzac.ocnk.net")
    assert h == "FC\u4f1a\u54e1\u30db\u30fc\u30e0\u30da\u30fc\u30b8 " + A % (
        "https://balzac.ocnk.net", "https://balzac.ocnk.net"), h


def test_url_with_path_and_query():
    u = "https://eplus.jp/sf/detail/4628310001-P0030001"
    h = linkify("e+ " + u)
    assert h == "e+ " + A % (u, u), h
    u2 = "https://example.com/?a=1&b=2"
    h2 = linkify(u2)
    assert h2 == A % ("https://example.com/?a=1&amp;b=2",
                      "https://example.com/?a=1&amp;b=2"), h2


def test_email_mailto():
    h = linkify("info@evilegend13.com")
    assert h == '<a href="mailto:info@evilegend13.com">info@evilegend13.com</a>', h


def test_trailing_japanese_punctuation_outside():
    h = linkify("\u8a73\u7d30\u306f https://example.com/path\u3002")
    assert h == "\u8a73\u7d30\u306f " + A % (
        "https://example.com/path", "https://example.com/path") + "\u3002", h


def test_fullwidth_paren_outside():
    h = linkify("\uff08https://example.com\uff09")
    assert h == "\uff08" + A % ("https://example.com", "https://example.com") + "\uff09", h


def test_ascii_paren_balance():
    h = linkify("(see https://example.com/page)")
    assert h == "(see " + A % ("https://example.com/page",
                               "https://example.com/page") + ")", h
    u = "https://example.com/a_(b)"
    h2 = linkify(u)
    assert h2 == A % (u, u), h2


def test_trailing_ascii_punctuation():
    h = linkify("go to https://example.com/x, then rest")
    assert h == "go to " + A % ("https://example.com/x",
                                "https://example.com/x") + ", then rest", h


def test_no_markup_injection():
    h = linkify('<script>alert(1)</script> https://example.com/"onclick="evil')
    assert "<script>" not in h, h
    assert "onclick=&quot;" in h, h
    assert A % ("https://example.com/", "https://example.com/") in h, h


def test_plain_text_escaped():
    assert linkify("a & b <c>") == "a &amp; b &lt;c&gt;"
    assert linkify("") == ""
    assert linkify(None) == ""


def test_multiple_links_one_line():
    h = linkify("https://a.example.com \u3068 info@example.jp")
    assert h == (A % ("https://a.example.com", "https://a.example.com")
                 + " \u3068 "
                 + '<a href="mailto:info@example.jp">info@example.jp</a>'), h


if __name__ == "__main__":
    test_plain_url()
    test_url_with_path_and_query()
    test_email_mailto()
    test_trailing_japanese_punctuation_outside()
    test_fullwidth_paren_outside()
    test_ascii_paren_balance()
    test_trailing_ascii_punctuation()
    test_no_markup_injection()
    test_plain_text_escaped()
    test_multiple_links_one_line()
    print("all linkify tests passed")

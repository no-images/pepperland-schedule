#!/usr/bin/env python3
"""Non-guide URLs in the ticket block become pills (user, 2026-12-13).

A reservation-form URL in the calendar location field used to vanish:
split_ticket stripped every URL from the text and find_guide_links
only pills guide-table domains. Now extract_location_links turns a
non-guide location URL into a pill labelled by the word right before
it, and removes that label word from the ticket text.
"""
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location(
    "generate", pathlib.Path(__file__).with_name("generate.py"))
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

fails = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        fails.append(name)


# 1. The reported case: 2026-12-16 天国注射
loc = "3000/3500 チケット予約→ https://forms.gle/abc123 (DRINK代別)"
cleaned, pills = g.extract_location_links(loc)
check("one pill", len(pills) == 1)
check("pill url", pills and pills[0]["url"] == "https://forms.gle/abc123")
check("pill label from preceding word", pills and pills[0]["label"] == "チケット予約")
main, extra = g.split_ticket(cleaned)
check("label word removed from ticket text", "チケット予約" not in main)
check("price kept", main.startswith("3000/3500"))
check("drink note kept", "(DRINK代別)" in main)

# 1b. The real 2026-12-16 field, HTML anchor and all: the DRINK note
#     sits before the label word and must not disqualify it.
loc = ('3000/3500(DRINK代別)  チケット予約→ '
       '<a href="https://forms.gle/q6jX5qxcThHkJdP38 ">'
       '<font color="#0066ff">https://forms.gle/q6jX5qxcThHkJdP38 </a></font>')
cleaned, pills = g.extract_location_links(loc)
check("real field: one pill", len(pills) == 1)
check("real field: label", pills and pills[0]["label"] == "チケット予約")
check("real field: url", pills and pills[0]["url"] == "https://forms.gle/q6jX5qxcThHkJdP38")
main, extra = g.split_ticket(cleaned)
check("real field: text clean", "チケット予約" not in main and "forms.gle" not in main)
check("real field: price+note kept", main == "3000/3500(DRINK代別)")

# 2. No preceding word: fall back to the host name
cleaned, pills = g.extract_location_links("2500 https://example.com/reserve")
check("host fallback label", pills and pills[0]["label"] == "example.com")
main, _ = g.split_ticket(cleaned)
check("bare price kept", main == "2500")

# 3. Guide URLs are NOT link pills (guides handle them) and their
#    preceding text is left alone
loc = "TICKET 4800 (DRINK代別)<br>ぴあ https://t.pia.jp/xyz"
cleaned, pills = g.extract_location_links(loc)
check("guide url not a link pill", pills == [])
check("guide text untouched", "ぴあ" in cleaned)

# 4. Mixed: guide + reservation in one field
loc = "3000/3500<br>https://eplus.jp/aaa<br>チケット予約→ https://forms.gle/bbb"
cleaned, pills = g.extract_location_links(loc)
check("mixed: one link pill", len(pills) == 1 and pills[0]["label"] == "チケット予約")
main, extra = g.split_ticket(cleaned)
check("mixed: price line clean", main == "3000/3500")

# 5. Reservation URL on its own line
loc = "ADV 3000 / DOOR 3500<br>チケット予約→https://reserva.be/xyz"
cleaned, pills = g.extract_location_links(loc)
check("own-line pill", len(pills) == 1 and pills[0]["label"] == "チケット予約")
main, extra = g.split_ticket(cleaned)
check("own-line leaves no extra text", extra == "")

# 6. No URLs at all: unchanged
cleaned, pills = g.extract_location_links("3000/3500 (DRINK代別)")
check("no url: no pills", pills == [])
main, _ = g.split_ticket(cleaned)
check("no url: text unchanged", main == "3000/3500 (DRINK代別)")

print("FAILED:", fails if fails else "none")
raise SystemExit(1 if fails else 0)

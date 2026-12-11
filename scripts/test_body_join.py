#!/usr/bin/env python3
"""Lines ending in ／ join to the next line; other breaks stay."""
import sys
sys.path.insert(0, ".")
import generate as g

# one act per line, trailing slash -> single flowing line
h = g.body_to_html("TILL EWING／\nSHIT BLIZZARD／\nBELCH")
assert h == "TILL EWING／SHIT BLIZZARD／BELCH", h
# last act without slash, then intro paragraph after blank line
h = g.body_to_html("A／\nB\n\n紹介文です")
assert h == "A／B<br>\n<br>\n紹介文です", h
# slash before a blank line does NOT join across the paragraph break
h = g.body_to_html("A／\n\nB")
assert h == "A／<br>\n<br>\nB", h
# no slash -> break kept
h = g.body_to_html("行一\n行二")
assert h == "行一<br>\n行二", h
# category lines: label line keeps its break, members join
h = g.body_to_html("DJ：C／\nD")
assert h == "DJ：C／D", h
print("test_body_join: all OK")

#!/usr/bin/env python3
"""Artist-list runs: lines ending in ／ become .act segments joined by
.act-sep slashes (block per act on PC, packed flow on phones)."""
import sys
sys.path.insert(0, ".")
import generate as g

h = g.body_to_html("TILL EWING／\nSHIT BLIZZARD／\nBELCH")
assert h == ('<span class="act">TILL EWING</span><span class="act-sep">／</span>'
             '<span class="act">SHIT BLIZZARD</span><span class="act-sep">／</span>'
             '<span class="act">BELCH</span>'), h
# run, then blank line, then intro paragraph
h = g.body_to_html("A／\nB\n\n紹介文です")
assert h.startswith('<span class="act">A</span>'), h
assert h.endswith('<br>\n<br>\n紹介文です'), h
# slash before a blank line does NOT start a run
h = g.body_to_html("A／\n\nB")
assert h == "A／<br>\n<br>\nB", h
# no slash -> plain breaks
h = g.body_to_html("行一\n行二")
assert h == "行一<br>\n行二", h
# label glued to the first segment stays in that segment
h = g.body_to_html("DJ：C／\nD")
assert h == ('<span class="act">DJ：C</span><span class="act-sep">／</span>'
             '<span class="act">D</span>'), h
# CSS: block+hidden sep by default, inline+shown on phones
css = open("../site_assets/style.css", encoding="utf-8").read()
assert ".act{display:block}" in css and ".act-sep{display:none}" in css
import re
found = False
for mm in re.finditer(r"@media \(max-width:640px\)\{", css):
    if ".act{display:inline}" in css[mm.start():mm.start()+4000]:
        found = True
assert found, "phone rules for .act must be inside max-width:640px"
print("test_body_join: all OK")

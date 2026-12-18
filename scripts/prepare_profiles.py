#!/usr/bin/env python3
"""Prepare the year-end artist profiles for the schedule site.

Reads the publish set built for the year-end profiles
(~/workspace/yearend2026/profiles/: artists/*.html, img/*.jpg,
index.html, profiles.json) and writes:
  site_assets/profiles/artists/*.html   (as-is; ../img refs stay valid)
  site_assets/profiles/index.html       (as-is)
  site_assets/profiles/img/*.jpg.b64    (base64 text; the GitHub push
                                         path is text-only, generate.py
                                         decodes .b64 back to binary)
  data/profiles.json                    (key/name/date subset the
                                         generator links against)
Run once per profile-set rebuild. Usage:
  python3 scripts/prepare_profiles.py [profiles_dir]
"""
import base64, json, os, shutil, sys

SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser(
    "~/workspace/yearend2026/profiles")
ROOT = os.path.join(os.path.dirname(__file__), "..")
DST = os.path.join(ROOT, "site_assets", "profiles")

os.makedirs(os.path.join(DST, "artists"), exist_ok=True)
os.makedirs(os.path.join(DST, "img"), exist_ok=True)
n = 0
for name in sorted(os.listdir(os.path.join(SRC, "artists"))):
    if name.endswith(".html"):
        shutil.copyfile(os.path.join(SRC, "artists", name),
                        os.path.join(DST, "artists", name))
        n += 1
shutil.copyfile(os.path.join(SRC, "index.html"),
                os.path.join(DST, "index.html"))
m = 0
for name in sorted(os.listdir(os.path.join(SRC, "img"))):
    if name.lower().endswith((".jpg", ".jpeg", ".png")):
        with open(os.path.join(SRC, "img", name), "rb") as f:
            data = base64.b64encode(f.read()).decode("ascii")
        # The connector push path caps a file at ~102KB; split the
        # base64 text into numbered parts (generate.py rejoins them).
        CHUNK = 90000
        parts = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)]
        for idx, part in enumerate(parts):
            with open(os.path.join(DST, "img", name + ".b64.%d" % idx),
                      "w", encoding="ascii") as f:
                f.write(part)
        m += 1
with open(os.path.join(SRC, "profiles.json"), encoding="utf-8") as f:
    profs = json.load(f)
subset = [{"key": p["key"], "name": p["name"], "date": p["date"]}
          for p in profs]
with open(os.path.join(ROOT, "data", "profiles.json"), "w",
          encoding="utf-8") as f:
    json.dump(subset, f, ensure_ascii=False, indent=1)
print("pages:", n, "images:", m, "profiles:", len(subset))

#!/usr/bin/env python3
"""Pool upcoming acts that have no link yet into the ledger for review.

Scans the live calendar (ICS) for the next N days, extracts performer
names from event bodies the same way generate.py segments them, and
cross-checks them against the link table and the artist master:

  A: in the master with region 近県/県外/海外 but no URL registered
  B: in the master but region is blank
  C: not in the master at all

岡山 (local) acts and already-linked acts are skipped. Candidates are
appended to data/upcoming_artists.json with status 精査中 and no URL,
so they can never be linked by accident; the user reviews them, and
confirmed ones graduate to the master spreadsheet.
"""
import datetime as dt
import importlib.util
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
JST = dt.timezone(dt.timedelta(hours=9))

spec = importlib.util.spec_from_file_location("gen", HERE / "generate.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

DENY = re.compile(r"(http|www\.|@|円|。|発売|予約|問合|チケット|前売|当日券|ドリンク|"
                  r"open|start|OPEN|START|開場|開演|入場|料金|お願い|ください|"
                  r"詳細|情報|発売中|好評|中止|延期|振替|追加|決定|開催|開店|参加費|"
                  r"主催|制作|協力|後援)")
ANDMORE = re.compile(r"^(and\s*more|andmore|coming soon)[.…]*$", re.I)
SKIP_NAMES = {"岡山遊会",
              # 2026-12-18 本人の精査で確定した除外（再検出しない）
              "A Tribe Called NoiZ i",  # A Tribe Called NoiZ のミスタイプ・地元
              "キコウジバンド",  # トキコウジバンドの誤字（カレンダー側修正済み）
              "AIR FLAG Inc",  # 制作会社
              "YUMEBANCHI",  # イベンター名
              }
# 対象外（サイトにリンクしないが原簿には保存する組）は再検出しない
_EXCLUDE_PATH = pathlib.Path(__file__).resolve().parent.parent / "data" / "site_link_exclude.json"
if _EXCLUDE_PATH.exists():
    SKIP_NAMES |= {e["name"] for e in json.loads(
        _EXCLUDE_PATH.read_text(encoding="utf-8"))}


def segments_of(body):
    """Yield performer-name candidates from a cleaned body text."""
    lines = body.split("\n")
    out = []
    i, n = 0, len(lines)
    while i < n:
        ln = lines[i]
        if ln.rstrip().endswith("／") and i + 1 < n and lines[i + 1].strip():
            segs = []
            cur = ln
            while cur.rstrip().endswith("／") and i + 1 < n and lines[i + 1].strip():
                segs.append(cur.rstrip()[:-1].strip())
                i += 1
                cur = lines[i]
            segs.append(cur.strip())
            out.extend(segs)
            i += 1
        else:
            if ln.strip():
                out.append(ln.strip())
            i += 1
    names = []
    for seg in out:
        cands = [seg]
        m = re.search(r"[：:]", seg)
        if m:
            cands.append(seg[m.end():].strip())
        for c in cands:
            c = c.strip(" 　/／")
            if c:
                names.append(c)
    return names


def plausible(name):
    if not name or len(name) > 40:
        return False
    if name in SKIP_NAMES:
        return False
    if DENY.search(name) or ANDMORE.match(name):
        return False
    if "！" in name and len(name) > 10:
        return False  # ザ・ブーン等のキャッチコピー行
    if re.fullmatch(r"[\d\s:：/／.\-]+", name):
        return False
    return True


def bare_name(name):
    """Drop a trailing parenthetical (place notes like （東京）) for pooling."""
    return re.sub(r"[（(][^（）()]*[）)]\s*$", "", name).strip()


def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 90
    ics_path = sys.argv[2] if len(sys.argv) > 2 else None
    if ics_path:
        text = pathlib.Path(ics_path).read_text(encoding="utf-8")
    else:
        import urllib.request
        with urllib.request.urlopen(gen.ICS_URL, timeout=60) as r:
            text = r.read().decode("utf-8")
    events = gen.events_from_ics(text)
    today = dt.datetime.now(JST).date()
    until = today + dt.timedelta(days=days)

    links = gen.load_artist_links(REPO / "data" / "artist_links.json")
    master = json.loads((pathlib.Path.home() /
        "workspace/goals/goal-15/hidden_files/artist_search_data.json"
        ).read_text(encoding="utf-8"))
    by_key = {}
    for a in master:
        keys = [a.get("name", "")]
        raw = a.get("variants") or ""
        if isinstance(raw, str):
            keys += [v.strip() for v in raw.split("、") if v.strip()]
        else:
            keys += list(raw)
        for k in keys:
            if k and not k.startswith("※"):
                by_key.setdefault(gen._act_key(k), a)

    found = {}  # key -> candidate dict
    for e in events:
        d = e["open"].date()
        if not (today <= d <= until):
            continue
        body = gen.clean_body_text(e["description"])
        for name in segments_of(body):
            if not plausible(name):
                continue
            name = bare_name(name)
            if not name:
                continue
            key = gen._act_key(name)
            if not key or key in links:
                continue
            a = by_key.get(key)
            if a and a.get("region") == "岡山":
                continue
            if a and (a.get("instagram") or a.get("x") or a.get("website")):
                continue  # URL exists in master (region may be the gap)
            group = ("A" if a and a.get("region") in ("近県", "県外", "海外")
                     else "B" if a else "C")
            cand = found.get(key)
            if cand is None or d < cand["_date"]:
                found[key] = {
                    "name": a.get("name") if a else name,
                    "group": group,
                    "region": (a.get("region") or "") if a else "",
                    "_date": d,
                    "_title": e["title"],
                }
    cands = sorted(found.values(), key=lambda c: (c["_date"], c["name"]))
    print(f"window {today} .. {until}: {len(cands)} unlinked candidates")
    for g in ("A", "B", "C"):
        rows = [c for c in cands if c["group"] == g]
        label = {"A": "原簿にいて地域も分かるがURLなし",
                 "B": "原簿にいるが地域が未入力",
                 "C": "原簿にいない"}[g]
        print(f"\n[{g}] {label}: {len(rows)}組")
        for c in rows:
            print(f"  {c['_date']} {c['name']}（{c['_title'][:28]}）")

    ledger_path = REPO / "data" / "upcoming_artists.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    have = {gen._act_key(e.get("name", "")) for e in ledger}
    added = 0
    for c in cands:
        if gen._act_key(c["name"]) in have:
            continue
        ledger.append({
            "name": c["name"], "variants": [], "region": c["region"],
            "country": "", "date": c["_date"].isoformat(),
            "url": "", "url_kind": "", "intro_draft": "", "materials": "",
            "source": (f"スケジュール自動検出（{dt.datetime.now(JST).date()}、"
                       f"今後{days}日・分類{c['group']}）: {c['_title']}"),
            "status": "精査中",
        })
        added += 1
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
    print(f"\nledger: +{added} candidates (total {len(ledger)})")


if __name__ == "__main__":
    main()

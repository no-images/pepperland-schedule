#!/usr/bin/env python3
"""PEPPERLAND live schedule static site generator.

Reads the PEPPERLAND LIVE SCHEDULE Google Calendar (public iCal feed,
or a local .ics / connector JSON export for testing) and generates a
static site: month pages, per-event detail pages, a cleaned iCal feed
for subscription, and a search index.

Design source of truth: the approved mock (space
"raibusukeziyuru-jia-dezain") and GOAL.md in the pepperland goal.

Data mapping (house rules, confirmed from real calendar data):
  summary            -> event title
  start (DTSTART)    -> OPEN time
  end   (DTEND)      -> START time
  location           -> ticket price text (may include U-25 / student
                        discount notes after a "｜" separator)
  description        -> first <a><img> tag URL = flyer image for THIS
                        event (authoritative when present, so days with
                        2+ shows work). When an event has NO flyer tag,
                        the standard date-based URL
                        (_userdata/ap/<year>ap/<YYYY-MM-DD>.jpg) is
                        built instead, so staff no longer need to paste
                        the long tag for a standard flyer. Either way,
                        if the image file cannot be fetched, the flyer
                        falls back to the 50th anniversary image.
                        Remaining description HTML is the lineup /
                        details free text.
"""
import argparse
import colorsys
import datetime as dt
import hashlib
import html
import io
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

JST = dt.timezone(dt.timedelta(hours=9))
CAL_ID = "runlmo3s6tu3jcd7j16i7eoeao@group.calendar.google.com"
ICS_URL = "https://calendar.google.com/calendar/ical/" + CAL_ID.replace("@", "%40") + "/public/basic.ics"
VENUE = "PEPPERLAND"
VENUE_URL = "http://www.pepperland.net/"
FALLBACK_FLYER = "http://www.pepperland.net/_userdata/ap/2025/pepperland-50th-bw.jpg"

GUIDES = [
    ("eplus.jp", "e+"),
    ("t.pia.jp", "ぴあ"),
    ("pia.jp", "ぴあ"),
    ("l-tike.com", "ローチケ"),
    ("tiget.net", "TIGET"),
    ("peatix.com", "Peatix"),
    ("livepocket.jp", "LivePocket"),
    ("zaiko.io", "ZAIKO"),
]

WEEKDAY_JP = ["月", "火", "水", "木", "金", "土", "日"]
MONTH_EN = ["January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December"]
MONTH_EN_SHORT = ["Jan.", "Feb.", "Mar.", "Apr.", "May", "Jun.",
                  "Jul.", "Aug.", "Sep.", "Oct.", "Nov.", "Dec."]

# Bar colour fallbacks (when the flyer colour cannot be measured)
BAR_WEEKDAY = "#1f2a44"
BAR_SATURDAY = "#155e86"
BAR_SUNDAY = "#a3261f"


# ---------------------------------------------------------------- ICS input

def unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text)


def parse_ics(text):
    """Minimal iCalendar parser: returns list of raw VEVENT dicts."""
    events, cur = [], None
    for line in unfold(text).splitlines():
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if cur is not None:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            key, _, value = line.partition(":")
            key = key.split(";")[0].strip().upper()
            cur.setdefault(key, value)
    return events


def parse_ics_datetime(value, params_line=""):
    value = value.strip()
    try:
        if value.endswith("Z"):
            return dt.datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc).astimezone(JST)
        if "T" in value:
            return dt.datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=JST)
        return dt.datetime.strptime(value, "%Y%m%d").replace(tzinfo=JST)
    except ValueError:
        return None


def ics_unescape(s):
    return (s or "").replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def events_from_ics(text):
    out = []
    for raw in parse_ics(text):
        start = parse_ics_datetime(raw.get("DTSTART", ""))
        end = parse_ics_datetime(raw.get("DTEND", ""))
        if start is None:
            continue
        out.append({
            "uid": raw.get("UID", ""),
            "title": ics_unescape(raw.get("SUMMARY", "")),
            "open": start,
            "start": end or start,
            "location": ics_unescape(raw.get("LOCATION", "")),
            "description": ics_unescape(raw.get("DESCRIPTION", "")),
        })
    return out


def events_from_connector_json(data):
    out = []
    for e in data.get("items", []):
        s, en = e.get("start", {}), e.get("end", {})
        if "dateTime" not in s:
            continue
        out.append({
            "uid": e.get("id", ""),
            "title": e.get("summary", ""),
            "open": dt.datetime.fromisoformat(s["dateTime"]).astimezone(JST),
            "start": dt.datetime.fromisoformat(en["dateTime"]).astimezone(JST) if "dateTime" in en else dt.datetime.fromisoformat(s["dateTime"]).astimezone(JST),
            "location": e.get("location", "") or "",
            "description": e.get("description", "") or "",
        })
    return out


# ------------------------------------------------------- description cleanup

FLYER_BLOCK_RE = re.compile(r"<a\b[^>]*>\s*<img\b[^>]*>\s*</a>", re.I | re.S)
IMG_SRC_RE = re.compile(r"<img\b[^>]*\bsrc=\"([^\"]+)\"", re.I)
URL_RE = re.compile(r"https?://[^\s\"'<>\]]+")


def extract_flyer(desc_html):
    m = IMG_SRC_RE.search(desc_html or "")
    return m.group(1) if m else None


def clean_body_text(desc_html):
    """Remove the flyer tag block and all HTML; return plain text lines."""
    if not desc_html:
        return ""
    s = FLYER_BLOCK_RE.sub("", desc_html)
    s = re.sub(r"<img\b[^>]*>", "", s, flags=re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p\s*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    lines = [ln.strip() for ln in s.split("\n")]
    # collapse 3+ blank lines to one blank line, trim edges
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def find_guide_links(desc_html, location):
    found, seen = [], set()
    for url in URL_RE.findall((desc_html or "") + " " + (location or "")):
        url = url.rstrip(").,")
        host = re.sub(r"^https?://", "", url).split("/")[0].lower()
        for domain, label in GUIDES:
            if host == domain or host.endswith("." + domain):
                if url not in seen:
                    found.append({"url": url, "label": label})
                    seen.add(url)
                break
    return found


def strip_tags_text(s):
    s = re.sub(r"<br\s*/?>", " ", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def split_ticket(location):
    """Split location into (main price, extra notes like U-25 / 学割)."""
    loc = strip_tags_text(location)
    if not loc:
        return "", ""
    if "｜" in loc:
        main, _, extra = loc.partition("｜")
        return main.strip(), extra.strip()
    m = re.search(r"(U-25|学割|学生割引)", loc)
    if m and m.start() > 0:
        return loc[:m.start()].strip(" 、,"), loc[m.start():].strip()
    return loc, ""


# ------------------------------------------------------------- bar colour

def dominant_bar_color(img_bytes):
    """Most common saturated colour in the flyer, darkened for white text."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        im.thumbnail((80, 80))
        q = im.quantize(colors=16)
        palette = q.getpalette()
        counts = sorted(q.getcolors(), reverse=True)
        for count, idx in counts:
            r, g, b = palette[idx * 3:idx * 3 + 3]
            h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
            if s < 0.25 or l < 0.12 or l > 0.9:
                continue
            r2, g2, b2 = colorsys.hls_to_rgb(h, 0.30, max(s, 0.35))
            return "#%02x%02x%02x" % (int(r2 * 255), int(g2 * 255), int(b2 * 255))
    except Exception:
        return None
    return None


def fallback_bar_color(d):
    wd = d.weekday()
    if wd == 6:
        return BAR_SUNDAY
    if wd == 5:
        return BAR_SATURDAY
    return BAR_WEEKDAY


def fetch_bytes(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "pepperland-schedule-generator"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------- event model

def build_events(raw_events):
    events = []
    for e in raw_events:
        flyer = extract_flyer(e["description"])
        if not flyer:
            # No flyer tag in the description: build the standard
            # date-based flyer URL (house file-naming rule).
            d0 = e["open"].date()
            flyer = "http://www.pepperland.net/_userdata/ap/%dap/%s.jpg" % (
                d0.year, d0.strftime("%Y-%m-%d"))
        body = clean_body_text(e["description"])
        main_price, extra = split_ticket(e["location"])
        slug_base = e["open"].strftime("%Y-%m-%d-%H%M")
        events.append({
            **e,
            "flyer": flyer,
            "body": body,
            "ticket_main": main_price,
            "ticket_extra": extra,
            "guides": find_guide_links(e["description"], e["location"]),
            "slug": slug_base,
            "bar": None,
        })
    # de-duplicate slugs (same day, same OPEN time)
    seen = {}
    for e in events:
        if e["slug"] in seen:
            seen[e["slug"]] += 1
            e["slug"] = "%s-%d" % (e["slug"], seen[e["slug"]])
        else:
            seen[e["slug"]] = 1
    events.sort(key=lambda x: (x["open"], x["title"]))
    return events


def fill_bar_colors(events):
    def job(e):
        if e["flyer"]:
            try:
                data = fetch_bytes(e["flyer"])
            except Exception:
                data = None
            if data is None:
                # The flyer file does not actually exist (e.g. not yet
                # uploaded): display the 50th anniversary image instead
                # of a placeholder, like the current site does.
                e["flyer"] = FALLBACK_FLYER
            else:
                c = dominant_bar_color(data)
                if c:
                    return c
        return fallback_bar_color(e["open"].date())
    with ThreadPoolExecutor(max_workers=8) as ex:
        for e, c in zip(events, ex.map(job, events)):
            e["bar"] = c


# ---------------------------------------------------------------- templates

FOOTER_HTML = """<footer class="site-foot">
  <div class="foot-inner">
    <h2 class="foot-h">注意事項</h2>
    <ul class="foot-notes">
      <li>スケジュールに表記されているチケット代にはドリンク代は含まれておりません。</li>
      <li>掲載内容は、都合により変更となる場合があります。あらかじめご了承ください。</li>
      <li>現在、ウェブサイト・電話でのチケット予約は行っておりません。購入方法に関しましては電話でのお問い合わせをお願いします。</li>
    </ul>
    <p class="foot-note-sub">※ライブ・チケット等のお問い合わせは、下記までお願いします。</p>
    <div class="foot-info">
      <h2 class="foot-h">Information お問い合わせ</h2>
      <p>ライブ・イベントの詳細、近隣のパーキングや行き方など、お気軽にお問い合わせください。</p>
      <p>問合せ先　TEL : <a href="tel:0862539758">086-253-9758</a>　｜　Mail : <a href="mailto:info@pepperland.net">info@pepperland.net</a></p>
    </div>
    <p class="foot-copy">© PEPPERLAND All Rights Reserved.</p>
  </div>
</footer>"""

HEADER_TMPL = """<header class="site-head">
  <div class="head-inner">
    <a class="head-logo" href="{venue_url}"><img src="{root}assets/pepperlogo2.png" alt="PEPPERLAND"></a>
    <div class="head-side">
      <a class="sns" href="https://twitter.com/pepperland1974" aria-label="X (Twitter)"><svg viewBox="0 0 24 24" width="19" height="19" fill="currentColor" aria-hidden="true"><path d="M18.9 2H22l-6.8 7.8L23.3 22h-6.3l-4.9-6.4L6.5 22H3.4l7.3-8.3L1 2h6.5l4.4 5.9L18.9 2zm-1.1 18h1.7L7.6 3.9H5.7L17.8 20z"/></svg></a>
      <a class="sns" href="https://www.facebook.com/LivehousePEPPERLAND" aria-label="Facebook"><svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true"><path d="M13.5 22v-8h2.7l.4-3.2h-3.1V8.7c0-.9.3-1.6 1.6-1.6h1.6V4.2c-.3 0-1.3-.1-2.4-.1-2.4 0-4 1.4-4 4.1v2.6H7.5V14h2.8v8h3.2z"/></svg></a>
      <a class="translate-btn" href="https://translate.google.com/translate?sl=ja&amp;tl=en&amp;u={translate_target}" target="_blank" rel="noopener">🌐 EN / English</a>
    </div>
  </div>
</header>"""


def esc(s):
    return html.escape(s or "", quote=True)


def fmt_date(d):
    return '<span class="yr">%d</span>.%02d.%02d' % (d.year, d.month, d.day)


def weekday_class(d):
    if d.weekday() == 6:
        return "sun"
    if d.weekday() == 5:
        return "sat"
    return ""


def ticket_html(e):
    main = esc(e["ticket_main"])
    note = ""
    m = re.search(r"[（(]\s*DRINK代別\s*[）)]", main, re.I)
    if m:
        note = ' <span class="ticket-note">%s</span>' % esc(m.group(0))
        main = esc((main[:m.start()] + main[m.end():]).strip())
    h = '<span class="tk"><span class="lab">TICKET</span> %s%s</span>' % (main, note)
    return h


def card_html(e, root):
    d = e["open"].date()
    flyer = e["flyer"] or FALLBACK_FLYER
    detail_url = "%sevent/%s/" % (root, e["slug"])
    share_text = "%s %s OPEN %s / START %s %s" % (
        d.strftime("%Y.%m.%d"), e["title"],
        e["open"].strftime("%H:%M"), e["start"].strftime("%H:%M"), VENUE)
    x_url = "https://twitter.com/intent/tweet?text=%s&url=%s" % (
        urllib.parse.quote(share_text), urllib.parse.quote(detail_url))
    th_url = "https://www.threads.net/intent/post?text=%s" % urllib.parse.quote(share_text + " " + detail_url)
    gcal = google_cal_url(e)
    parts = []
    parts.append('<article class="card" style="--barc:%s">' % e["bar"])
    parts.append('<div class="bar bar-top"><a href="%s">%s</a></div>' % (detail_url, esc(e["title"])))
    parts.append('<div class="card-body">')
    parts.append(
        '<div class="card-main">'
        '<a class="flyer" href="%s" data-lightbox="%s"><img src="%s" alt="" loading="lazy" onerror="this.parentNode.classList.add(\'noimg\');this.remove()"><span class="noimg-label">フライヤー準備中</span></a>'
        % (detail_url, esc(flyer), esc(flyer)))
    parts.append('<div class="facts">')
    parts.append('<div class="ev-date"><a href="%s">%s</a> <span class="wd %s">%s</span></div>' % (
        detail_url, fmt_date(d), weekday_class(d), WEEKDAY_JP[d.weekday()]))
    parts.append('<div class="times"><span class="lab">OPEN</span> %s <span class="lab">START</span> %s</div>' % (
        e["open"].strftime("%H:%M"), e["start"].strftime("%H:%M")))
    if e["ticket_main"]:
        parts.append(ticket_html(e))
    if e["ticket_extra"]:
        parts.append('<p class="extra-line">%s</p>' % esc(e["ticket_extra"]))
    if e["guides"]:
        pills = "".join('<a class="guide-pill" href="%s" target="_blank" rel="noopener">%s</a>' % (esc(g["url"]), esc(g["label"])) for g in e["guides"])
        parts.append('<div class="guides"><span class="lab">プレイガイド</span> %s</div>' % pills)
    parts.append('</div></div>')  # facts / card-main
    if e["body"]:
        body_html = "<br>\n".join(esc(ln) if ln else "" for ln in e["body"].split("\n"))
        parts.append('<div class="acts-box"><div class="acts-label">ARTIST / 詳細</div><p class="acts-line">%s</p></div>' % body_html)
    parts.append(
        '<div class="share-row">'
        '<a href="%s" target="_blank" rel="noopener">X</a>'
        '<span class="sep">/</span>'
        '<a href="%s" target="_blank" rel="noopener">Threads</a>'
        '<span class="sep">/</span>'
        '<button type="button" class="copy-btn" data-copy="%s">⧉</button>'
        '<span class="sep">/</span>'
        '<a href="%s" target="_blank" rel="noopener">カレンダー追加</a>'
        '</div>' % (x_url, th_url, esc(share_text), gcal))
    parts.append('</div>')  # card-body
    parts.append('<div class="bar bar-bottom"><a href="%s"><img src="%sassets/pepperlogo2.png" alt="PEPPERLAND"></a></div>' % (VENUE_URL, root))
    parts.append('</article>')
    return "\n".join(parts)


def google_cal_url(e):
    fmt = "%Y%m%dT%H%M%S"
    dates = "%s/%s" % (e["open"].strftime(fmt), e["start"].strftime(fmt))
    details = e["body"]
    if e["ticket_main"]:
        details = ("TICKET: " + e["ticket_main"] + (" " + e["ticket_extra"] if e["ticket_extra"] else "") + "\n\n" + details).strip()
    q = urllib.parse.urlencode({
        "action": "TEMPLATE",
        "text": e["title"],
        "dates": dates,
        "ctz": "Asia/Tokyo",
        "details": details,
        "location": VENUE,
    })
    return "https://calendar.google.com/calendar/render?" + q


def event_jsonld(e, page_url):
    data = {
        "@context": "https://schema.org",
        "@type": "MusicEvent",
        "name": e["title"],
        "startDate": e["open"].isoformat(),
        "endDate": e["start"].isoformat(),
        "eventStatus": "https://schema.org/EventScheduled",
        "location": {"@type": "MusicVenue", "name": VENUE, "address": "岡山市北区学南町2-7-4"},
        "url": page_url,
    }
    if e["flyer"]:
        data["image"] = e["flyer"]
    if e["body"]:
        data["description"] = e["body"][:300]
    return data


def month_pager(y, m, months, root, bottom=False):
    prev_m = (y - 1, 12) if m == 1 else (y, m - 1)
    next_m = (y + 1, 1) if m == 12 else (y, m + 1)
    def link(mm, label, cls):
        if mm in months:
            return '<a class="%s" href="%s%04d/%02d/">%s</a>' % (cls, root, mm[0], mm[1], label)
        return '<span class="%s disabled">%s</span>' % (cls, label)
    prev_label = "‹ %s / %d月" % (MONTH_EN_SHORT[prev_m[1] - 1], prev_m[1])
    next_label = "%s / %d月 ›" % (MONTH_EN_SHORT[next_m[1] - 1], next_m[1])
    center = "%d %d月" % (y, m)
    if bottom:
        center = '<a href="#top">↑ トップに戻る</a>'
    return ('<nav class="month-pager">%s<span class="pager-center">%s</span>%s</nav>'
            % (link(prev_m, prev_label, "pager-prev"), center, link(next_m, next_label, "pager-next")))


def month_page(y, m, events, months, root, site_root_url):
    title = "PEPPERLAND LIVE SCHEDULE | %d年%d月" % (y, m)
    cards = "\n".join(card_html(e, root) for e in events)
    if not events:
        cards = '<p class="no-events">この月の公演はまだ登録されていません。</p>'
    jsonld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1,
             "item": event_jsonld(e, "%sevent/%s/" % (site_root_url, e["slug"]))}
            for i, e in enumerate(events)
        ],
    }
    return """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="岡山のライブハウス PEPPERLAND のライブスケジュール（{y}年{m}月）。">
<link rel="stylesheet" href="{root}assets/style.css">
<script type="application/ld+json">{jsonld}</script>
</head>
<body id="top">
{header}
<main class="wrap">
  <div class="month-head">
    <h1 class="month-name">{month_en}</h1>
    {pager_top}
  </div>
  <div class="tools">
    <input id="q" type="search" placeholder="アーティスト名・イベント名で検索" autocomplete="off">
    <p class="tools-note">フライヤーはタップ／クリックで拡大表示されます。</p>
    <p class="tools-count" id="qcount"></p>
    <div id="qresults" class="qresults"></div>
  </div>
  <section class="cards">
{cards}
  </section>
  {pager_bottom}
</main>
{footer}
<div class="lightbox" id="lightbox" hidden><img alt=""></div>
<div class="toast" id="toast" hidden>コピーしました</div>
<script>window.SITE_ROOT = "{root}";</script>
<script src="{root}assets/app.js"></script>
</body>
</html>""".format(
        title=esc(title), y=y, m=m, root=root,
        header=HEADER_TMPL.format(venue_url=VENUE_URL, root=root, translate_target=urllib.parse.quote(site_root_url + "%04d/%02d/" % (y, m))),
        month_en=MONTH_EN[m - 1],
        pager_top=month_pager(y, m, months, root),
        pager_bottom=month_pager(y, m, months, root, bottom=True),
        cards=cards, footer=FOOTER_HTML,
        jsonld=json.dumps(jsonld, ensure_ascii=False))


def detail_page(e, root, site_root_url):
    d = e["open"].date()
    page_url = "%sevent/%s/" % (site_root_url, e["slug"])
    flyer = e["flyer"] or FALLBACK_FLYER
    body_html = "<br>\n".join(esc(ln) if ln else "" for ln in e["body"].split("\n")) if e["body"] else ""
    guides = ""
    if e["guides"]:
        pills = "".join('<a class="guide-pill" href="%s" target="_blank" rel="noopener">%s</a>' % (esc(g["url"]), esc(g["label"])) for g in e["guides"])
        guides = '<div class="guides"><span class="lab">プレイガイド</span> %s</div>' % pills
    extra = '<p class="extra-line">%s</p>' % esc(e["ticket_extra"]) if e["ticket_extra"] else ""
    title = "%s | PEPPERLAND LIVE SCHEDULE" % e["title"]
    return """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta property="og:type" content="website">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{page_url}">
<meta property="og:image" content="{flyer}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{flyer}">
<link rel="stylesheet" href="{root}assets/style.css">
<script type="application/ld+json">{jsonld}</script>
</head>
<body id="top">
{header}
<main class="wrap">
  <article class="card detail" style="--barc:{bar}">
    <div class="bar bar-top">{etitle}</div>
    <div class="card-body">
      <div class="card-main">
        <a class="flyer" href="{flyer}" data-lightbox="{flyer}"><img src="{flyer}" alt="" onerror="this.parentNode.classList.add('noimg');this.remove()"><span class="noimg-label">フライヤー準備中</span></a>
        <div class="facts">
          <div class="ev-date">{date} <span class="wd {wdcls}">{wd}</span></div>
          <div class="times"><span class="lab">OPEN</span> {open} <span class="lab">START</span> {start}</div>
          {ticket}
          {extra}
          {guides}
        </div>
      </div>
      <div class="acts-box"><div class="acts-label">ARTIST / 詳細</div><p class="acts-line">{body}</p></div>
      <p class="detail-actions"><a href="{gcal}" target="_blank" rel="noopener">Googleカレンダーに追加</a> ｜ <a href="event.ics">カレンダーに追加（iCal）</a> ｜ <a href="{month_url}">← {y}年{m}月のスケジュールへ</a></p>
    </div>
    <div class="bar bar-bottom"><a href="{venue_url}"><img src="{root}assets/pepperlogo2.png" alt="PEPPERLAND"></a></div>
  </article>
</main>
{footer}
<div class="lightbox" id="lightbox" hidden><img alt=""></div>
<div class="toast" id="toast" hidden>コピーしました</div>
<script>window.SITE_ROOT = "{root}";</script>
<script src="{root}assets/app.js"></script>
</body>
</html>""".format(
        title=esc(title), desc=esc(e["body"][:120].replace("\n", " ")),
        page_url=page_url, flyer=esc(flyer), root=root,
        header=HEADER_TMPL.format(venue_url=VENUE_URL, root=root, translate_target=urllib.parse.quote(page_url)),
        jsonld=json.dumps(event_jsonld(e, page_url), ensure_ascii=False),
        bar=e["bar"], etitle=esc(e["title"]),
        date=fmt_date(d), wdcls=weekday_class(d), wd=WEEKDAY_JP[d.weekday()],
        open=e["open"].strftime("%H:%M"), start=e["start"].strftime("%H:%M"),
        ticket=ticket_html(e) if e["ticket_main"] else "",
        extra=extra, guides=guides, body=body_html,
        gcal=google_cal_url(e), month_url="%s%04d/%02d/" % (root, d.year, d.month),
        y=d.year, m=d.month, venue_url=VENUE_URL, footer=FOOTER_HTML)


# ---------------------------------------------------------------- clean ICS

def ical_escape(s):
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold_line(line):
    chunks, cur, limit = [], "", 73
    for ch in line:
        n = len(ch.encode("utf-8"))
        if len(cur.encode("utf-8")) + n > limit:
            chunks.append(cur)
            cur, limit = " ", 74  # continuation line: leading space + <=73 bytes
        cur += ch
    chunks.append(cur)
    return "\r\n".join(chunks)


def event_ics(e, stamp):
    desc = e["body"]
    if e["ticket_main"]:
        desc = ("TICKET: " + e["ticket_main"] + (" " + e["ticket_extra"] if e["ticket_extra"] else "") + "\n\n" + desc).strip()
    lines = [
        "BEGIN:VEVENT",
        "UID:%s@pepperland-schedule" % (e["uid"] or e["slug"]),
        "DTSTAMP:%s" % stamp,
        "DTSTART;TZID=Asia/Tokyo:%s" % e["open"].strftime("%Y%m%dT%H%M%S"),
        "DTEND;TZID=Asia/Tokyo:%s" % e["start"].strftime("%Y%m%dT%H%M%S"),
        fold_line("SUMMARY:" + ical_escape(e["title"])),
        fold_line("DESCRIPTION:" + ical_escape(desc)),
        fold_line("LOCATION:" + ical_escape(VENUE)),
        "END:VEVENT",
    ]
    return "\r\n".join(lines)


def feed_ics(events):
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    parts = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//PEPPERLAND//Live Schedule//JA",
             "X-WR-CALNAME:PEPPERLAND LIVE SCHEDULE",
             "BEGIN:VTIMEZONE", "TZID:Asia/Tokyo",
             "BEGIN:STANDARD", "DTSTART:19700101T000000", "TZOFFSETFROM:+0900",
             "TZOFFSETTO:+0900", "TZNAME:JST", "END:STANDARD", "END:VTIMEZONE"]
    parts += [event_ics(e, stamp) for e in events]
    parts.append("END:VCALENDAR")
    return "\r\n".join(parts) + "\r\n"


# --------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    ap.add_argument("--base-url", default="https://no-images.github.io/pepperland-schedule/",
                    help="public base URL of the site (for canonical/OGP/sitemap)")
    ap.add_argument("--ics-url", default=ICS_URL)
    ap.add_argument("--source-ics", help="local .ics file instead of fetching")
    ap.add_argument("--source-json", help="local Google Calendar API JSON (connector export) instead of fetching")
    ap.add_argument("--assets-dir", default=os.path.join(os.path.dirname(__file__), "..", "site_assets"))
    args = ap.parse_args()

    if args.source_json:
        with open(args.source_json, encoding="utf-8") as f:
            raw = events_from_connector_json(json.load(f))
    elif args.source_ics:
        with open(args.source_ics, encoding="utf-8", errors="replace") as f:
            raw = events_from_ics(f.read())
    else:
        req = urllib.request.Request(args.ics_url, headers={"User-Agent": "pepperland-schedule-generator"})
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8", errors="replace")
        if "BEGIN:VCALENDAR" not in text:
            print("ERROR: fetched content is not iCalendar data; aborting without touching output.", file=sys.stderr)
            return 1
        raw = events_from_ics(text)

    if not raw:
        print("ERROR: no events parsed; aborting without touching output.", file=sys.stderr)
        return 1

    events = build_events(raw)
    fill_bar_colors(events)
    base = args.base_url
    if not base.endswith("/"):
        base += "/"

    months = {}
    for e in events:
        months.setdefault((e["open"].year, e["open"].month), []).append(e)
    month_keys = set(months.keys())

    out = args.out
    os.makedirs(out, exist_ok=True)

    # assets
    assets_out = os.path.join(out, "assets")
    os.makedirs(assets_out, exist_ok=True)
    for name in os.listdir(args.assets_dir):
        src = os.path.join(args.assets_dir, name)
        if not os.path.isfile(src):
            continue
        if name.endswith(".b64"):
            # Binary assets are kept in the repo as base64 text (the GitHub
            # connector push path is text-only); decode them back to binary.
            import base64
            with open(src, "r", encoding="ascii") as fsrc:
                data = base64.b64decode(fsrc.read())
            with open(os.path.join(assets_out, name[:-4]), "wb") as fdst:
                fdst.write(data)
        else:
            with open(src, "rb") as fsrc, open(os.path.join(assets_out, name), "wb") as fdst:
                fdst.write(fsrc.read())

    # month pages
    for (y, m), evs in sorted(months.items()):
        d = os.path.join(out, "%04d" % y, "%02d" % m)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(month_page(y, m, evs, month_keys, "../../", base))

    # top page = current month (JST), else nearest month with events
    today = dt.datetime.now(JST).date()
    cur = (today.year, today.month)
    if cur not in month_keys:
        future = [k for k in sorted(month_keys) if k >= cur]
        cur = future[0] if future else sorted(month_keys)[-1]
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(month_page(cur[0], cur[1], months.get(cur, []), month_keys, "", base))

    # detail pages + per-event ics
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for e in events:
        d = os.path.join(out, "event", e["slug"])
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(detail_page(e, "../../", base))
        single = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0",
                              "PRODID:-//PEPPERLAND//Live Schedule//JA",
                              event_ics(e, stamp), "END:VCALENDAR"]) + "\r\n"
        with open(os.path.join(d, "event.ics"), "w", encoding="utf-8", newline="") as f:
            f.write(single)

    # cleaned subscription feed
    with open(os.path.join(out, "feed.ics"), "w", encoding="utf-8", newline="") as f:
        f.write(feed_ics(events))

    # search index
    index = [{
        "title": e["title"],
        "date": e["open"].strftime("%Y-%m-%d"),
        "label": "%s %s" % (e["open"].strftime("%Y.%m.%d"), e["title"]),
        "url": "event/%s/" % e["slug"],
        "text": (e["title"] + " " + e["body"]).replace("\n", " "),
    } for e in events]
    with open(os.path.join(out, "search.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False)

    # sitemap + robots
    urls = [base] + ["%s%04d/%02d/" % (base, y, m) for (y, m) in sorted(month_keys)] + \
           ["%sevent/%s/" % (base, e["slug"]) for e in events]
    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sm += ["<url><loc>%s</loc></url>" % html.escape(u) for u in urls]
    sm.append("</urlset>")
    with open(os.path.join(out, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write("\n".join(sm))
    with open(os.path.join(out, "robots.txt"), "w", encoding="utf-8") as f:
        f.write("User-agent: *\nAllow: /\nSitemap: %ssitemap.xml\n" % base)

    print("generated: %d events, %d months -> %s" % (len(events), len(month_keys), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())

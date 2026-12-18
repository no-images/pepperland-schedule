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
                        Google Calendar cannot express "time TBD",
                        so staff park undecided shows at sentinel
                        times: start 11:11 with end 11:11 / 11:12 /
                        11:41 (the app auto-picks +30 min). If either
                        the OPEN or the START time is one of these
                        sentinels, the page shows "OPEN 未定 /
                        START 未定" instead of the digits.
                        The Windows calendar app cannot save an
                        event whose start equals its end, so a show
                        that really starts when it opens is entered
                        with the end shifted by one minute (e.g.
                        20:00 / 20:01). On display, a minute of 01
                        is therefore shown as 00, on both sides.
  location           -> ticket price text (may include U-25 / student
                        discount notes after a "｜" separator)
  description        -> flyer image for THIS event, resolved in this
                        priority order:
                        (1) first <a><img> tag URL in the description
                            (authoritative when present, so days with
                            2+ shows work);
                        (2) a bare flyer filename marker in the body
                            text matching \\d{4}-\\d{2}-\\d{2}(-\\d+)?.jpe?g
                            (e.g. "2026-12-13-2.jpg"), resolved under
                            _userdata/ap/<year>ap/ -- so for a second
                            show on the same day, staff only need to
                            write the filename, not the full HTML tag.
                            The adopted marker is removed from the
                            displayed body text;
                        (3) the standard date-based URL
                            (_userdata/ap/<year>ap/<YYYY-MM-DD>.jpg),
                            built automatically.
                        Either way, if the image file cannot be
                        fetched, the flyer falls back to the 50th
                        anniversary image. Remaining description HTML
                        is the lineup / details free text.

Recurrence: the public iCal feed does NOT expand recurring events --
a master VEVENT carries an RRULE and stands for every occurrence.
Google Calendar (and the connector path, which asks for
singleEvents) expands them, so events_from_ics expands RRULEs
itself, honouring UNTIL / COUNT / EXDATE and RECURRENCE-ID
overrides. Without this, monthly meetings such as Okayama Yukai
silently vanish from their month pages.
"""
import argparse
import base64
import colorsys
import datetime as dt
import hashlib
import html
import io
import json
import os
import re
import sys
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor

JST = dt.timezone(dt.timedelta(hours=9))
# ------------------------------------------------------------------
# SITE BASE URL -- the single place to change at production launch.
# Every absolute URL in the generated site (canonical, OGP, sitemap,
# feed.ics event URLs) is built from this one value. To move the
# site from the github.io test address to the production domain,
# change this constant to "https://schedule.pepperland.net/"
# (or set the PEPPERLAND_BASE_URL environment variable, or pass
# --base-url) and regenerate. Nothing else needs editing.
DEFAULT_BASE_URL = "https://no-images.github.io/pepperland-schedule/"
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
            # Keep the raw line (property name + parameters) as well:
            # the recurrence machinery needs every EXDATE line and the
            # RECURRENCE-ID of override instances, which the flattened
            # name-only dict below cannot represent.
            cur.setdefault("_lines", []).append((key.strip(), value))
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


def _raw_lines(raw, name):
    """All values of a property in a raw VEVENT, parameters stripped.

    parse_ics keeps only the first value per property name, so
    repeated properties (EXDATE) and parameterised ones
    (RECURRENCE-ID;TZID=...) are read from the raw line list.
    """
    out = []
    for key, value in raw.get("_lines", []):
        if key.split(";")[0].strip().upper() == name:
            out.append(value)
    return out


# ------------------------------------------------------------- recurrence
# The public iCal feed does not expand recurring events: a master
# VEVENT with an RRULE stands for all of its occurrences. Expand them
# here so the ICS path produces the same event list as Google
# Calendar / the connector path (singleEvents). Supported: FREQ
# DAILY / WEEKLY / MONTHLY / YEARLY with INTERVAL, COUNT, UNTIL,
# BYDAY (incl. ordinal forms like -1SA), BYMONTHDAY and BYMONTH --
# covering the patterns this calendar actually uses (monthly last
# Saturday / last Wednesday) plus the common general ones. EXDATE
# exclusions and RECURRENCE-ID override instances are honoured.

MAX_OCCURRENCES = 5000   # per master event; far above any real series
MAX_PERIODS = 20000      # iteration guard for the expansion loops

_WEEKDAY_CODES = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_BYDAY_TOKEN_RE = re.compile(r"^([+-]?\d{1,2})?([A-Z]{2})$")


def parse_rrule(value):
    rule = {}
    for part in (value or "").split(";"):
        if "=" in part:
            k, _, v = part.partition("=")
            rule[k.strip().upper()] = v.strip()
    return rule


def _parse_byday(value):
    out = []
    for tok in (value or "").split(","):
        m = _BYDAY_TOKEN_RE.match(tok.strip().upper())
        if m and m.group(2) in _WEEKDAY_CODES:
            ordinal = int(m.group(1)) if m.group(1) else None
            out.append((ordinal, _WEEKDAY_CODES[m.group(2)]))
    return out


def _parse_int_list(value):
    out = []
    for tok in (value or "").split(","):
        try:
            out.append(int(tok))
        except ValueError:
            pass
    return out


def _month_candidate_days(year, month, start, byday, bymonthday):
    """Sorted day-of-month numbers in (year, month) the rule selects."""
    import calendar as _cal
    ndays = _cal.monthrange(year, month)[1]
    days = set()
    for d in bymonthday:
        day = d if d > 0 else ndays + d + 1
        if 1 <= day <= ndays:
            days.add(day)
    for ordinal, wd in byday:
        matches = [d for d in range(1, ndays + 1)
                   if dt.date(year, month, d).weekday() == wd]
        if ordinal is None:
            days.update(matches)
        elif 0 < ordinal <= len(matches):
            days.add(matches[ordinal - 1])
        elif ordinal < 0 and -ordinal <= len(matches):
            days.add(matches[ordinal])
    if not byday and not bymonthday and start.day <= ndays:
        days.add(start.day)
    return sorted(days)


def expand_rrule(start, rule, horizon):
    """Occurrence start datetimes for an RRULE, chronological.

    COUNT counts rule-generated instances (before EXDATE removal, per
    RFC 5545) and UNTIL is inclusive; both stop generation, as does
    `horizon` (the end of the site's target period) and a hard cap,
    so an open-ended rule cannot run away.
    """
    freq = rule.get("FREQ", "").upper()
    try:
        interval = max(1, int(rule.get("INTERVAL", "1")))
    except ValueError:
        interval = 1
    count_limit = None
    if rule.get("COUNT"):
        try:
            count_limit = int(rule["COUNT"])
        except ValueError:
            count_limit = None
    until = parse_ics_datetime(rule["UNTIL"]) if rule.get("UNTIL") else None
    byday = _parse_byday(rule["BYDAY"]) if rule.get("BYDAY") else []
    bymonthday = _parse_int_list(rule["BYMONTHDAY"]) if rule.get("BYMONTHDAY") else []
    bymonth = _parse_int_list(rule["BYMONTH"]) if rule.get("BYMONTH") else []

    hard_stop = horizon
    if until is not None and until < hard_stop:
        hard_stop = until

    occurrences = []

    def offer(cand):
        """Record one candidate; False means generation is finished."""
        if cand < start:
            return True  # before the first instance: skip, keep going
        if until is not None and cand > until:
            return False
        if cand > horizon:
            return False
        occurrences.append(cand)
        return (len(occurrences) < MAX_OCCURRENCES
                and (count_limit is None or len(occurrences) < count_limit))

    def done():
        return (len(occurrences) >= MAX_OCCURRENCES
                or (count_limit is not None and len(occurrences) >= count_limit))

    tod = start.timetz()

    def at(day):
        return dt.datetime.combine(day, tod)

    if freq == "DAILY":
        weekdays = {wd for _, wd in byday} if byday else None
        step = 0
        while not done() and step <= MAX_PERIODS:
            cand = start + dt.timedelta(days=interval * step)
            step += 1
            if cand > hard_stop and step > 1:
                break
            if bymonth and cand.month not in bymonth:
                continue
            if weekdays is not None and cand.weekday() not in weekdays:
                continue
            if bymonthday and cand.day not in bymonthday:
                continue
            if not offer(cand):
                break
    elif freq == "WEEKLY":
        weekdays = sorted({wd for _, wd in byday}) or [start.weekday()]
        monday = start.date() - dt.timedelta(days=start.weekday())
        step = 0
        while not done() and step <= MAX_PERIODS:
            week = monday + dt.timedelta(weeks=interval * step)
            step += 1
            if at(week) > hard_stop and step > 1:
                break
            for wd in weekdays:
                if not offer(at(week + dt.timedelta(days=wd))):
                    return occurrences
    elif freq == "MONTHLY":
        base = start.year * 12 + (start.month - 1)
        step = 0
        while not done() and step <= MAX_PERIODS:
            y, m0 = divmod(base + interval * step, 12)
            step += 1
            if at(dt.date(y, m0 + 1, 1)) > hard_stop and step > 1:
                break
            if bymonth and (m0 + 1) not in bymonth:
                continue
            for d in _month_candidate_days(y, m0 + 1, start, byday, bymonthday):
                if not offer(at(dt.date(y, m0 + 1, d))):
                    return occurrences
    elif freq == "YEARLY":
        months = sorted(bymonth) or [start.month]
        step = 0
        while not done() and step <= MAX_PERIODS:
            y = start.year + interval * step
            step += 1
            if at(dt.date(y, months[0], 1)) > hard_stop and step > 1:
                break
            for m in months:
                for d in _month_candidate_days(y, m, start, byday, bymonthday):
                    if not offer(at(dt.date(y, m, d))):
                        return occurrences
    else:
        occurrences = [start] if start <= hard_stop else []

    # DTSTART is always the first instance of the series, even if it
    # does not itself match the rule (RFC 5545); the rules in this
    # calendar always match, so this is only a safety net.
    if (start not in occurrences and start <= hard_stop
            and (count_limit is None or len(occurrences) < count_limit)):
        occurrences.insert(0, start)
    return occurrences


def events_from_ics(text):
    raws = parse_ics(text)
    parsed = []
    for raw in raws:
        start = parse_ics_datetime(raw.get("DTSTART", ""))
        if start is None:
            continue
        end = parse_ics_datetime(raw.get("DTEND", "")) or start
        parsed.append((raw, start, end))
    if not parsed:
        return []

    # Expansion horizon: the end of the month containing the latest
    # event in the feed. Every month page the site builds gets its
    # recurring instances, and open-ended rules stop there.
    import calendar as _cal
    latest = max(s for _, s, _ in parsed)
    horizon = dt.datetime(latest.year, latest.month,
                          _cal.monthrange(latest.year, latest.month)[1],
                          23, 59, 59, tzinfo=JST)

    # RECURRENCE-ID instances are hand-edited occurrences of a
    # recurring series: the generated occurrence at that moment is
    # suppressed and the override VEVENT takes its place.
    masters = {}
    suppressed = set()
    for raw, start, end in parsed:
        uid = raw.get("UID", "")
        if uid and raw.get("RRULE"):
            masters[uid] = (start, end)
        for value in _raw_lines(raw, "RECURRENCE-ID"):
            rid = parse_ics_datetime(value)
            if rid is not None:
                suppressed.add((uid, rid))

    out = []

    def emit(raw, start, end, uid_suffix=""):
        out.append({
            "uid": raw.get("UID", "") + uid_suffix,
            "title": ics_unescape(raw.get("SUMMARY", "")),
            "open": start,
            "start": end,
            "location": ics_unescape(raw.get("LOCATION", "")),
            "description": ics_unescape(raw.get("DESCRIPTION", "")),
        })

    for raw, start, end in parsed:
        uid = raw.get("UID", "")
        if _raw_lines(raw, "RECURRENCE-ID"):
            if raw.get("STATUS", "").strip().upper() == "CANCELLED":
                continue  # this occurrence was cancelled outright
            if not raw.get("DTEND") and uid in masters:
                # No end of its own: keep the master event's duration.
                end = start + (masters[uid][1] - masters[uid][0])
            emit(raw, start, end)
            continue
        if not raw.get("RRULE"):
            emit(raw, start, end)
            continue
        rule = parse_rrule(raw["RRULE"])
        exdates = set()
        for value in _raw_lines(raw, "EXDATE"):
            for piece in value.split(","):
                ex = parse_ics_datetime(piece)
                if ex is not None:
                    exdates.add(ex)
        duration = end - start
        for occ in expand_rrule(start, rule, horizon):
            if occ in exdates or (uid, occ) in suppressed:
                continue
            # Instances share the master's UID in the source feed;
            # suffix the occurrence so the generated feed.ics keeps
            # a unique UID per event.
            emit(raw, occ, occ + duration,
                 uid_suffix="_" + occ.strftime("%Y%m%dT%H%M%S"))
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
# Bare flyer filename written in the body text, e.g. "2026-12-13-2.jpg"
# (the "-2" suffix marks the second show of the day). The year folder is
# taken from the filename itself.
FLYER_MARKER_RE = re.compile(r"\d{4}-\d{2}-\d{2}(-\d+)?\.jpe?g", re.I)


def flyer_url_for_filename(filename):
    year = filename[:4]
    return "http://www.pepperland.net/_userdata/ap/%sap/%s" % (year, filename)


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


def _is_guide_url(url):
    host = re.sub(r"^https?://", "", url).split("/")[0].lower()
    return any(host == d or host.endswith("." + d) for d, _ in GUIDES)


_LABEL_TAIL_RE = re.compile(
    r"([ぁ-んァ-ヶ一-龥A-Za-z][ぁ-んァ-ヶ一-龥A-Za-zー・]*)[→▶≫>：:]?\s*$")


def _label_from_chunk(chunk):
    """(label, chunk_without_label) for the text right before a URL.

    The label is the trailing word run of the chunk (the チケット予約
    in '3000/3500 チケット予約→ '); the run stops at digits and price
    symbols, so a bare price yields no label. A run that is itself the
    (DRINK代別) note is not a label -- but a DRINK note earlier in the
    same chunk does not disqualify a real label after it (the actual
    2026-12-16 field is '3000/3500(DRINK代別)  チケット予約→ URL').
    """
    m = _LABEL_TAIL_RE.search(chunk)
    if not m:
        return None, chunk
    label = m.group(1)
    if not 2 <= len(label) <= 12:
        return None, chunk
    if "DRINK" in label.upper() or "代別" in label:
        return None, chunk
    return label, chunk[:m.start(1)]


def extract_location_links(location):
    """Split non-guide URLs out of the ticket block into pills.

    Returns (cleaned_location, pills). Guide URLs keep the existing
    behaviour (find_guide_links pills them; split_ticket strips them
    from the text). A non-guide URL in the location field -- typically
    a reservation form -- used to vanish entirely (user report,
    2026-12-13); it now becomes a pill whose label is the word right
    before it in the field (チケット予約→ URL), falling back to the
    host name, and the label word is removed from the ticket text so
    no dangling 'チケット予約→' remains.
    """
    pills, seen = [], set()
    out_lines = []
    for chunk in re.split(r"<br\s*/?>|\r?\n|\\n", location or "", flags=re.I):
        text = html.unescape(re.sub(r"<[^>]+>", "", chunk))
        rebuilt, pos = "", 0
        for m in URL_RE.finditer(text):
            url = m.group(0).rstrip(").,")
            seg = text[pos:m.start()]
            if _is_guide_url(url):
                rebuilt += seg
            else:
                label, seg = _label_from_chunk(seg)
                if url not in seen:
                    seen.add(url)
                    if not label:
                        label = re.sub(r"^https?://", "", url).split("/")[0].lower()
                        if label.startswith("www."):
                            label = label[4:]
                    pills.append({"url": url, "label": label})
                rebuilt += seg
            pos = m.end()
        rebuilt += text[pos:]
        out_lines.append(rebuilt)
    return "\n".join(out_lines), pills


# ------------------------------------------------------- artist links
# Acts from outside Okayama (近県・県外・海外) with a confirmed
# official link in the artist-search master get their name linked on
# the schedule (user decisions, 2026-12-18). The data file is built
# by scripts/build_artist_links.py; a missing file simply means no
# name links. Matching is deliberately conservative -- a wrong-band
# link is worse than none -- so ambiguous keys are dropped.
ARTIST_LINKS = {}

# Year-end artist profile pages (site_assets/profiles/), keyed by
# act key -> profile key. The profiles were built for the year-end
# shows, but the user wants the names linked wherever they appear in
# the schedule (any date), so the mapping is name-only; ambiguous
# names (two profiles sharing a key) are dropped. Built by
# scripts/prepare_profiles.py; a missing file means no profile links.
PROFILE_LINKS = {}


def load_profiles(path):
    try:
        with open(path, encoding="utf-8") as f:
            entries = json.load(f)
    except Exception:
        return {}
    out, ambiguous = {}, set()
    for e in entries:
        k = _act_key(e.get("name", ""))
        if not k or not e.get("key"):
            continue
        if k in ambiguous:
            continue
        if k in out and out[k] != e["key"]:
            del out[k]
            ambiguous.add(k)
        else:
            out[k] = e["key"]
    return out


def _act_key(s):
    s = re.sub(r"[（(][^（）()]*[）)]\s*$", "", (s or "").strip())
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", "", s).lower()


def load_artist_links(path):
    try:
        with open(path, encoding="utf-8") as f:
            entries = json.load(f)
    except Exception:
        return {}
    urls, ambiguous = {}, set()
    for e in entries:
        url = e.get("url") or ""
        if not url:
            continue
        for name in [e.get("name", "")] + list(e.get("variants") or []):
            k = _act_key(name)
            if not k or k in ambiguous:
                continue
            if k in urls and urls[k] != url:
                del urls[k]
                ambiguous.add(k)
            else:
                urls[k] = url
    return urls


def act_link_for(seg):
    """(prefix, name, url) if this lineup segment is a linked act.

    Tries the whole segment, then the part after a label colon
    (DJ：name); the lookup key also drops a trailing parenthetical
    (脱線ジョン(長崎)), while the display text keeps it.
    """
    if not ARTIST_LINKS:
        return None
    cands = [("", seg)]
    m = re.search(r"[：:]", seg)
    if m:
        cands.append((seg[:m.end()], seg[m.end():]))
    for prefix, name in cands:
        name = name.strip()
        if not name:
            continue
        url = ARTIST_LINKS.get(_act_key(name))
        if url:
            return prefix, name, url
    return None


def profile_link_for(seg, ev_date):
    """(prefix, name, profile_key) if this segment is an act with a
    profile page on ev_date. Same candidate logic as act_link_for."""
    if not PROFILE_LINKS:
        return None
    cands = [("", seg)]
    m = re.search(r"[：:]", seg)
    if m:
        cands.append((seg[:m.end()], seg[m.end():]))
    for prefix, name in cands:
        name = name.strip()
        if not name:
            continue
        key = PROFILE_LINKS.get(_act_key(name))
        if key:
            return prefix, name, key, ""
        # Combined billing ("DISSIPATED + MENTAL TORTURE"): link the
        # profiled head act and leave the rest of the segment as text.
        m = re.match(r"^(.*?)\s*[+＋]\s*(.+)$", name)
        if m:
            key = PROFILE_LINKS.get(_act_key(m.group(1)))
            if key:
                return prefix, m.group(1), key, " + " + m.group(2)
    return None


def act_html(seg, root="", ev_date=None):
    hit = profile_link_for(seg, ev_date)
    if hit:
        prefix, name, key, suffix = hit
        return '%s<a class="act-link prof-link" href="%sprofiles/artists/%s.html">%s</a>%s' % (
            esc(prefix), esc(root), esc(key), esc(name), esc(suffix))
    hit = act_link_for(seg)
    if not hit:
        return linkify_line(seg)
    prefix, name, url = hit
    return '%s<a class="act-link" href="%s" target="_blank" rel="noopener">%s</a>' % (
        esc(prefix), esc(url), esc(name))


def line_act_html(ln, root="", ev_date=None):
    """Link a standalone body line that is exactly one linked act.

    One-off shows (overseas acts especially) often list acts one per
    line without the trailing-／ convention, so those lines never
    become .act segments. A whole-line exact key match is still
    conservative enough to link: prose lines do not equal an act
    name. Long lines and lines containing a URL are left alone.
    """
    s = ln.strip()
    if not s or len(s) > 40 or "http" in s:
        return None
    if not act_link_for(s) and not profile_link_for(s, ev_date):
        return None
    return act_html(s, root, ev_date)


def strip_tags_text(s):
    s = re.sub(r"<br\s*/?>", " ", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def _split_ticket_line(loc):
    """Legacy single-line split: (price, trailing U-25 / 学割-style note)."""
    if "｜" in loc:
        main, _, extra = loc.partition("｜")
        return main.strip(), extra.strip()
    m = re.search(r"(U-25|学割|学生割引)", loc)
    if m and m.start() > 0:
        return loc[:m.start()].strip(" 、,"), loc[m.start():].strip()
    return loc, ""


def split_ticket(location):
    """Split the calendar location field into (main price, extra notes).

    The location field is the ticket block, in two shapes:
    - Multi-line (lines separated by <br>, real newlines or literal
      "\\n" sequences, as Google Calendar returns them): the first
      line is the price itself, shown as written (parenthetical notes
      like (DRINK代別) stay in place); URLs are dropped from the text
      (they are carried by the play-guide pills instead); the
      remaining lines are extra notes, kept in input order and joined
      with "\\n" so they render one per line under the price.
    - Single line (legacy): the price with any U-25 / 学割-style note
      split off, as before.
    """
    raw = location or ""
    lines = []
    for chunk in re.split(r"<br\s*/?>|\r?\n|\\n", raw, flags=re.I):
        text = html.unescape(re.sub(r"<[^>]+>", "", chunk)).strip()
        if text:
            lines.append(text)
    if not lines:
        return "", ""
    if len(lines) == 1:
        line = re.sub(r"\s{2,}", " ", URL_RE.sub("", lines[0])).strip(" 　")
        if not line:
            return "", ""
        return _split_ticket_line(line)
    cleaned = []
    for ln in lines:
        ln = re.sub(r"\s{2,}", " ", URL_RE.sub("", ln)).strip(" 　/・|")
        if ln:
            cleaned.append(ln)
    if not cleaned:
        return "", ""
    main, first_extra = _split_ticket_line(cleaned[0])
    rest = ([first_extra] if first_extra else []) + cleaned[1:]
    return main, "\n".join(rest)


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
        desc = e["description"]
        flyer = extract_flyer(desc)
        desc_for_body = desc
        if not flyer:
            # No flyer tag: a bare filename marker in the body text
            # (e.g. "2026-12-13-2.jpg" for the second show of a day)
            # names this event's flyer file under _userdata/ap/<year>ap/.
            m = FLYER_MARKER_RE.search(desc or "")
            if m:
                flyer = flyer_url_for_filename(m.group(0))
                # The marker is staff notation, not display text:
                # remove it from the body shown on the page.
                desc_for_body = desc.replace(m.group(0), "")
        if not flyer:
            # Neither tag nor marker: build the standard date-based
            # flyer URL (house file-naming rule).
            d0 = e["open"].date()
            flyer = "http://www.pepperland.net/_userdata/ap/%dap/%s.jpg" % (
                d0.year, d0.strftime("%Y-%m-%d"))
        body = clean_body_text(desc_for_body)
        cleaned_loc, link_pills = extract_location_links(e["location"])
        main_price, extra = split_ticket(cleaned_loc)
        slug_base = e["open"].strftime("%Y-%m-%d-%H%M")
        events.append({
            **e,
            "flyer": flyer,
            "body": body,
            "ticket_main": main_price,
            "ticket_extra": extra,
            "guides": find_guide_links(e["description"], e["location"]),
            "links": link_pills,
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


def fetch_flyer_bytes(events):
    """Fetch each event's flyer image once (cached per URL).

    If the resolved flyer file does not actually exist (e.g. not yet
    uploaded), the event falls back to the 50th anniversary image,
    like the current site does. The fetched bytes are kept on
    e["_img"] for the bar-colour measurement and the local copy.
    """
    cache = {}

    def get(url):
        if url not in cache:
            try:
                cache[url] = fetch_bytes(url)
            except Exception:
                cache[url] = None
        return cache[url]

    def job(e):
        data = get(e["flyer"]) if e["flyer"] else None
        if data is None and e["flyer"] != FALLBACK_FLYER:
            e["flyer"] = FALLBACK_FLYER
            data = get(FALLBACK_FLYER)
        e["_img"] = data

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(job, events))


def fill_bar_colors(events):
    for e in events:
        c = dominant_bar_color(e["_img"]) if e.get("_img") else None
        e["bar"] = c or fallback_bar_color(e["open"].date())


# ------------------------------------------------- local flyer copies
# pepperland.net is http-only, while the new site is https: browsers
# block the flyer images as mixed content. So at generation time each
# flyer is fetched, re-compressed as JPEG (long edge capped, quality
# tuned -- roughly halves the average file size) and stored on the new
# site itself. The GitHub connector push path is text-only, so the
# copy is an SVG file wrapping the JPEG as a data URI: browsers render
# it in <img> exactly like a photo, and it travels through the text
# push. Social crawlers do not render SVG og:images, so og:image keeps
# pointing at the original flyer URL (crawlers fetch it server-side,
# where mixed-content rules do not apply).

FLYER_MAX_EDGE = 1000
FLYER_JPEG_QUALITY = 80


def compress_flyer(img_bytes):
    """Re-encode as a smaller JPEG. Returns (jpeg_bytes, w, h) or None."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(img_bytes))
        im.load()
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        im.thumbnail((FLYER_MAX_EDGE, FLYER_MAX_EDGE))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=FLYER_JPEG_QUALITY, optimize=True)
        return buf.getvalue(), im.size[0], im.size[1]
    except Exception:
        return None


def prepare_flyer_copies(events, out_dir):
    """Write a local copy of every event's flyer under assets/flyers/.

    Copies are deduplicated by source URL. Sets e["flyer_copy"] to the
    site-root-relative path ("assets/flyers/<hash>.svg"), or None when
    no copy could be produced (templates then use the remote URL).
    """
    flyer_dir = os.path.join(out_dir, "assets", "flyers")
    os.makedirs(flyer_dir, exist_ok=True)
    by_url = {}
    for e in events:
        url = e["flyer"]
        if url not in by_url:
            name = None
            size = None
            data = e.get("_img")
            if data:
                packed = compress_flyer(data)
                if packed:
                    jpeg, w, h = packed
                    fname = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12] + ".svg"
                    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                           'viewBox="0 0 %d %d"><image width="%d" height="%d" '
                           'href="data:image/jpeg;base64,%s"/></svg>'
                           % (w, h, w, h, w, h, base64.b64encode(jpeg).decode("ascii")))
                    with open(os.path.join(flyer_dir, fname), "w", encoding="ascii") as f:
                        f.write(svg)
                    name = "assets/flyers/" + fname
                    # The copy keeps the source aspect ratio (long edge
                    # capped only), so its size drives the card layout
                    # choice (wide vs tall) in flyer_layout().
                    size = (w, h)
            by_url[url] = (name, size)
        e["flyer_copy"], e["flyer_size"] = by_url[url]


# ---------------------------------------------------------------- templates

FOOTER_HTML = """<footer class="site-foot">
  <div class="foot-inner">
    <h2 class="foot-h">注意事項</h2>
    <ul class="foot-notes">
      <li>スケジュールに表記されているチケット代にはドリンク代は含まれておりません。<span class="foot-note-inline">※入場時のドリンク代は現在は600円になります</span></li>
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
    <a class="head-logo" href="{venue_url}"><img src="{root}assets/pepperlogo2.svg" alt="PEPPERLAND"></a>
    <div class="head-side">
      <a class="sns" href="https://twitter.com/pepperland1974" aria-label="X (Twitter)"><svg viewBox="0 0 24 24" width="19" height="19" fill="currentColor" aria-hidden="true"><path d="M18.9 2H22l-6.8 7.8L23.3 22h-6.3l-4.9-6.4L6.5 22H3.4l7.3-8.3L1 2h6.5l4.4 5.9L18.9 2zm-1.1 18h1.7L7.6 3.9H5.7L17.8 20z"/></svg></a>
      <a class="sns" href="https://www.facebook.com/LivehousePEPPERLAND" aria-label="Facebook"><svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true"><path d="M13.5 22v-8h2.7l.4-3.2h-3.1V8.7c0-.9.3-1.6 1.6-1.6h1.6V4.2c-.3 0-1.3-.1-2.4-.1-2.4 0-4 1.4-4 4.1v2.6H7.5V14h2.8v8h3.2z"/></svg></a>
      <a class="translate-btn" href="https://translate.google.com/translate?sl=ja&amp;tl=en&amp;u={translate_target}" target="_blank" rel="noopener">🌐 EN / English</a>
    </div>
  </div>
</header>"""


# Sentinel clock times meaning "time TBD" (see the header docstring):
# staff set OPEN to 11:11 for undecided shows; the end then stays
# 11:11, becomes 11:12, or is auto-picked as 11:41 (+30 minutes).
TBD_TIMES = {(11, 11), (11, 12), (11, 41)}


def is_tbd_time(d):
    return (d.hour, d.minute) in TBD_TIMES


def fmt_clock(d):
    """Clock text for display.

    A minute of 01 is a data-entry artefact (the Windows calendar
    app cannot save start == end, so the end is shifted by one
    minute); it is shown as 00. Every other minute is shown as-is.
    """
    return "%02d:%02d" % (d.hour, 0 if d.minute == 1 else d.minute)


def open_start_text(e):
    """(OPEN, START) display strings for an event.

    If either time is a TBD sentinel, both render as 未定 and the
    sentinel digits never reach the page.
    """
    if is_tbd_time(e["open"]) or is_tbd_time(e["start"]):
        return "未定", "未定"
    return fmt_clock(e["open"]), fmt_clock(e["start"])


def esc(s):
    return html.escape(s or "", quote=True)


# Body-text linkification. The body is already plain text (tags were
# stripped upstream). Tokens are split out of the RAW text and every
# piece is escaped separately, so calendar text can never inject
# markup into the page. URLs are matched as ASCII runs, so Japanese
# sentence characters right after a URL stay outside the link.
LINK_TOKEN_RE = re.compile(
    r"https?://[\x21-\x7e]+"
    r"|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def _trim_link_token(tok):
    """Cut a matched token back to the actual link.

    Stops at quote/bracket characters (they belong to the sentence)
    and drops trailing punctuation; a closing parenthesis is dropped
    only when it has no opening partner inside the token.
    """
    cut = len(tok)
    for ch in "\"'<>":
        i = tok.find(ch)
        if i != -1:
            cut = min(cut, i)
    tok = tok[:cut]
    while tok and tok[-1] in ".,;:!?":
        tok = tok[:-1]
    while tok.endswith(")") and tok.count(")") > tok.count("("):
        tok = tok[:-1]
    return tok


def linkify_line(text):
    """Escape one body line, turning URLs / mail addresses into links."""
    text = text or ""
    out, pos = [], 0
    for m in LINK_TOKEN_RE.finditer(text):
        tok = _trim_link_token(m.group(0))
        if not tok:
            continue
        out.append(esc(text[pos:m.start()]))
        if tok.startswith(("http://", "https://")):
            out.append('<a href="%s" target="_blank" rel="noopener">%s</a>'
                       % (esc(tok), esc(tok)))
        else:
            out.append('<a href="mailto:%s">%s</a>' % (esc(tok), esc(tok)))
        pos = m.start() + len(tok)
    out.append(esc(text[pos:]))
    return "".join(out)


def fmt_date(d):
    return '<span class="yr">%d</span>.%02d.%02d' % (d.year, d.month, d.day)


def weekday_class(d):
    if d.weekday() == 6:
        return "sun"
    if d.weekday() == 5:
        return "sat"
    return ""


_DRINK_NOTE_RE = re.compile(r"[（(]\s*DRINK代別\s*[）)]", re.I)
# Characters a price pattern may consist of: digits, currency marks,
# range/slash punctuation, ASCII letters (SOLD OUT / Under23 / U22 /
# +1d style parts) and price punctuation.  The segment words 前売/当日
# and the (DRINK代別) note are stripped before the check.  Anything
# else -- kanji/kana prose -- makes the line a sentence, not a price.
_PRICE_CHARS_RE = re.compile(
    r"^[\s0-9０-９A-Za-z¥￥円/／〜~～\-−－,，.．+＋!！・]*$")


def is_price_main(main):
    """True when the ticket main line is a price pattern, i.e. built
    only from price parts (amounts, ¥/円, / or 〜 ranges, 前売/当日
    segments, the (DRINK代別) note).  Free prose -- e.g. the Okayama
    Yukai's 参加費は無料（レジュメなどのコピー代の実費はいただいて
    おります） -- returns False: it must render as a normal wrapping
    sentence, because as one nowrap unit it is wider than the column
    and overflows the card."""
    t = _DRINK_NOTE_RE.sub("", main or "")
    t = t.replace("前売", "").replace("当日", "")
    if not t.strip():
        return True  # the (DRINK代別) note alone: keep the unit form
    return bool(_PRICE_CHARS_RE.match(t))


def ticket_html(e):
    """TICKET line with wrap-safe units: each whitespace-separated price
    token is a nowrap .unit, and the (DRINK代別) note is glued to the
    last price token inside one unit, so a narrow (phone) column can
    only break BETWEEN units -- never inside a price, and the note can
    neither split mid-word nor be orphaned away from its price.

    A main line that is not a price pattern at all (see is_price_main)
    is a sentence: it is rendered as flowing text with no nowrap units
    so it wraps inside the column; the (DRINK代別) note, when present,
    is still styled and kept in one piece at the end."""
    main = e["ticket_main"]
    note = ""
    m = _DRINK_NOTE_RE.search(main)
    if m:
        note = m.group(0)
        main = (main[:m.start()] + main[m.end():]).strip()
    if not is_price_main(e["ticket_main"]):
        text = esc(main)
        if note:
            note_html = '<span class="ticket-note">%s</span>' % esc(note)
            text = ("%s %s" % (text, note_html)) if text else note_html
        return ('<span class="tk"><span class="lab">TICKET</span> '
                '<span class="ticket-text">%s</span></span>' % text)
    tokens = [t for t in re.split(r"\s+", main.strip()) if t]
    # Spaceless price runs (real data: "前売¥1400当日¥1900") are split
    # further at price-segment boundaries so each segment is a unit of
    # its own and no single nowrap unit can exceed the column width.
    segments = []
    for t in tokens:
        segments.extend(
            p for p in re.split(r"(?=当日)|(?=前売)", t) if p)
    units = ['<span class="unit">%s</span>' % esc(t) for t in segments]
    if note:
        note_html = '<span class="ticket-note">%s</span>' % esc(note)
        if units:
            units[-1] = ('<span class="unit">%s %s</span>'
                         % (esc(segments[-1]), note_html))
        else:
            units = ['<span class="unit">%s</span>' % note_html]
    return ('<span class="tk"><span class="lab">TICKET</span> %s</span>'
            % " ".join(units))


def extra_html(e):
    """Extra ticket notes (U-25 / presale lines), one <p> per line."""
    if not e["ticket_extra"]:
        return ""
    return "".join('<p class="extra-line">%s</p>' % esc(ln)
                   for ln in e["ticket_extra"].split("\n"))


def display_flyer(e, root):
    """URL for the on-page <img>: the local https copy when available."""
    if e.get("flyer_copy"):
        return root + e["flyer_copy"]
    return e["flyer"] or FALLBACK_FLYER


def flyer_layout(e):
    """Card layout chosen from the flyer's aspect ratio.

    'wide'   -- landscape flyer (w > h): full-width flyer on top,
                date / OPEN-START-TICKET on single lines below (A layout).
    'tall'   -- portrait or square flyer: flyer at ~48% width on the
                left, date / OPEN / START / TICKET stacked right (P2).
    'legacy' -- no usable flyer (the 50th placeholder, or dimensions
                unknown): the classic small-flyer layout.
    """
    if e.get("flyer") == FALLBACK_FLYER:
        return "legacy"
    size = e.get("flyer_size")
    if not size:
        return "legacy"
    w, h = size
    if not w or not h:
        return "legacy"
    return "wide" if w > h else "tall"


def flyer_anchor(e, root, href, layout):
    """The flyer <a> (lightbox source) with the layout variant class."""
    flyer = display_flyer(e, root)
    cls = "flyer"
    if layout == "wide":
        cls += " flyer-wide"
    elif layout == "tall":
        cls += " flyer-tall"
    if e.get("flyer") == FALLBACK_FLYER:
        # placeholder: square "sticker" look, no blurred backdrop
        cls += " flyer-ph"
    return (
        '<a class="%s" href="%s" data-lightbox="%s">'
        '<img class="flyer-bg" src="%s" alt="" aria-hidden="true" loading="lazy" onerror="this.remove()">'
        '<img class="flyer-main" src="%s" alt="" loading="lazy" onerror="this.parentNode.classList.add(\'noimg\');this.remove()">'
        '<span class="noimg-label">フライヤー準備中</span></a>'
        % (cls, esc(href), esc(flyer), esc(flyer), esc(flyer)))


def facts_inner(e, date_html, layout):
    """The .facts contents (date row + times + ticket + extras + guides),
    arranged per layout. date_html is the prebuilt .ev-date div (linked
    on cards, plain on detail pages)."""
    open_txt, start_txt = open_start_text(e)
    # OPEN+time and START+time are nowrap units: on narrow screens the
    # line may only break between units, never between a label and its
    # time (see .unit in style.css).
    open_unit = ('<span class="unit"><span class="lab">OPEN</span> %s</span>'
                 % open_txt)
    start_unit = ('<span class="unit"><span class="lab">START</span> %s</span>'
                  % start_txt)
    parts = [date_html]
    if layout == "wide":
        line = '<div class="os-line">%s %s' % (open_unit, start_unit)
        if e["ticket_main"]:
            line += " " + ticket_html(e)
        parts.append(line + "</div>")
    elif layout == "tall":
        parts.append('<div class="time-row">%s</div>' % open_unit)
        parts.append('<div class="time-row">%s</div>' % start_unit)
        if e["ticket_main"]:
            parts.append(ticket_html(e))
    else:
        parts.append('<div class="times">%s %s</div>' % (open_unit, start_unit))
        if e["ticket_main"]:
            parts.append(ticket_html(e))
    if e["ticket_extra"]:
        parts.append(extra_html(e))
    all_pills = e["guides"] + e.get("links", [])
    if all_pills:
        pills = "".join('<a class="guide-pill" href="%s" target="_blank" rel="noopener">%s</a>' % (esc(g["url"]), esc(g["label"])) for g in all_pills)
        caption = '<span class="lab">プレイガイド</span> ' if e["guides"] else ""
        parts.append('<div class="guides">%s%s</div>' % (caption, pills))
    return "".join(parts)


def body_to_html(body, root="", ev_date=None):
    """Body text -> HTML.

    A run of lines each ending with the full-width slash "／" (the
    last line of the run needs none) is one artist list: staff write
    one act per line with a trailing ／ (user convention, 2026-12-11).
    The run renders as .act segments joined by .act-sep slashes --
    on wide screens each act takes its own line and the slashes are
    hidden; on phones the acts pack into flowing lines with the
    slashes visible (see style.css). Lines outside a run, and blank
    lines, keep their <br> breaks."""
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
            out.append('<span class="act-sep">／</span>'.join(
                '<span class="act">%s</span>' % act_html(s, root, ev_date) for s in segs))
            i += 1
        else:
            hit = None
            if ev_date and "／" in ln and "http" not in ln:
                # Single-line act list (the year-end calendar format):
                # names joined by ／ on one line. Link each segment
                # that has a profile page for this date.
                segs = [s.strip() for s in ln.split("／")]
                hits = sum(1 for s in segs if profile_link_for(s, ev_date))
                if len(segs) >= 2 and (hits >= 2 or (
                        hits >= 1 and all(len(s) <= 40 for s in segs))):
                    hit = "／".join(act_html(s, root, ev_date) for s in segs)
            if hit is None and ln.strip():
                hit = line_act_html(ln, root, ev_date)
            out.append(hit if hit is not None else (linkify_line(ln) if ln else ""))
            i += 1
        if i < n:
            out.append("<br>\n")
    return "".join(out)


def card_html(e, root):
    d = e["open"].date()
    flyer = display_flyer(e, root)
    detail_url = "%sevent/%s/" % (root, e["slug"])
    open_txt, start_txt = open_start_text(e)
    share_text = "%s %s OPEN %s / START %s %s" % (
        d.strftime("%Y.%m.%d"), e["title"], open_txt, start_txt, VENUE)
    x_url = "https://twitter.com/intent/tweet?text=%s&url=%s" % (
        urllib.parse.quote(share_text), urllib.parse.quote(detail_url))
    th_url = "https://www.threads.net/intent/post?text=%s" % urllib.parse.quote(share_text + " " + detail_url)
    gcal = google_cal_url(e)
    layout = flyer_layout(e)
    main_cls = "card-main layout-" + layout
    date_html = ('<div class="ev-date"><span class="unit"><a href="%s">%s</a> '
                 '<span class="wd %s">%s</span></span></div>') % (
        detail_url, fmt_date(d), weekday_class(d), WEEKDAY_JP[d.weekday()])
    parts = []
    parts.append('<article class="card" data-date="%s" style="--barc:%s">' % (d.isoformat(), e["bar"]))
    parts.append('<div class="bar bar-top"><a href="%s">%s</a></div>' % (detail_url, esc(e["title"])))
    parts.append('<div class="card-body">')
    parts.append('<div class="%s">' % main_cls)
    parts.append(flyer_anchor(e, root, detail_url, layout))
    parts.append('<div class="facts facts-%s">' % layout)
    parts.append(facts_inner(e, date_html, layout))
    parts.append('</div>')  # facts
    acts = ""
    if e["body"]:
        body_html = body_to_html(e["body"], root, d.isoformat())
        acts = '<div class="acts-box"><div class="acts-label">ARTIST / 詳細</div><p class="acts-line">%s</p></div>' % body_html
    if layout in ("tall", "legacy"):
        # wrap layout: the body flows beside the floated flyer and
        # continues full width below it (PC); see style.css
        parts.append(acts)
        parts.append('</div>')  # card-main
    else:
        parts.append('</div>')  # card-main
        if acts:
            parts.append(acts)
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
    parts.append('<div class="bar bar-bottom"><a href="%s"><img src="%sassets/pepperlogo2.svg" alt="PEPPERLAND"></a></div>' % (VENUE_URL, root))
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


def month_page(y, m, events, months, root, site_root_url, is_top=False):
    title = "岡山のライブハウス PEPPERLAND ライブスケジュール（%d年%d月）" % (y, m)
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
<meta name="description" content="岡山のライブハウス PEPPERLAND のライブスケジュール（{y}年{m}月）。出演者・OPEN/START・チケット情報を掲載しています。">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="website">
<meta property="og:title" content="{title}">
<meta property="og:description" content="岡山のライブハウス PEPPERLAND のライブスケジュール（{y}年{m}月）。出演者・OPEN/START・チケット情報を掲載しています。">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{og_image}">
<meta name="twitter:card" content="summary">
<link rel="stylesheet" href="{root}assets/style.css">
<script type="application/ld+json">{jsonld}</script>
</head>
<body id="top">
{header}
<main class="wrap">
  <div class="month-head">
    <h1 class="month-name">{month_en}<span class="sr-only"> ― 岡山のライブハウス PEPPERLAND ライブスケジュール（{y}年{m}月）</span></h1>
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
<script>window.SITE_ROOT = "{root}";{autoscroll}</script>
<script src="{root}assets/app.js"></script>
</body>
</html>""".format(
        title=esc(title), y=y, m=m, root=root,
        autoscroll="window.AUTO_SCROLL_TODAY = true;" if is_top else "",
        canonical=esc("%s%04d/%02d/" % (site_root_url, y, m)),
        og_image=esc(site_root_url + "assets/pepperlogo2.svg"),
        header=HEADER_TMPL.format(venue_url=VENUE_URL, root=root, translate_target=urllib.parse.quote(site_root_url + "%04d/%02d/" % (y, m))),
        month_en=MONTH_EN[m - 1],
        pager_top=month_pager(y, m, months, root),
        pager_bottom=month_pager(y, m, months, root, bottom=True),
        cards=cards, footer=FOOTER_HTML,
        jsonld=json.dumps(jsonld, ensure_ascii=False))


def detail_title(e):
    """SEO title: '{event}｜岡山 PEPPERLAND {date} ライブ'."""
    d = e["open"].date()
    name = e["title"].strip()
    if not name:
        for ln in e["body"].split("\n"):
            if ln.strip():
                name = ln.strip()
                break
    return "%s｜岡山 PEPPERLAND %d年%d月%d日（%s） ライブ" % (
        name, d.year, d.month, d.day, WEEKDAY_JP[d.weekday()])


def detail_description(e):
    """Auto-generated meta description for an event detail page."""
    d = e["open"].date()
    parts = ["%d年%d月%d日（%s）、岡山のライブハウス PEPPERLANDで開催。"
             % (d.year, d.month, d.day, WEEKDAY_JP[d.weekday()])]
    for ln in e["body"].split("\n"):
        if ln.strip():
            parts.append("出演：%s。" % ln.strip()[:90])
            break
    open_txt, start_txt = open_start_text(e)
    parts.append("OPEN %s / START %s。" % (open_txt, start_txt))
    if e["ticket_main"]:
        t = "チケット %s" % e["ticket_main"]
        if e["ticket_extra"]:
            t += "（%s）" % e["ticket_extra"].replace("\n", " ")
        parts.append(t + "。")
    return "".join(parts)


def detail_page(e, root, site_root_url):
    d = e["open"].date()
    page_url = "%sevent/%s/" % (site_root_url, e["slug"])
    flyer = e["flyer"] or FALLBACK_FLYER
    flyer_disp = display_flyer(e, root)
    body_html = body_to_html(e["body"], root, d.isoformat()) if e["body"] else ""
    title = detail_title(e)
    layout = flyer_layout(e)
    main_cls = "card-main layout-" + layout
    date_html = ('<div class="ev-date"><span class="unit">%s '
                 '<span class="wd %s">%s</span></span></div>') % (
        fmt_date(d), weekday_class(d), WEEKDAY_JP[d.weekday()])
    acts_box = ""
    if body_html:
        acts_box = ('<div class="acts-box"><div class="acts-label">ARTIST / 詳細</div>'
                    '<p class="acts-line">%s</p></div>' % body_html)
    acts_inside = acts_box if layout in ("tall", "legacy") else ""
    acts_outside = "" if layout in ("tall", "legacy") else acts_box
    card_main = (
        '<div class="%s">%s<div class="facts facts-%s">%s</div>%s</div>'
        % (main_cls, flyer_anchor(e, root, flyer_disp, layout),
           layout, facts_inner(e, date_html, layout), acts_inside))
    return """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{page_url}">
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
    <div class="bar bar-top"><h1>{etitle}</h1></div>
    <div class="card-body">
      {card_main}
      {acts_outside}
      <p class="detail-actions"><a href="{gcal}" target="_blank" rel="noopener">Googleカレンダーに追加</a> ｜ <a href="event.ics">カレンダーに追加（iCal）</a> ｜ <a href="{month_url}">← {y}年{m}月のスケジュールへ</a></p>
    </div>
    <div class="bar bar-bottom"><a href="{venue_url}"><img src="{root}assets/pepperlogo2.svg" alt="PEPPERLAND"></a></div>
  </article>
</main>
{footer}
<div class="lightbox" id="lightbox" hidden><img alt=""></div>
<div class="toast" id="toast" hidden>コピーしました</div>
<script>window.SITE_ROOT = "{root}";</script>
<script src="{root}assets/app.js"></script>
</body>
</html>""".format(
        title=esc(title), desc=esc(detail_description(e)),
        page_url=page_url, flyer=esc(flyer), root=root,
        header=HEADER_TMPL.format(venue_url=VENUE_URL, root=root, translate_target=urllib.parse.quote(page_url)),
        jsonld=json.dumps(event_jsonld(e, page_url), ensure_ascii=False),
        bar=e["bar"], etitle=esc(e["title"]),
        card_main=card_main, body=body_html, acts_outside=acts_outside,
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


def event_ics(e, stamp, page_url=None):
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
    ]
    if page_url:
        lines.append("URL:" + page_url)
    lines.append("END:VEVENT")
    return "\r\n".join(lines)


def feed_ics(events, base):
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    parts = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//PEPPERLAND//Live Schedule//JA",
             "X-WR-CALNAME:PEPPERLAND LIVE SCHEDULE",
             "BEGIN:VTIMEZONE", "TZID:Asia/Tokyo",
             "BEGIN:STANDARD", "DTSTART:19700101T000000", "TZOFFSETFROM:+0900",
             "TZOFFSETTO:+0900", "TZNAME:JST", "END:STANDARD", "END:VTIMEZONE"]
    parts += [event_ics(e, stamp, "%sevent/%s/" % (base, e["slug"])) for e in events]
    parts.append("END:VCALENDAR")
    return "\r\n".join(parts) + "\r\n"


# --------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    ap.add_argument("--base-url",
                    default=os.environ.get("PEPPERLAND_BASE_URL") or DEFAULT_BASE_URL,
                    help="public base URL of the site (canonical/OGP/sitemap/feed); "
                         "defaults to DEFAULT_BASE_URL or $PEPPERLAND_BASE_URL")
    ap.add_argument("--ics-url", default=ICS_URL)
    ap.add_argument("--source-ics", help="local .ics file instead of fetching")
    ap.add_argument("--source-json", help="local Google Calendar API JSON (connector export) instead of fetching")
    ap.add_argument("--assets-dir", default=os.path.join(os.path.dirname(__file__), "..", "site_assets"))
    ap.add_argument("--artist-links", default=os.path.join(os.path.dirname(__file__), "..", "data", "artist_links.json"),
                    help="JSON of linkable non-Okayama acts (built by build_artist_links.py); missing file = no name links")
    ap.add_argument("--profiles", default=os.path.join(os.path.dirname(__file__), "..", "data", "profiles.json"),
                    help="JSON of year-end artist profiles (built by prepare_profiles.py); missing file = no profile links")
    args = ap.parse_args()

    global ARTIST_LINKS, PROFILE_LINKS
    ARTIST_LINKS = load_artist_links(args.artist_links)
    PROFILE_LINKS = load_profiles(args.profiles)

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
    fetch_flyer_bytes(events)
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

    # Year-end profile pages (site_assets/profiles/** -> out/profiles/**),
    # with the same .b64 convention for the binary photos.
    prof_src = os.path.join(args.assets_dir, "profiles")
    if os.path.isdir(prof_src):
        import base64 as _b64
        for dirpath, _dirs, files in os.walk(prof_src):
            rel = os.path.relpath(dirpath, prof_src)
            dst_dir = os.path.join(out, "profiles") if rel == "." else os.path.join(out, "profiles", rel)
            os.makedirs(dst_dir, exist_ok=True)
            b64_parts = {}
            for name in files:
                m = re.match(r"^(.*\.b64)\.(\d+)$", name)
                if m:
                    b64_parts.setdefault(m.group(1), []).append(
                        (int(m.group(2)), os.path.join(dirpath, name)))
            joined = {os.path.basename(p) for grp in b64_parts.values()
                      for _i, p in grp}
            for base, grp in b64_parts.items():
                data = ""
                for _i, path in sorted(grp):
                    with open(path, "r", encoding="ascii") as fsrc:
                        data += fsrc.read()
                with open(os.path.join(dst_dir, base[:-4]), "wb") as fdst:
                    fdst.write(_b64.b64decode(data))
            for name in files:
                if name in joined:
                    continue
                src = os.path.join(dirpath, name)
                if name.endswith(".b64"):
                    with open(src, "r", encoding="ascii") as fsrc:
                        data = _b64.b64decode(fsrc.read())
                    with open(os.path.join(dst_dir, name[:-4]), "wb") as fdst:
                        fdst.write(data)
                else:
                    with open(src, "rb") as fsrc, open(os.path.join(dst_dir, name), "wb") as fdst:
                        fdst.write(fsrc.read())

    # The logo is referenced as an SVG wrapper (same technique as the
    # flyer copies): the connector push path is text-only and cannot
    # carry the binary PNG, while browsers render the wrapper as-is.
    logo_png = os.path.join(assets_out, "pepperlogo2.png")
    if os.path.exists(logo_png):
        with open(logo_png, "rb") as f:
            png = f.read()
        try:
            from PIL import Image
            w, h = Image.open(io.BytesIO(png)).size
        except Exception:
            w, h = 600, 120
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
               'viewBox="0 0 %d %d"><image width="%d" height="%d" '
               'href="data:image/png;base64,%s"/></svg>'
               % (w, h, w, h, w, h, base64.b64encode(png).decode("ascii")))
        with open(os.path.join(assets_out, "pepperlogo2.svg"), "w", encoding="ascii") as f:
            f.write(svg)

    # local flyer copies (https delivery, avoids mixed-content blocks)
    prepare_flyer_copies(events, out)
    sizes = [len(e["_img"]) for e in events if e.get("_img")]
    copies = {e["flyer_copy"] for e in events if e.get("flyer_copy")}
    if sizes:
        print("flyers: %d fetched (avg %d KB), %d local copies"
              % (len(sizes), sum(sizes) // len(sizes) // 1024, len(copies)))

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
        f.write(month_page(cur[0], cur[1], months.get(cur, []), month_keys, "", base, is_top=True))

    # detail pages + per-event ics
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for e in events:
        d = os.path.join(out, "event", e["slug"])
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(detail_page(e, "../../", base))
        single = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0",
                              "PRODID:-//PEPPERLAND//Live Schedule//JA",
                              event_ics(e, stamp, "%sevent/%s/" % (base, e["slug"])),
                              "END:VCALENDAR"]) + "\r\n"
        with open(os.path.join(d, "event.ics"), "w", encoding="utf-8", newline="") as f:
            f.write(single)

    # cleaned subscription feed
    with open(os.path.join(out, "feed.ics"), "w", encoding="utf-8", newline="") as f:
        f.write(feed_ics(events, base))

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

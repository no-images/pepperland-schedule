#!/usr/bin/env python3
"""Unit tests for RRULE expansion in generate.py (events_from_ics).

The public iCal feed does not expand recurring events, so
events_from_ics must expand RRULE masters itself, honouring UNTIL /
COUNT / EXDATE and RECURRENCE-ID overrides. The patterns below are
the ones this calendar actually uses (monthly last Saturday /
last Wednesday, one open-ended series with a hand-moved instance),
plus weekly / same-day-monthly / COUNT coverage.

Note on horizons: expansion stops at the end of the month of the
latest event in the feed (the site's target period), so tests that
need a long series include a far-future standalone event.

Run: python3 test_recurrence.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate  # noqa: E402


def vevent(uid, dtstart, summary="テスト", rrule=None, dtend=None, extra=""):
    lines = ["BEGIN:VEVENT", "UID:" + uid,
             "DTSTART;TZID=Asia/Tokyo:" + dtstart]
    if dtend:
        lines.append("DTEND;TZID=Asia/Tokyo:" + dtend)
    if rrule:
        lines.append("RRULE:" + rrule)
    if extra:
        lines.append(extra)
    lines.append("SUMMARY:" + summary)
    lines.append("END:VEVENT")
    return "\r\n".join(lines)


def cal(*events):
    return "BEGIN:VCALENDAR\r\n" + "\r\n".join(events) + "\r\nEND:VCALENDAR\r\n"


def dates(events, title="テスト"):
    return sorted(e["open"].strftime("%Y-%m-%d")
                  for e in events if e["title"] == title)


def test_monthly_last_saturday_with_until():
    # Real series shape: Okayama Yukai 2022, monthly last Saturday,
    # UNTIL in UTC. The 2022-09-24 23:00 JST occurrence falls after
    # UNTIL (2022-09-24T01:59Z) and must not appear.
    text = cal(
        vevent("m1", "20220129T230000", dtend="20220129T230000",
               rrule="FREQ=MONTHLY;UNTIL=20220924T015900Z;INTERVAL=1;BYDAY=-1SA"),
        vevent("far", "20230615T190000", summary="遠未来"),
    )
    evs = generate.events_from_ics(text)
    assert dates(evs) == ["2022-01-29", "2022-02-26", "2022-03-26",
                          "2022-04-30", "2022-05-28", "2022-06-25",
                          "2022-07-30", "2022-08-27"], dates(evs)


def test_monthly_last_wednesday():
    text = cal(
        vevent("m2", "20200930T233000", dtend="20200930T233000",
               rrule="FREQ=MONTHLY;UNTIL=20201125T142959Z;BYDAY=-1WE"),
        vevent("far", "20230615T190000", summary="遠未来"),
    )
    evs = generate.events_from_ics(text)
    # Last Wednesdays: 2020-09-30, 10-28, 11-25 (23:30 JST = 14:30Z,
    # after UNTIL 14:29:59Z, so November is excluded per RFC 5545).
    assert dates(evs) == ["2020-09-30", "2020-10-28"], dates(evs)


def test_open_ended_monthly_reaches_december():
    # The live Okayama Yukai series: no UNTIL/COUNT. Expansion runs
    # to the end of the latest month in the feed (here: Dec 2026 via
    # the standalone event), so 2026-12-26 (last Saturday) appears.
    text = cal(
        vevent("yukai", "20261031T233000", summary="【岡山遊会】",
               dtend="20261031T233000", rrule="FREQ=MONTHLY;BYDAY=-1SA"),
        vevent("solo", "20261205T183000", summary="単発"),
    )
    evs = generate.events_from_ics(text)
    got = dates(evs, "【岡山遊会】")
    assert got == ["2026-10-31", "2026-11-28", "2026-12-26"], got


def test_recurrence_id_override_moves_instance():
    # The real override: the 2026-11-28 instance was moved to 11-21.
    override = "\r\n".join([
        "BEGIN:VEVENT", "UID:yukai",
        "RECURRENCE-ID;TZID=Asia/Tokyo:20261128T233000",
        "DTSTART;TZID=Asia/Tokyo:20261121T233000",
        "SUMMARY:【岡山遊会】", "END:VEVENT",
    ])
    text = cal(
        vevent("yukai", "20261031T233000", summary="【岡山遊会】",
               dtend="20261031T233000", rrule="FREQ=MONTHLY;BYDAY=-1SA"),
        override,
        vevent("solo", "20261205T183000", summary="単発"),
    )
    evs = generate.events_from_ics(text)
    got = dates(evs, "【岡山遊会】")
    assert got == ["2026-10-31", "2026-11-21", "2026-12-26"], got


def test_exdate_removes_instance():
    text = cal(
        vevent("w1", "20270104T190000", dtend="20270104T203000",
               rrule="FREQ=WEEKLY;COUNT=4",
               extra="EXDATE;TZID=Asia/Tokyo:20270118T190000"),
        vevent("far", "20270615T190000", summary="遠未来"),
    )
    evs = generate.events_from_ics(text)
    # COUNT generates Jan 4/11/18/25; EXDATE removes Jan 18.
    assert dates(evs) == ["2027-01-04", "2027-01-11", "2027-01-25"], dates(evs)


def test_weekly_byday_count():
    text = cal(
        vevent("w2", "20270104T190000", dtend="20270104T203000",
               rrule="FREQ=WEEKLY;BYDAY=MO,WE;COUNT=4"),
        vevent("far", "20270615T190000", summary="遠未来"),
    )
    evs = generate.events_from_ics(text)
    assert dates(evs) == ["2027-01-04", "2027-01-06",
                          "2027-01-11", "2027-01-13"], dates(evs)


def test_monthly_same_day_count():
    text = cal(
        vevent("m3", "20270115T200000", dtend="20270115T213000",
               rrule="FREQ=MONTHLY;COUNT=3"),
        vevent("far", "20270615T190000", summary="遠未来"),
    )
    evs = generate.events_from_ics(text)
    assert dates(evs) == ["2027-01-15", "2027-02-15", "2027-03-15"], dates(evs)


def test_instance_duration_and_unique_uids():
    text = cal(
        vevent("m4", "20270115T200000", dtend="20270115T213000",
               rrule="FREQ=MONTHLY;COUNT=2"),
        vevent("far", "20270615T190000", summary="遠未来"),
    )
    evs = [e for e in generate.events_from_ics(text) if e["title"] == "テスト"]
    assert len(evs) == 2
    for e in evs:
        assert (e["start"] - e["open"]).total_seconds() == 90 * 60, e
    assert evs[0]["uid"] != evs[1]["uid"]


def test_non_recurring_passthrough():
    text = cal(vevent("one", "20270115T200000", dtend="20270115T213000"))
    evs = generate.events_from_ics(text)
    assert len(evs) == 1 and evs[0]["uid"] == "one", evs


if __name__ == "__main__":
    test_monthly_last_saturday_with_until()
    test_monthly_last_wednesday()
    test_open_ended_monthly_reaches_december()
    test_recurrence_id_override_moves_instance()
    test_exdate_removes_instance()
    test_weekly_byday_count()
    test_monthly_same_day_count()
    test_instance_duration_and_unique_uids()
    test_non_recurring_passthrough()
    print("all recurrence tests passed")

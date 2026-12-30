# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Calendar templates: ready calendars to add. Holidays are worked out from the rules, so any year is right as long as the law stays the same."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from ..events import Calendar, Event, Repeat, easter, uk_bank_holidays
from ..i18n import tr as _
from . import template

D = dt.timedelta


def at(d: dt.date, h: int = 0, m: int = 0) -> dt.datetime: return dt.datetime(d.year, d.month, d.day, h, m)


def whole(cal: Calendar, title: str, first: dt.date, last: dt.date | None = None, repeat=None, notes: str = "") -> None:
    cal.add(Event(title=title, start=at(first), end=at((last or first) + D(days=1)), all_day=True, reminder=None, repeat=repeat, notes=notes))


def write(cal: Calendar, path) -> None: Path(path).write_text(cal.to_ics(), encoding="utf-8", newline="")


def monday(d: dt.date) -> dt.date: return d - D(days=d.weekday())
def nth(y, m, wd, n): return (d := dt.date(y, m, 1)) + D(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
def last(y, m, wd): return (d := (dt.date(y, m, 28) + D(days=4)).replace(day=1) - D(days=1)) - D(days=(d.weekday() - wd) % 7)


def moved(d: dt.date, taken: set) -> dt.date:
    """A holiday at a weekend is given on the next free working day."""
    while d.weekday() > 4 or d in taken:
        d += D(days=1)
    return d


def scotland(y: int) -> list[tuple[dt.date, str]]:
    out, taken = [], set()
    for d, n in ((dt.date(y, 1, 1), "New Year's Day"), (dt.date(y, 1, 2), "2 January"), (easter(y) - D(days=2), "Good Friday"), (nth(y, 5, 0, 1), "Early May bank holiday"), (last(y, 5, 0), "Spring bank holiday"), (nth(y, 8, 0, 1), "Summer bank holiday"), (dt.date(y, 11, 30), "St Andrew's Day"), (dt.date(y, 12, 25), "Christmas Day"), (dt.date(y, 12, 26), "Boxing Day")):
        if d.weekday() < 5 and d not in taken:
            taken.add(d)
            out.append((d, n))
        else:
            out.append((d, n + "?"))
    done = []
    for d, n in out:
        if n.endswith("?"):
            d = moved(d, taken)
            taken.add(d)
            n = n[:-1] + " (day given instead)"
        done.append((d, n))
    return sorted(done)


def ireland_north(y: int) -> list[tuple[dt.date, str]]:
    out = list(uk_bank_holidays(y))
    for d, n in ((dt.date(y, 3, 17), "St Patrick's Day"), (dt.date(y, 7, 12), "Battle of the Boyne (Orangemen's Day)")):
        e = moved(d, set())
        out.append((e, n + (" (day given instead)" if e != d else "")))
    return sorted(out)


def holidays(path, name, rule) -> None:
    c = Calendar(name, "#00897b")
    y = dt.date.today().year
    for year in range(y, y + 6):
        for d, n in rule(year):
            whole(c, n, d, notes=_("Worked out from the usual rules. One-off holidays are not included."))
    write(c, path)


@template("calendar", "uk-england", "Bank holidays: England and Wales", "Holidays", "uk public holidays")
def england(path): holidays(path, _("Bank holidays: England and Wales"), uk_bank_holidays)


@template("calendar", "uk-scotland", "Bank holidays: Scotland", "Holidays", "uk public holidays")
def scots(path): holidays(path, _("Bank holidays: Scotland"), scotland)


@template("calendar", "uk-ni", "Bank holidays: Northern Ireland", "Holidays", "uk public holidays")
def ni(path): holidays(path, _("Bank holidays: Northern Ireland"), ireland_north)


@template("calendar", "terms", "School terms", "School", "term time half term holidays education")
def terms(path):
    """A usual pattern for the school year. Every council sets its own dates, so it says to check them."""
    t = dt.date.today()
    y = t.year if t.month >= 7 else t.year - 1
    c = Calendar(_("School terms"), "#1e88e5")
    note = _("A usual pattern, not your school's own dates. Check them with your school or council, then move these to match.")
    e = easter(y + 1)
    start, xmas = nth(y, 9, 0, 1) + D(days=1), monday(dt.date(y, 12, 21)) - D(days=3)
    half1 = last(y, 10, 0)
    jan = monday(dt.date(y + 1, 1, 7)) if dt.date(y + 1, 1, 7).weekday() < 5 else monday(dt.date(y + 1, 1, 7)) + D(days=7)
    half2, off = nth(y + 1, 2, 0, 3), monday(e) - D(days=7)
    back, half3, end = off + D(days=14), last(y + 1, 5, 0), nth(y + 1, 7, 4, 4) - D(days=2)
    for n, a, b in ((_("Autumn term, first half"), start, half1 - D(days=3)), (_("Autumn half term"), half1, half1 + D(days=4)), (_("Autumn term, second half"), half1 + D(days=7), xmas), (_("Christmas holiday"), xmas + D(days=3), jan - D(days=1)),
                    (_("Spring term, first half"), jan, half2 - D(days=3)), (_("Spring half term"), half2, half2 + D(days=4)), (_("Spring term, second half"), half2 + D(days=7), off - D(days=3)), (_("Easter holiday"), off, back - D(days=1)),
                    (_("Summer term, first half"), back, half3 - D(days=3)), (_("Summer half term"), half3, half3 + D(days=4)), (_("Summer term, second half"), half3 + D(days=7), end), (_("Summer holiday"), end + D(days=1), dt.date(y + 1, 8, 31))):
        whole(c, n, a, b, notes=note)
    write(c, path)


def rota(path, name, pattern: list, colour="#8e24aa") -> None:
    """pattern: one entry a day: None for a day off, or (title, start hour, hours)."""
    c, first = Calendar(name, colour), monday(dt.date.today())
    for i, s in enumerate(pattern):
        if s:
            a = at(first + D(days=i), s[1])
            c.add(Event(title=s[0], start=a, end=a + D(hours=s[2]), reminder=60, repeat=Repeat("DAILY", interval=len(pattern))))
    write(c, path)


@template("calendar", "four-on-four-off", "Shifts: 4 on, 4 off", "Work", "rota days nights 12 hour")
def four(path): rota(path, _("4 on, 4 off"), [(_("Day shift"), 7, 12)] * 4 + [None] * 4)


@template("calendar", "days-nights", "Shifts: 2 days, 2 nights, 4 off", "Work", "rota 12 hour continental")
def daysnights(path): rota(path, _("2 days, 2 nights, 4 off"), [(_("Day shift"), 7, 12)] * 2 + [(_("Night shift"), 19, 12)] * 2 + [None] * 4)


@template("calendar", "three-shift", "Shifts: early, late, night weeks", "Work", "rota 8 hour factory hospital")
def three(path):
    rota(path, _("Early, late and night weeks"), sum(([(n, h, 8)] * 5 + [None] * 2 for n, h in ((_("Early shift"), 6), (_("Late shift"), 14), (_("Night shift"), 22))), []))


@template("calendar", "work-week", "Working week, 9 to 5", "Work", "office monday friday lunch")
def work(path):
    c, d = Calendar(_("Working week"), "#1e88e5"), monday(dt.date.today())
    wd = ["MO", "TU", "WE", "TH", "FR"]
    c.add(Event(title=_("Work"), start=at(d, 9), end=at(d, 17), reminder=None, repeat=Repeat("WEEKLY", byday=wd)))
    c.add(Event(title=_("Lunch"), start=at(d, 12, 30), end=at(d, 13), reminder=None, repeat=Repeat("WEEKLY", byday=wd)))
    c.add(Event(title=_("Plan the week"), start=at(d, 9), end=at(d, 9, 30), reminder=10, repeat=Repeat("WEEKLY", byday=["MO"])))
    write(c, path)


@template("calendar", "home-jobs", "Jobs around the home", "Home", "bins bills chores maintenance")
def home(path):
    c, d = Calendar(_("Home jobs"), "#6d4c41"), monday(dt.date.today())
    for t, off, r in ((_("Put the bins out"), 1, Repeat("WEEKLY")), (_("Put the recycling out"), 1, Repeat("WEEKLY", interval=2)), (_("Test the smoke alarms"), 5, Repeat("MONTHLY")), (_("Pay the bills"), 4, Repeat("MONTHLY")), (_("Back up the computer"), 6, Repeat("MONTHLY")), (_("Service the boiler"), 7, Repeat("YEARLY")), (_("Clean the gutters"), 12, Repeat("YEARLY"))):
        a = at(d + D(days=off), 18)
        c.add(Event(title=t, start=a, end=a + D(minutes=30), reminder=60, repeat=r))
    write(c, path)

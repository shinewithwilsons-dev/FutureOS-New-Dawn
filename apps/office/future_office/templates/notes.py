# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Notes templates: whole notebooks with ready pages."""
from __future__ import annotations

import datetime as dt

from ..i18n import tr as _
from ..notebook import COLOURS, Notebook, Page
from . import template

BOX = "☐ "


def h(t): return f"<h2>{t}</h2>"
def p(t="&nbsp;"): return f"<p>{t}</p>"
def boxes(*ts): return "".join(p(BOX + t) for t in ts)
def dots(*ts): return "<ul>" + "".join(f"<li>{t}</li>" for t in ts) + "</ul>"


def grid(heads, rows=4, first=()):
    top = "".join(f'<td bgcolor="#d5e8df"><b><font color="#143d30">{x}</font></b></td>' for x in heads)
    body = "".join("<tr>" + "".join(f"<td>{(first[r] if c == 0 and r < len(first) else '')or '&nbsp;'}</td>" for c in range(len(heads))) + "</tr>" for r in range(max(rows, len(first))))
    return f'<table border="1" cellspacing="0" cellpadding="6" width="100%"><tr>{top}</tr>{body}</table>' + p()


def book(path, title, sections):
    nb = Notebook(title)
    for i, (name, pages) in enumerate(sections):
        s = nb.add_section(name)
        s.colour = COLOURS[i % len(COLOURS)]
        s.pages[:] = [Page(t, body) for t, body in pages]
    nb.save(path)


def today() -> str: return dt.date.today().strftime("%d/%m/%Y")


@template("notes", "lectures", "Lecture notes", "School", "college university study revision")
def lectures(path):
    page = h(_("Subject and date")) + p(_("Teacher:")) + grid([_("Questions and key words"), _("Notes")], 5) + h(_("In my own words")) + p(_("Write three sentences without looking back.")) + h(_("To do")) + boxes(_("Read the chapter"), _("Ask about what I didn't follow"))
    book(path, _("Lecture notes"), [(_("Subject 1"), [(_("Lecture 1"), page), (_("Lecture 2"), page)]), (_("Subject 2"), [(_("Lecture 1"), page)]), (_("Revision"), [(_("Exam dates"), grid([_("Subject"), _("Date"), _("Place")], 5)), (_("Things to go over"), boxes(_("Topic one"), _("Topic two"), _("Topic three")))]), (_("Reading list"), [(_("Books and articles"), grid([_("Title"), _("Author"), _("Pages"), _("Read")], 6))])])


@template("notes", "meetings", "Meeting notes", "Work", "minutes actions decisions team")
def meetings(path):
    page = p(f"<b>{_('Date')}:</b> {today()} &nbsp; <b>{_('Place')}:</b>") + p(f"<b>{_('Who was there')}:</b>") + h(_("What we talked about")) + dots(_("First point"), _("Second point")) + h(_("What we decided")) + dots("&nbsp;") + h(_("Who does what")) + grid([_("Job"), _("Who"), _("By when")], 4) + p(f"<b>{_('Next meeting')}:</b>")
    book(path, _("Meeting notes"), [(_("Team meetings"), [(_("Meeting"), page)]), (_("One to one"), [(_("Catch-up"), h(_("Going well")) + dots("&nbsp;") + h(_("Getting in the way")) + dots("&nbsp;") + h(_("Before next time")) + boxes("", ""))]), (_("Jobs from meetings"), [(_("Open jobs"), boxes(_("Send the notes round"), _("Book the next room")))])])


@template("notes", "project", "Project notebook", "Work", "plan ideas research")
def project(path):
    book(path, _("Project notebook"), [
        (_("Start here"), [(_("About this project"), h(_("What we want to happen")) + p(_("One or two sentences.")) + h(_("How we will know it worked")) + boxes(_("First sign"), _("Second sign")) + h(_("Not part of it")) + dots("&nbsp;")), (_("People"), grid([_("Name"), _("What they do"), _("How to reach them")], 5))]),
        (_("Plan"), [(_("Steps"), grid([_("Step"), _("Who"), _("From"), _("To"), _("Finished")], 6)), (_("What could go wrong"), grid([_("Problem"), _("How likely"), _("What we would do")], 4))]),
        (_("Ideas"), [(_("Ideas"), p(_("Put everything here first. Sort it out later.")))]), (_("Diary"), [(today(), h(_("Done")) + dots("&nbsp;") + h(_("Next")) + boxes(""))])])


@template("notes", "journal", "Journal", "Home", "diary daily mood gratitude")
def journal(path):
    one = lambda d: (d.strftime("%d/%m/%Y"), h(_("Today")) + p() + h(_("Three good things")) + "<ol><li>&nbsp;</li><li>&nbsp;</li><li>&nbsp;</li></ol>" + h(_("Tomorrow I would like to")) + boxes(""))
    d = dt.date.today()
    book(path, _("Journal"), [(_("Days"), [one(d + dt.timedelta(days=i)) for i in range(3)]), (_("Weeks"), [(_("Looking back on the week"), h(_("What went well")) + p() + h(_("What was hard")) + p() + h(_("What I learned")) + p())]), (_("Lists"), [(_("Places to go"), boxes("", "")), (_("Books and films"), boxes("", "")), (_("Things that cheer me up"), dots("&nbsp;", "&nbsp;"))])])


@template("notes", "recipes", "Recipe book", "Home", "cooking food kitchen")
def recipes(path):
    blank = p(f"<b>{_('Feeds')}:</b> 4 &nbsp; <b>{_('Takes')}:</b> 30 min") + h(_("You need")) + boxes("", "", "") + h(_("What to do")) + "<ol><li>&nbsp;</li><li>&nbsp;</li><li>&nbsp;</li></ol>" + h(_("Notes for next time")) + p()
    soup = p(f"<b>{_('Feeds')}:</b> 4 &nbsp; <b>{_('Takes')}:</b> 35 min") + h(_("You need")) + boxes(_("800 g tomatoes"), _("1 onion"), _("500 ml vegetable stock"), _("1 spoon of oil")) + h(_("What to do")) + "<ol>" + "".join(f"<li>{x}</li>" for x in (_("Chop the onion and soften it in the oil."), _("Add the tomatoes and the stock."), _("Cook for 20 minutes, then blend."))) + "</ol>"
    book(path, _("Recipe book"), [(_("Main meals"), [(_("Tomato soup"), soup), (_("New recipe"), blank)]), (_("Baking and puddings"), [(_("New recipe"), blank)]), (_("Week plan"), [(_("This week"), grid([_("Day"), _("Meal"), _("To buy")], 7, [_("Monday"), _("Tuesday"), _("Wednesday"), _("Thursday"), _("Friday"), _("Saturday"), _("Sunday")]))]), (_("Shopping"), [(_("Shopping list"), boxes(_("Bread"), _("Milk"), _("Vegetables")))])])


@template("notes", "trip", "Trip planner", "Home", "holiday travel packing")
def trip(path):
    book(path, _("Trip planner"), [(_("Plan"), [(_("Where and when"), grid([_("Day"), _("Where"), _("What"), _("Booked")], 7)), (_("Booking numbers"), grid([_("What"), _("Company"), _("Number"), _("Phone")], 5))]), (_("Packing"), [(_("What to pack"), boxes(_("Passport or ID"), _("Tickets"), _("Medicines"), _("Chargers"), _("Clothes"), _("Wash bag")))]), (_("Places to see"), [(_("Ideas"), boxes("", "", ""))])])

# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Write templates. Written as simple HTML; the decorations are drawn here, not taken from anywhere."""
from __future__ import annotations

import datetime as dt
from html import escape

from .. import mydoc
from ..i18n import tr as _
from . import template

INK, SOFT, GREEN, RUST, BLUE = "#1d232a", "#5c6873", "#1f5f4a", "#b04a26", "#1f4e8c"
SP = "&nbsp;"


def e(s) -> str: return escape(str(s)).replace("\n", "<br/>")


def p(s="", size=11, colour=INK, bold=False, italic=False, align="left", before=0, after=8, raw=False, font="", indent=0, height=0) -> str:
    w = ("font-weight:600;" if bold else "") + ("font-style:italic;" if italic else "") + (f"font-family:'{font}';" if font else "")
    ind = f" text-indent:{indent}px;" if indent else ""
    lh = f" line-height:{height}%;" if height else ""
    return f'<p align="{align}" style="margin-top:{before}px; margin-bottom:{after}px;{ind}{lh}"><span style="font-size:{size}pt; color:{colour};{w}">{(s if raw else e(s)) or SP}</span></p>'


def h(s, level=1, colour=GREEN, size=None, align="left", before=None) -> str:
    size = size or {1: 17, 2: 13.5, 3: 12}[level]
    return f'<h{level} align="{align}" style="margin-top:{ {1: 16, 2: 12, 3: 8}[level] if before is None else before}px; margin-bottom:5px;"><span style="font-size:{size}pt; color:{colour}; font-weight:600;">{e(s)}</span></h{level}>'


def items(*ss, num=False, size=11) -> str:
    t = "ol" if num else "ul"
    return f"<{t}>" + "".join(f'<li style="margin-bottom:4px"><span style="font-size:{size}pt; color:{INK};">{e(s)}</span></li>' for s in ss) + f"</{t}>"


def table(heads, rows, widths=None, right=(), head_bg=GREEN, lines="1", size=10.5) -> str:
    ws = [f' width="{w}%"' for w in widths] if widths else [""] * len(rows[0] if rows else heads)
    out = f'<table border="{lines}" cellspacing="0" cellpadding="6" width="100%" style="border-color:#c9d3da; border-style:solid;">'
    if heads:
        out += "<tr>" + "".join(f'<td{w} bgcolor="{head_bg}" align="{"right" if i in right else "left"}"><span style="font-size:{size}pt; color:#ffffff; font-weight:600;">{e(x)}</span></td>' for i, (x, w) in enumerate(zip(heads, ws))) + "</tr>"
    for r in rows:
        out += "<tr>" + "".join(f'<td{w} align="{"right" if i in right else "left"}"><span style="font-size:{size}pt; color:{INK};">{e(x) or SP}</span></td>' for i, (x, w) in enumerate(zip(r, ws))) + "</tr>"
    return out + "</table>" + p(after=4, size=4)


def columns(cells, widths, bgs=None, pad=10) -> str:
    """Blocks side by side, without lines."""
    bgs = bgs or [None] * len(cells)
    return f'<table border="0" cellspacing="0" cellpadding="{pad}" width="100%"><tr>' + "".join(f'<td width="{w}%" valign="top"{f" bgcolor=" + chr(34) + b + chr(34) if b else ""}>{c}</td>' for c, w, b in zip(cells, widths, bgs)) + "</tr></table>"


def band(html, bg) -> str: return columns([html], [100], [bg], 14)
def rule(colour=GREEN) -> str: return f'<table border="0" cellspacing="0" cellpadding="0" width="100%"><tr><td bgcolor="{colour}"><span style="font-size:2pt;">{SP}</span></td></tr></table>' + p(size=4, after=2)
def today() -> str: return dt.date.today().strftime("%d/%m/%Y")
def year() -> int: return dt.date.today().year


def picture(kind: str, w: int, hh: int, a: str, b: str, c: str = "#ffffff") -> bytes:
    """Our own glass pictures: a slope of colour, waves and clear bubbles; or a frame for a certificate."""
    from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
    k = 2
    img = QImage(w * k, hh * k, QImage.Format_RGB32)
    img.fill(QColor("white"))
    q = QPainter(img)
    q.scale(k, k)
    q.setRenderHint(QPainter.Antialiasing)
    if kind == "banner":
        g = QLinearGradient(0, 0, w, hh)
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
        q.fillRect(0, 0, w, hh, g)
        for i in range(3):
            path = QPainterPath(QPointF(0, hh * (.55 + i * .14)))
            path.cubicTo(w * .3, hh * (.25 + i * .2), w * .55, hh * (1.05 - i * .1), w, hh * (.45 + i * .16))
            path.lineTo(w, hh)
            path.lineTo(0, hh)
            col = QColor(c)
            col.setAlphaF(.16)
            q.fillPath(path, col)
        for x, y, r in ((.86, .36, .30), (.74, .72, .14), (.95, .8, .1)):
            m, r = QPointF(w * x, hh * y), r * hh
            s = QRadialGradient(m.x() - r * .35, m.y() - r * .4, r * 1.5)
            s.setColorAt(0, QColor(255, 255, 255, 215))
            s.setColorAt(.8, QColor(255, 255, 255, 35))
            q.setBrush(s)
            q.setPen(QPen(QColor(255, 255, 255, 220), 1.6))
            q.drawEllipse(m, r, r)
    elif kind == "seal":
        q.translate(w / 2, hh / 2)
        r = min(w, hh) / 2 - 3
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(a))
        for _i in range(24):
            q.rotate(15)
            q.drawEllipse(QPointF(0, r * .86), r * .13, r * .13)
        q.drawEllipse(QPointF(0, 0), r * .88, r * .88)
        q.setBrush(Qt.NoBrush)
        q.setPen(QPen(QColor(c), 2))
        q.drawEllipse(QPointF(0, 0), r * .72, r * .72)
        q.setPen(QPen(QColor(c), r * .11, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        t = QPainterPath(QPointF(-r * .32, 0))
        t.lineTo(-r * .08, r * .26)
        t.lineTo(r * .36, -r * .26)
        q.drawPath(t)
    else:
        q.fillRect(0, 0, w, hh, QColor(b))
        q.setPen(QPen(QColor(a), 1.5, Qt.DashLine))
        q.drawRoundedRect(QRectF(4, 4, w - 8, hh - 8), 12, 12)
        f = q.font()
        f.setPixelSize(max(11, hh // 12))
        q.setFont(f)
        q.setPen(QColor(a))
        q.drawText(QRectF(8, 8, w - 16, hh - 16), Qt.AlignCenter | Qt.TextWordWrap, _("Put a picture here"))
    q.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


class Doc:
    def __init__(self, title: str, size="A4", way="Portrait", margins="Normal") -> None:
        self.html, self.media = "", {}
        self.meta = {"title": title, "page": {"size": size, "orientation": way, "margins": margins}}

    def __iadd__(self, html: str) -> "Doc":
        self.html += html
        return self

    def pic(self, kind, w, hh, a, b="#ffffff", c="#ffffff", align="center") -> str:
        name = f"{kind}{len(self.media) + 1}.png"
        self.media[name] = picture(kind, w, hh, a, b, c)
        return f'<p align="{align}" style="margin-top:0; margin-bottom:6px;"><img src="media/{name}" width="{w}" height="{hh}" /></p>'

    def save(self, path) -> None:
        mydoc.save(path, mydoc.MyDoc(f"<html><body>{self.html}</body></html>", self.meta, self.media))


def address(right=True) -> str:
    return p(_("Your name\nYour street\nYour town and postcode\nYour phone or email"), align="right" if right else "left", after=14)


@template("write", "styles", "Blank page with styles", "Plain", "empty headings start")
def styles(path):
    d = Doc(_("Blank page with styles"))
    d += h(_("Title of your document"), 1, size=24) + p(_("A line that says what it is about"), 13, SOFT, after=14)
    d += h(_("First heading")) + p(_("Start writing here. The headings use Future Write's styles, so a table of contents finds them."))
    d += h(_("Smaller heading"), 2) + p(_("Short paragraphs are easier to read.")) + items(_("A list keeps points apart"), _("Press Enter twice to leave it"))
    d.save(path)


@template("write", "letter", "Formal letter", "Letters", "business official complaint bank council")
def letter(path):
    d = Doc(_("Formal letter"))
    d += address() + p(today(), after=14) + p(_("Their name\nTheir job\nTheir company\nStreet\nTown and postcode"), after=16)
    d += p(_("Dear Sir or Madam,")) + p(_("What this letter is about"), bold=True)
    d += p(_("Say why you are writing in the first sentence. Give any account or reference number here.")) + p(_("Give the facts in order: what happened, when, and what has been done so far.")) + p(_("Say what you would like to happen, and by when. Say how they can reach you."))
    d += p(_("Yours faithfully,"), before=10, after=44) + p(_("Your name"))
    d.save(path)


@template("write", "cover-letter", "Cover letter for a job", "Letters", "cv application vacancy work")
def cover(path):
    d = Doc(_("Cover letter"))
    d += h(_("Your Name"), 1, BLUE, 22, before=0) + p(_("Town · 01632 960000 · you@example.com"), 10.5, SOFT, after=4) + rule(BLUE)
    d += p(today(), after=12) + p(_("Dear (name of the person),"))
    d += p(_("I would like the job of (job title) that I saw on (where).")) + p(_("In my present job I (something you do that they need). Last year I (something you are proud of, with a number if you have one).")) + p(_("I would like to work for you because (a real reason, about them).")) + p(_("I can come for an interview on any day after (date). My CV is with this letter."))
    d += p(_("Yours sincerely,"), before=10, after=40) + p(_("Your Name"), bold=True)
    d.save(path)


@template("write", "cv-classic", "CV: classic", "CVs", "resume job curriculum vitae")
def cv_classic(path):
    d = Doc(_("CV"), margins="Moderate")
    d += p(_("Your Name"), 24, INK, True, align="center", after=2) + p(_("Town · 01632 960000 · you@example.com"), 10.5, SOFT, align="center", after=6) + rule(INK)
    d += h(_("About me"), 2, INK) + p(_("Two or three lines: what you do, how long you have done it, and what you are looking for."))
    d += h(_("Work"), 2, INK)
    for a, b in ((_("Job title, company"), f"{year() - 3} – {_('now')}"), (_("Job title, company"), f"{year() - 7} – {year() - 3}")):
        d += columns([p(a, bold=True, after=0), p(b, colour=SOFT, align="right", after=0)], [70, 30], pad=0) + items(_("What you were in charge of"), _("Something you made better, with a number"), _("Something people thanked you for"))
    d += h(_("School and training"), 2, INK) + columns([p(_("Course or exam, school or college"), after=4), p(str(year() - 8), colour=SOFT, align="right", after=4)], [70, 30], pad=0)
    d += h(_("Good at"), 2, INK) + p(_("Skill one · skill two · skill three · languages · driving licence"))
    d += h(_("People who can speak for me"), 2, INK) + p(_("Names given when you ask."))
    d.save(path)


@template("write", "cv-side", "CV: with a side panel", "CVs", "resume job modern two columns")
def cv_side(path):
    d = Doc(_("CV"), margins="Narrow")
    w = "#ffffff"
    side = p(_("Your Name"), 21, w, True, after=2) + p(_("What you do"), 12, "#d6ebe2", after=16)
    for t, ls in ((_("Reach me"), [_("Town"), "01632 960000", "you@example.com"]), (_("Good at"), [_("Skill one"), _("Skill two"), _("Skill three"), _("Skill four")]), (_("Languages"), [_("English: first language"), _("Spanish: good")]), (_("Outside work"), [_("Running"), _("School governor")])):
        side += p(t, 12.5, w, True, before=8, after=3) + "".join(p(x, 10.5, "#eef7f3", after=2) for x in ls)
    side += p(size=60) * 2
    main = h(_("About me"), 2) + p(_("Two or three lines about you and the job you want.")) + h(_("Work"), 2)
    for i in range(3):
        main += p(_("Job title"), 12, INK, True, before=4, after=0) + p(_("Company") + f" · {year() - 3 - 3 * i} – {_('now') if i == 0 else year() - 3 * i}", 10, SOFT, after=2) + items(_("What you were in charge of"), _("Something you made better"), size=10.5)
    main += h(_("School and training"), 2) + p(_("Course, college") + f" · {year() - 10}") + p(_("Exams, school") + f" · {year() - 13}")
    d += columns([side, main], [33, 67], [GREEN, None], 16)
    d.save(path)


@template("write", "cv-skills", "CV: skills first", "CVs", "resume job change career return first job")
def cv_skills(path):
    d = Doc(_("CV"), margins="Moderate")
    d += band(p(_("Your Name"), 23, RUST, True, after=2) + p(_("Town · 01632 960000 · you@example.com"), 10.5, SOFT, after=2), "#fdeee6")
    d += p(_("Good if you are changing jobs, coming back to work, or looking for a first job."), 9.5, SOFT, italic=True, before=4)
    d += h(_("What I can do"), 2, RUST)
    for s in (_("Working with people"), _("Being organised"), _("Computers")):
        d += p(s, bold=True, after=1) + p(_("One example of when you did this. It can be from work, home, school or volunteering."))
    d += h(_("What I have done"), 2, RUST) + table([_("When"), _("What"), _("Where")], [[f"{year() - 1} – {_('now')}", _("Volunteer"), _("Food bank")], [f"{year() - 6} – {year() - 2}", _("Looking after family"), _("Home")], [f"{year() - 9} – {year() - 6}", _("Shop assistant"), _("Shop name")]], [25, 40, 35], head_bg=RUST)
    d += h(_("School and training"), 2, RUST) + items(_("Course or exam and the year"), _("First aid certificate"))
    d.save(path)


@template("write", "report", "Report", "Reports", "business findings summary contents")
def report(path):
    d = Doc(_("Report"))
    d += d.pic("banner", 600, 190, "#1f5f4a", "#7fc3a8") + h(_("Title of the report"), 1, size=28, before=10) + p(_("Who it is for · your name · ") + today(), 12, SOFT, after=20)
    d += h(_("In short")) + p(_("Three or four sentences. Someone who reads only this should know what you found and what you want them to do."))
    d += h(_("Why we looked into this")) + p(_("What the question was, and who asked it."))
    d += h(_("What we did")) + p(_("How you found out: people you asked, papers you read, things you counted."))
    d += h(_("What we found")) + table([_("Question"), _("Answer"), _("How sure we are")], [[_("First question"), _("What you found"), _("Very sure")], [_("Second question"), _("What you found"), _("Fairly sure")], [_("Third question"), _("What you found"), _("Need to check")]], [34, 40, 26])
    d += h(_("What to do now")) + items(_("First thing, who does it, by when"), _("Second thing, who does it, by when"), num=True)
    d += h(_("Where the facts came from"), 2) + items(_("Name of the source, date, where to find it"))
    d.save(path)


def essay(path, name_date: bool):
    d = Doc(_("Essay"))
    kw = dict(size=12, font="Caladea", height=200, after=0)
    if name_date:
        d += p(size=40) + p(_("Title of the Essay"), align="center", bold=True, **kw) + p(_("Your name\nCollege or university\nCourse\nTeacher"), align="center", **kw) + p(today(), align="center", **kw)
        d += '<p style="page-break-before:always; margin-top:0; margin-bottom:0;"></p>' + p(_("Summary"), align="center", bold=True, **kw) + p(_("About 150 words that say what you asked, what you did and what you found."), **kw)
    else:
        d += p(_("Your name\nTeacher\nCourse\n") + today(), **kw) + p(_("Title of the Essay"), align="center", **kw)
    d += p(_("Start with your question and why it matters. Then say what you will argue."), indent=48, **kw)
    if name_date:
        d += p(_("First Main Heading"), align="center", bold=True, **kw) + p(_("One idea in each paragraph. Say where facts come from like this (Smith, 2020)."), indent=48, **kw) + p(_("Smaller Heading"), bold=True, **kw) + p(_("Give an example, then say what it shows (Smith & Jones, 2021, p. 14)."), indent=48, **kw)
    else:
        d += p(_("One idea in each paragraph. Say where facts come from with the name and page, like this (Smith 14)."), indent=48, **kw) + p(_("Give an example, then say what it shows (Jones and Lee 203)."), indent=48, **kw)
    d += p(_("End by answering the question you began with."), indent=48, **kw)
    d += '<p style="page-break-before:always; margin-top:0; margin-bottom:0;"></p>' + p(_("References") if name_date else _("Works Cited"), align="center", bold=name_date, **kw)
    d += p(_("Smith, A. (2020). Name of the book. Publisher.") if name_date else _("Smith, Anna. Name of the Book. Publisher, 2020."), **kw)
    d.save(path)


@template("write", "essay-date", "Essay: name and date style", "School", "apa references college university paper")
def essay_a(path): essay(path, True)


@template("write", "essay-page", "Essay: name and page style", "School", "mla works cited college university paper")
def essay_b(path): essay(path, False)


@template("write", "agenda", "Meeting agenda", "Meetings", "plan points time")
def agenda(path):
    d = Doc(_("Agenda"))
    d += h(_("Agenda"), 1, BLUE, 26, before=0) + table(None, [[_("Meeting"), _("Name of the group")], [_("When"), today() + ", 10:00"], [_("Where"), _("Room, or link")], [_("Please bring"), _("Anything to read first")]], [22, 78], lines="0") + rule(BLUE)
    d += table([_("Time"), _("What"), _("Who"), _("We need")], [["10:00", _("Hello, and who can't come"), _("Chair"), ""], ["10:05", _("Jobs from last time"), _("Everyone"), _("Update")], ["10:20", _("Main point"), _("Name"), _("Decision")], ["10:45", _("Second point"), _("Name"), _("Ideas")], ["11:00", _("Anything else, and next date"), _("Chair"), ""]], [14, 44, 21, 21], head_bg=BLUE)
    d.save(path)


@template("write", "minutes", "Meeting minutes", "Meetings", "notes actions decisions")
def minutes(path):
    d = Doc(_("Minutes"))
    d += h(_("Minutes"), 1, BLUE, 26, before=0) + p(_("Name of the group") + " · " + today(), 12, SOFT) + rule(BLUE)
    d += p(_("Here: ") + _("names")) + p(_("Could not come: ") + _("names")) + p(_("Notes by: ") + _("name"))
    for i, s in enumerate((_("Jobs from last time"), _("First point"), _("Second point")), 1):
        d += h(f"{i}. {s}", 2, BLUE) + p(_("What was said, in a sentence or two.")) + p(_("Decided: "), bold=True)
    d += h(_("Who does what"), 2, BLUE) + table([_("Job"), _("Who"), _("By when")], [["", "", ""]] * 4, [56, 24, 20], head_bg=BLUE) + p(_("Next meeting: "), bold=True)
    d.save(path)


def bill(path, title, colour, number, extra, foot, paid=False):
    d = Doc(title)
    d += columns([p(_("Your business name"), 16, colour, True, after=2) + p(_("Your address\nYour phone and email"), 10, SOFT), p(title.upper(), 24, colour, True, align="right", after=2) + p(f"{number}\n{today()}", 10.5, SOFT, align="right")], [55, 45], pad=0) + rule(colour)
    d += p(_("For"), 10, SOFT, after=0) + p(_("Customer name\nCustomer address"), after=12)
    d += table([_("What"), _("How many"), _("Price each"), _("Total")], [[_("Garden fence, fitted"), "6", "£48.50", "£291.00"], [_("Labour, hours"), "8", "£32.00", "£256.00"], ["", "", "", ""], ["", "", "", ""]], [52, 14, 17, 17], (1, 2, 3), colour)
    d += columns([p(extra, 10.5), table(None, [[_("Before VAT"), "£547.00"], [_("VAT, 20%"), "£109.40"], [_("Paid") if paid else _("Total"), "£656.40"]], [55, 45], (1,))], [56, 44], pad=0)
    d += p(foot, 10.5, SOFT, before=10)
    d.save(path)


@template("write", "invoice", "Invoice", "Business", "bill customer payment vat")
def invoice(path): bill(path, _("Invoice"), GREEN, _("Number 1001"), _("Please pay within 30 days.\nBank: name, sort code, account number\nPut the invoice number on the payment."), _("Tip: the Invoice template in Future Sheets adds everything up for you."))


@template("write", "quote", "Quote for work", "Business", "estimate price offer")
def quote(path): bill(path, _("Quote"), BLUE, _("Number Q-101"), _("This price holds for 30 days.\nWork can start two weeks after you say yes.\nHalf now, half when it is finished."), _("To accept, sign here:  ______________________________   Date: ____________"))


@template("write", "receipt", "Receipt", "Business", "paid proof payment")
def receipt(path): bill(path, _("Receipt"), RUST, _("Number R-101"), _("Paid by: card / cash / bank\nReceived by: your name"), _("Thank you. Please keep this in case you need to bring anything back."), True)


@template("write", "newsletter", "Newsletter", "Leaflets and cards", "club school news village")
def newsletter(path):
    d = Doc(_("Newsletter"), margins="Narrow")
    d += d.pic("banner", 696, 150, "#1f4e8c", "#8fb8ee") + h(_("Name of your newsletter"), 1, BLUE, 30, before=0) + p(_("Issue 1") + " · " + today(), 11, SOFT) + rule(BLUE)
    a = h(_("Main story"), 2, BLUE, 16) + p(_("Put the most important thing in the first sentence. Who, what, where, when.")) + p(_("Then the details, and what people said about it.")) + h(_("Second story"), 2, BLUE) + p(_("Something shorter. A thank-you, a result, or a new face."))
    b = p(_("Coming up"), 13, BLUE, True) + "".join(p(x, 10.5) for x in (_("Sat 3: Coffee morning"), _("Tue 13: Meeting, 7 pm"), _("Sun 25: Walk"))) + p(_("Can you help?"), 13, BLUE, True, before=10) + p(_("Say what you need and who to ring."), 10.5) + d.pic("photo", 190, 130, BLUE, "#f3f7fd")
    d += columns([a, b], [66, 34], [None, "#e8f0fb"], 12) + p(_("Write to us: ") + "news@example.com", 10, SOFT, align="center", before=10)
    d.save(path)


@template("write", "flyer", "Flyer", "Leaflets and cards", "leaflet event sale poster notice")
def flyer(path):
    d = Doc(_("Flyer"), margins="Moderate")
    d += d.pic("banner", 640, 250, "#b04a26", "#ffc59c") + p(_("BIG SPRING SALE"), 40, RUST, True, align="center", before=6, after=0) + p(_("Everything for the garden, up to half price"), 17, INK, align="center", after=14)
    d += columns([p(_("Saturday and Sunday"), 18, "#ffffff", True, align="center", after=2) + p(_("9 am to 4 pm"), 15, "#ffffff", align="center", after=0)], [100], [RUST], 14)
    d += p(size=6) + columns([p(_("Plants"), 14, RUST, True, align="center", after=2) + p(_("From £1.50"), align="center"), p(_("Tools"), 14, RUST, True, align="center", after=2) + p(_("Half price"), align="center"), p(_("Tea and cake"), 14, RUST, True, align="center", after=2) + p(_("All day"), align="center")], [33, 34, 33], ["#fdeee6"] * 3, 12)
    d += p(_("Your shop, your street, your town"), 15, INK, True, align="center", before=16) + p("01632 960000 · www.example.com", 12, SOFT, align="center")
    d.save(path)


@template("write", "brochure", "Folded leaflet, three parts", "Leaflets and cards", "brochure trifold landscape business tourist")
def brochure(path):
    d = Doc(_("Leaflet"), way="Landscape", margins="Narrow")
    one = h(_("What we do"), 2, GREEN, 15) + p(_("Say it in two sentences.")) + items(_("First service"), _("Second service"), _("Third service")) + d.pic("photo", 290, 170, GREEN, "#f0f8f4")
    two = h(_("Where to find us"), 2, GREEN, 15) + p(_("Your street\nYour town and postcode")) + p(_("Open Monday to Friday, 9 to 5")) + p("01632 960000\nhello@example.com\nwww.example.com") + p(size=30)
    three = d.pic("banner", 290, 210, "#1f5f4a", "#9ad7bf") + p(_("Your business"), 25, "#ffffff", True, align="center", before=8, after=2) + p(_("One line people will remember"), 13, "#dff2ea", align="center") + p(size=60)
    d += columns([one, two, three], [33, 33, 34], [None, "#eef7f3", GREEN], 16)
    d += '<p style="page-break-before:always; margin-top:0; margin-bottom:0;"></p>' + columns([h(s, 2, GREEN, 15) + p(_("A few short lines about this. Leave space around it so it is easy to read.")) + d.pic("photo", 290, 170, GREEN, "#f0f8f4") + p(_("What it costs, or how to book."), bold=True) for s in (_("First service"), _("Second service"), _("Third service"))], [33, 33, 34], [None, "#eef7f3", None], 16)
    d.save(path)


@template("write", "certificate", "Certificate", "School", "award prize training achievement")
def certificate(path):
    d = Doc(_("Certificate"), way="Landscape", margins="Normal")
    d += d.pic("banner", 930, 90, "#7a5a12", "#f0d891") + p(_("CERTIFICATE"), 40, "#7a5a12", True, align="center", before=8, after=0) + p(_("This is given to"), 15, SOFT, align="center", after=6)
    d += p(_("Name of the person"), 34, INK, italic=True, align="center", font="Caladea", after=2) + rule("#c9a74a") + p(_("for finishing the course and doing it well"), 16, INK, align="center", after=10)
    d += columns([p(size=16) + p("________________________", align="center", after=0) + p(_("Date"), 11, SOFT, align="center"), d.pic("seal", 120, 120, "#b98f27"), p(size=16) + p("________________________", align="center", after=0) + p(_("Signed"), 11, SOFT, align="center")], [38, 24, 38])
    d.save(path)


@template("write", "labels", "Address labels, 21 on a page", "Leaflets and cards", "stickers post avery sheet")
def labels(path):
    d = Doc(_("Labels"), margins="Narrow")
    cell = p(size=10, after=0) + p(_("Name\nStreet\nTown\nPostcode"), 10.5, after=0) + p(size=9, after=0)
    row = '<tr height="132">' + f'<td width="33%" height="132" valign="middle">{cell}</td>' * 3 + "</tr>"
    d += '<table border="1" cellspacing="0" cellpadding="12" width="100%" style="border-color:#dfe5ea; border-style:solid;">' + row * 7 + "</table>"
    d.save(path)


@template("write", "envelope", "Envelope, long", "Letters", "address post dl")
def envelope(path):
    d = Doc(_("Envelope"), "Envelope DL", "Landscape", "Narrow")
    d += p(_("From: your name, street, town, postcode"), 9, SOFT, after=0) + p(size=22, after=0) * 3
    d += columns([p(), p(_("Their name\nStreet\nTown\nPOSTCODE"), 14, after=0)], [42, 58], pad=0)
    d.save(path)


@template("write", "thanks", "Thank-you card", "Leaflets and cards", "note gift present")
def thanks(path):
    d = Doc(_("Thank-you card"), "A5", "Landscape", "Narrow")
    d += d.pic("banner", 696, 130, "#8a4bb0", "#f5b9dc") + p(_("Thank you"), 38, "#7a3aa0", italic=True, align="center", font="Caladea", after=6)
    d += p(_("Dear (name),"), 13) + p(_("Thank you so much for the (present). I will think of you every time I use it."), 13) + p(_("With love,"), 13, after=2) + p(_("Your name"), 13)
    d.save(path)


@template("write", "business-plan", "Business plan", "Business", "start up loan bank company")
def business_plan(path):
    d = Doc(_("Business plan"))
    d += d.pic("banner", 600, 170, "#1f4e8c", "#9cc4f3") + h(_("Business plan"), 1, BLUE, 30, before=8) + p(_("Name of the business · your name · ") + today(), 12, SOFT, after=16)
    for t, s in ((_("1. In short"), _("What the business does, who buys from it, how much money you need and what for. Write this part last.")), (_("2. What we sell"), _("What it is and why people will choose it.")), (_("3. Who will buy it"), _("Who they are, how many there are nearby, and how you know."))):
        d += h(t, 1, BLUE) + p(s)
    d += h(_("4. Who else sells it"), 1, BLUE) + table([_("Business"), _("What they do well"), _("What we do better")], [["", "", ""]] * 3, [30, 35, 35], head_bg=BLUE)
    d += h(_("5. How people will hear about us"), 1, BLUE) + items(_("Shop window and signs"), _("Local groups online"), _("A leaflet through every door"))
    d += h(_("6. Who does the work"), 1, BLUE) + p(_("Names, what they are good at, and who you still need."))
    d += h(_("7. Money"), 1, BLUE) + table(["", _("Year 1"), _("Year 2"), _("Year 3")], [[_("Sales"), "", "", ""], [_("Costs"), "", "", ""], [_("Profit"), "", "", ""]], [40, 20, 20, 20], (1, 2, 3), BLUE) + p(_("Use the Business budget template in Future Sheets to work these out."), 10, SOFT)
    d += h(_("8. What could go wrong"), 1, BLUE) + table([_("Problem"), _("What we will do")], [["", ""]] * 3, [45, 55], head_bg=BLUE)
    d.save(path)


@template("write", "proposal", "Project proposal", "Business", "plan offer bid idea funding")
def proposal(path):
    d = Doc(_("Project proposal"))
    d += band(p(_("Project proposal"), 12, "#dcefe7", after=2) + p(_("Name of the project"), 26, "#ffffff", True, after=2) + p(_("For: who decides · From: your name · ") + today(), 11, "#dcefe7", after=0), GREEN)
    d += h(_("The idea")) + p(_("What you want to do, in two sentences.")) + h(_("Why it is worth doing")) + items(_("What is wrong now"), _("What will be better"), _("What happens if nobody does it"))
    d += h(_("How we would do it")) + table([_("Step"), _("From"), _("To"), _("Who")], [[_("Plan"), "", "", ""], [_("Do"), "", "", ""], [_("Check"), "", "", ""]], [40, 18, 18, 24])
    d += h(_("What it costs")) + table([_("What"), _("Cost")], [[_("People"), "£"], [_("Materials"), "£"], [_("Total"), "£"]], [75, 25], (1,)) + h(_("What we need you to say yes to")) + p(_("One clear sentence, and the date you need the answer."))
    d.save(path)


@template("write", "fax", "Fax cover page", "Letters", "send phone")
def fax(path):
    d = Doc(_("Fax"))
    d += p(_("FAX"), 54, INK, True, after=6) + rule(INK) + table(None, [[_("To"), "", _("From"), ""], [_("Fax number"), "", _("Phone"), ""], [_("Date"), today(), _("Pages, with this one"), ""], [_("About"), "", _("Urgent?"), _("Yes / No")]], [20, 30, 25, 25])
    d += h(_("Message"), 2, INK) + p() * 6 + p(_("This is private and meant only for the person named above. If it reached you by mistake, please ring us and then destroy it."), 9.5, SOFT)
    d.save(path)


@template("write", "memo", "Memo", "Business", "note staff office")
def memo(path):
    d = Doc(_("Memo"))
    d += p(_("Memo"), 32, RUST, True, after=6) + table(None, [[_("To"), _("Everyone in the office")], [_("From"), _("Your name")], [_("Date"), today()], [_("About"), _("What it is about, in five words")]], [16, 84], lines="0") + rule(RUST)
    d += p(_("Say the main thing first: what is changing and from when.")) + p(_("Then say why, and what people have to do.")) + items(_("First thing to do"), _("Second thing to do")) + p(_("Any questions, ask (name)."))
    d.save(path)


@template("write", "recipe", "Recipe card", "Leaflets and cards", "cooking food kitchen")
def recipe(path):
    d = Doc(_("Recipe"), "A5", "Portrait", "Narrow")
    d += d.pic("banner", 460, 110, "#b04a26", "#ffd9a8") + p(_("Name of the dish"), 24, RUST, True, after=2) + p(_("Feeds 4 · 35 minutes · 200 °C"), 11, SOFT)
    d += columns([p(_("You need"), 13, RUST, True, after=3) + items(_("First thing"), _("Second thing"), _("Third thing"), _("Fourth thing"), size=10.5), p(_("What to do"), 13, RUST, True, after=3) + items(_("First step."), _("Second step."), _("Third step."), _("Fourth step."), num=True, size=10.5)], [42, 58], ["#fdeee6", None], 8)
    d.save(path)

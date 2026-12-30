# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Slides templates: eight Future Glass themes and ready presentations."""
from __future__ import annotations

from html import escape as e

from .. import deck as D
from ..i18n import tr as _
from . import template

W, H = 1280, 720


class Show:
    def __init__(self, theme: str) -> None:
        self.d = D.Deck(theme=theme)
        self.t = D.THEMES[theme]
        dark = int(self.t["bg"][1:3], 16) < 128
        self.card = D.mix(self.t["bg"], "#ffffff", .10 if dark else .72)
        self.edge = D.mix(self.card, self.t["accent"], .35)
        self.on = "#1b1b1b" if dark else "#ffffff"       # words on the accent colour

    def slide(self, *els, notes: str = "", layout: str = "Blank", transition: str = "Fade") -> None:
        self.d.slides.append({"layout": layout, "notes": notes, "bg": None, "transition": transition, "elements": [x for x in els if x]})

    def text(self, s, x, y, w, h, size=22, colour=None, bold=False, align="left", role=None):
        head = role in ("title",) or bold
        return D.new_element("text", x, y, w, h, role=role, html=D._text(e(s).replace("\n", "<br/>"), size, colour or self.t["title" if head else "body"], self.t["tfont" if role == "title" else "bfont"], bold, align))

    def title(self, s): return self.text(s, 64, 40, 1080, 84, 36, bold=True, role="title")

    def bullets(self, items, x=64, y=160, w=1080, h=480, size=24, role="body"):
        st = f"font-family:'{self.t['bfont']}'; font-size:{size}pt; color:{self.t['body']};"
        return D.new_element("text", x, y, w, h, role=role, html='<ul style="margin-left:0; -qt-list-indent:1">' + "".join(f'<li style="{st} margin-bottom:10px"><span style="{st}">{e(i)}</span></li>' for i in items) + "</ul>")

    def box(self, s, x, y, w, h, size=20, fill=None, colour=None, kind="round", bold=False, line=True):
        return D.new_element(kind, x, y, w, h, fill=fill or self.card, line=self.edge if line and not fill else None, line_w=2, html=D._text(e(s).replace("\n", "<br/>"), size, colour or self.t["body"], self.t["bfont"], bold, "center") if s else "")

    def big(self, s, x, y, w, h, size=20): return self.box(s, x, y, w, h, size, self.t["accent"], self.on, bold=True)

    def card_of(self, head, body, x, y, w, h):
        return [self.box("", x, y, w, h), self.text(head, x + 22, y + 18, w - 44, 44, 22, self.t["title"], True), self.text(body, x + 22, y + 72, w - 44, h - 90, 18)]

    def line(self, x, y, w, h=0, arrow=False): return D.new_element("line", x, y, w, h, line=self.t["accent"], line_w=4, arrow_end=arrow)

    def cover(self, title, sub, notes=""):
        self.slide(self.text(title, 96, 230, 1000, 150, 54, bold=True, role="title"), self.line(102, 398, 180), self.text(sub, 96, 420, 1000, 90, 24, role="subtitle"), layout="Title Slide", notes=notes)

    def words(self, title, items, notes=""): self.slide(self.title(title), self.bullets(items), layout="Title and Content", notes=notes)

    def cards(self, title, cards, notes=""):
        n, gap = len(cards), 28
        w = (1152 - gap * (n - 1)) / n
        self.slide(self.title(title), *sum((self.card_of(a, b, 64 + i * (w + gap), 180, w, 400) for i, (a, b) in enumerate(cards)), []), notes=notes)

    def numbers(self, title, nums, notes=""):
        n, gap = len(nums), 28
        w = (1152 - gap * (n - 1)) / n
        els = []
        for i, (a, b) in enumerate(nums):
            x = 64 + i * (w + gap)
            els += [self.box("", x, 210, w, 280), self.text(a, x + 10, 250, w - 20, 100, 48, self.t["accent"], True, "center"), self.text(b, x + 16, 370, w - 32, 90, 20, align="center")]
        self.slide(self.title(title), *els, notes=notes)

    def steps(self, title, steps, notes=""):
        n = len(steps)
        w = 1152 / n
        els = [self.line(64 + w / 2, 280, w * (n - 1))]
        for i, (a, b) in enumerate(steps):
            x = 64 + i * w
            els += [D.new_element("ellipse", x + w / 2 - 34, 246, 68, 68, fill=self.t["accent"], html=D._text(str(i + 1), 22, self.on, self.t["bfont"], True, "center")), self.text(a, x + 8, 336, w - 16, 70, 20, self.t["title"], True, "center"), self.text(b, x + 8, 410, w - 16, 150, 16, align="center")]
        self.slide(self.title(title), *els, notes=notes)

    def bars(self, title, rows, notes=""):
        els, top = [], max(v for _n, v, _s in rows)
        for i, (n, v, s) in enumerate(rows):
            y = 175 + i * (440 / len(rows))
            els += [self.text(n, 64, y, 250, 44, 20, align="right"), self.box("", 330, y + 2, max(20, 700 * v / top), 40, fill=self.t["accent"]), self.text(s, 345 + 700 * v / top, y, 180, 44, 20, bold=True)]
        self.slide(self.title(title), *els, notes=notes)

    def picture(self, x, y, w, h, s=None):
        return D.new_element("round", x, y, w, h, fill=self.card, line=self.edge, line_w=2, html=D._text(e(s or _("Put a picture here")), 16, self.t["body"], self.t["bfont"], False, "center"))

    def save(self, path): self.d.save(path)


def starter(theme: str):
    def make(path):
        s = Show(theme)
        s.cover(_("Title of your talk"), _("Your name and the date"))
        s.words(_("The main point"), [_("Say one thing on each slide"), _("Keep each line short"), _("Leave the detail for when you speak")], _("Speaker notes go here. Only you see them."))
        s.slide(s.title(_("Side by side")), s.bullets([_("Before"), _("What it cost"), _("What went wrong")], 64, 170, 540, 440, role="left"), s.bullets([_("After"), _("What it saves"), _("What is better")], 660, 170, 540, 440, role="right"), layout="Two Content")
        s.cards(_("Three things to remember"), [(_("First"), _("A short line about it.")), (_("Second"), _("A short line about it.")), (_("Third"), _("A short line about it."))])
        s.cover(_("Thank you"), _("Questions?"))
        s.save(path)
    return make


for _i, (_theme, _title, _words) in enumerate((("Glass Dawn", "Theme: Glass Dawn", "light warm pink orange"), ("Glass Sky", "Theme: Glass Sky", "light blue"), ("Glass Sea", "Theme: Glass Sea", "light teal green"), ("Glass Meadow", "Theme: Glass Meadow", "light green nature"),
                                              ("Glass Stone", "Theme: Glass Stone", "light grey plain business"), ("Glass Night", "Theme: Glass Night", "dark blue"), ("Glass Ember", "Theme: Glass Ember", "dark red warm"), ("Glass Berry", "Theme: Glass Berry", "dark purple pink"))):
    template("slides", "theme-" + _theme.lower().replace(" ", "-"), _title, "Themes", _words)(starter(_theme))


@template("slides", "pitch", "Business pitch", "Business", "investors startup idea funding")
def pitch(path):
    s = Show("Glass Night")
    s.cover(_("Your company"), _("What you do, in one line anyone understands"), _("Say who you are and why you started. One minute."))
    s.words(_("The problem"), [_("Who has it"), _("How often it happens"), _("What it costs them today")], _("Tell one real story about one real person."))
    s.cards(_("Our answer"), [(_("Simple"), _("What people do with it, step by step.")), (_("Quicker"), _("How much time it saves.")), (_("Cheaper"), _("What they no longer pay for."))])
    s.numbers(_("How big it could be"), [("120k", _("people nearby who need this")), ("£35", _("what each would pay a year")), ("£4.2m", _("sales a year if all of them joined"))], _("Example numbers. Put in your own and say where they come from."))
    s.steps(_("What we have done and what is next"), [(_("Idea"), _("Talked to 40 customers")), (_("First version"), _("Built and tested")), (_("First sales"), _("25 people paid")), (_("Grow"), _("Two more towns"))])
    s.cards(_("The team"), [(_("Name"), _("What they did before and what they do here.")), (_("Name"), _("What they did before and what they do here.")), (_("Name"), _("What they did before and what they do here."))])
    s.bars(_("Where the money goes"), [(_("Making it"), 45, "45%"), (_("People"), 30, "30%"), (_("Finding customers"), 20, "20%"), (_("Everything else"), 5, "5%")])
    s.cover(_("What we are asking for"), _("The amount, what it pays for, and how to reach us"))
    s.save(path)


@template("slides", "project-update", "Project update", "Business", "status report progress team")
def update(path):
    s = Show("Glass Stone")
    s.cover(_("Project update"), _("Project name · month"))
    s.cards(_("In short"), [(_("On time?"), _("Yes. Two weeks in hand.")), (_("On budget?"), _("Yes. 48% spent.")), (_("Worries?"), _("One. The delivery date for the parts."))])
    s.words(_("Done since last time"), [_("First thing finished"), _("Second thing finished"), _("Third thing finished")])
    s.steps(_("Where we are"), [(_("Plan"), _("Finished")), (_("Build"), _("Now")), (_("Test"), _("Next month")), (_("Hand over"), _("In two months"))])
    s.bars(_("Money spent"), [(_("Planned so far"), 50, "£50k"), (_("Spent so far"), 48, "£48k"), (_("Whole budget"), 100, "£100k")])
    s.words(_("What we need from you"), [_("A decision about the colour by Friday"), _("Someone to test for two days"), _("Nothing else")])
    s.save(path)


@template("slides", "training", "Training course", "School", "teach staff learn workshop")
def training(path):
    s = Show("Glass Sea")
    s.cover(_("Name of the course"), _("Who it is for and how long it takes"))
    s.words(_("By the end you will be able to"), [_("Do the first thing by yourself"), _("Spot the usual mistakes"), _("Know who to ask")])
    s.steps(_("Today"), [(_("Hello"), _("10 minutes")), (_("Show"), _("30 minutes")), (_("Try it"), _("40 minutes")), (_("Break"), _("15 minutes")), (_("Questions"), _("20 minutes"))])
    s.slide(s.title(_("Step 1")), s.bullets([_("What to do"), _("What you should see"), _("What to do if you don't")], 64, 170, 560, 440), s.picture(660, 170, 540, 400), layout="Two Content")
    s.cards(_("Do and don't"), [(_("Do"), _("Check twice.\nAsk if you are not sure.\nWrite it down.")), (_("Don't"), _("Rush.\nSkip the safety step.\nGuess."))])
    s.slide(s.title(_("Now you try")), s.big(_("Work in twos. You have ten minutes."), 64, 190, 1152, 110, 28), s.bullets([_("Do the first exercise"), _("Swap and check each other's"), _("Tell us what surprised you")], y=340, h=300))
    s.words(_("Remember"), [_("The one thing that matters most"), _("Where to find help"), _("Who to ring")])
    s.save(path)


@template("slides", "lesson", "School lesson", "School", "teacher class children pupils")
def lesson(path):
    s = Show("Glass Meadow")
    s.cover(_("Why do leaves change colour?"), _("Science · an example lesson. Change it to your own."))
    s.words(_("Today we will find out"), [_("What makes leaves green"), _("What happens in autumn"), _("Why trees drop their leaves")])
    s.slide(s.title(_("What do you think?")), s.box(_("Talk to the person next to you for one minute."), 140, 230, 1000, 220, 30, kind="callout"))
    s.slide(s.title(_("Green in summer")), s.bullets([_("Leaves make food from sunlight"), _("The green stuff that does it is called chlorophyll"), _("It hides the other colours")], 64, 170, 560, 440), s.picture(660, 170, 540, 400, _("Picture of a green leaf")), layout="Two Content")
    s.steps(_("What happens in autumn"), [(_("Shorter days"), _("Less sunlight")), (_("Less green"), _("The tree stops making it")), (_("New colours"), _("Yellow and orange show")), (_("Leaves fall"), _("The tree rests"))])
    s.slide(s.title(_("Quick quiz")), *[x for i, q in enumerate((_("What is the green stuff called?"), _("Which colours were hiding?"), _("Why does the tree drop its leaves?"))) for x in (s.big(str(i + 1), 64, 180 + i * 140, 90, 90, 30), s.text(q, 180, 198 + i * 140, 980, 60, 26))])
    s.words(_("For home"), [_("Find three leaves of different colours"), _("Stick them on paper"), _("Write one sentence about each")])
    s.save(path)


@template("slides", "album", "Photo album", "Home", "pictures family holiday memories")
def album(path):
    s = Show("Glass Dawn")
    s.cover(_("Our photos"), _("Where and when"))
    s.slide(s.picture(64, 50, 1080, 540), s.text(_("Write something about this picture"), 64, 610, 1080, 50, 22, align="center"))
    s.slide(s.picture(64, 90, 550, 440), s.picture(640, 90, 550, 440), s.text(_("Left picture"), 64, 550, 550, 50, 20, align="center"), s.text(_("Right picture"), 640, 550, 550, 50, 20, align="center"))
    s.slide(*[s.picture(64 + (i % 3) * 385, 60 + (i // 3) * 300, 360, 275) for i in range(6)])
    s.slide(s.picture(64, 60, 700, 580), s.picture(790, 60, 400, 280), s.picture(790, 360, 400, 280))
    s.cover(_("The end"), _("Thank you for looking"))
    s.save(path)


@template("slides", "quarter", "Quarterly review", "Business", "results sales three months figures")
def quarter(path):
    s = Show("Glass Sky")
    s.cover(_("Three-month review"), _("Your company · the months it covers"))
    s.numbers(_("The numbers"), [("£128k", _("sales, up 9%")), ("342", _("new customers")), ("96%", _("orders on time")), ("4.6", _("stars from customers"))], _("Example numbers. Put in your own."))
    s.bars(_("Sales by month"), [(_("Month 1"), 38, "£38k"), (_("Month 2"), 42, "£42k"), (_("Month 3"), 48, "£48k")])
    s.cards(_("What we learned"), [(_("Went well"), _("The new shop page doubled its orders.")), (_("Went badly"), _("Two weeks of late deliveries in month 2.")), (_("We changed"), _("A second delivery company."))])
    s.words(_("Next three months"), [_("Open the second shop"), _("Take on two people"), _("Keep deliveries above 95% on time")])
    s.save(path)


@template("slides", "wedding", "Wedding or celebration", "Home", "party anniversary birthday couple")
def wedding(path):
    s = Show("Glass Berry")
    s.slide(s.text(_("Name & Name"), 64, 220, 1152, 140, 64, bold=True, align="center", role="title"), s.line(540, 385, 200), s.text(_("The day, the time and the place"), 64, 410, 1152, 70, 26, align="center", role="subtitle"), layout="Title Slide")
    s.slide(s.title(_("How it began")), s.picture(64, 170, 520, 430), s.text(_("Where you met, and one funny thing that happened."), 640, 200, 540, 360, 26))
    s.steps(_("The day"), [("13:00", _("Ceremony")), ("14:30", _("Photos")), ("15:30", _("Meal")), ("17:00", _("Speeches")), ("19:00", _("Dancing"))])
    s.slide(*[s.picture(64 + (i % 3) * 385, 60 + (i // 3) * 300, 360, 275) for i in range(6)])
    s.cover(_("Thank you for being here"), _("With love"))
    s.save(path)

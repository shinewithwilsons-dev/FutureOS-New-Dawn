# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Sheets templates. Light yellow cells are for typing in; everything else works itself out."""
from __future__ import annotations

import datetime as dt

from ..formula import num_to_col as L, parse_addr
from ..i18n import tr as _
from ..workbook import Workbook
from . import template

HEAD = dict(bold=True, bg="#1f5f4a", fg="#ffffff")
SUB = dict(bold=True, bg="#d5e8df", fg="#143d30")
TOTAL = dict(bold=True, bg="#e8f1ec", fg="#143d30")
IN = dict(bg="#fff6dc", fg="#33270c")
SOFT = dict(fg="#5d6b65")
GBP = dict(fmt="currency", decimals=2)
PCT = dict(fmt="percent", decimals=0)
DATE = dict(fmt="date")
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def months() -> list[str]:
    return [_("January"), _("February"), _("March"), _("April"), _("May"), _("June"), _("July"), _("August"), _("September"), _("October"), _("November"), _("December")]


def days() -> list[str]:
    return [_("Monday"), _("Tuesday"), _("Wednesday"), _("Thursday"), _("Friday"), _("Saturday"), _("Sunday")]


def day(n: int = 0) -> str:
    return (dt.date.today() + dt.timedelta(days=n)).strftime("%d/%m/%Y")


class Book:
    def __init__(self, name: str, title: str, note: str, widths: list[int], across: int = 0) -> None:
        self.wb, self.si = Workbook(), 0
        self.wb.sheets[0].name = name[:31]
        self.widths(widths)
        self("A1", title, bold=True, size=18, fg="#1f5f4a")
        self("A2", note, italic=True, **SOFT)
        self.wb.sheets[0].row_heights[0] = 34

    def widths(self, ws) -> None:
        self.wb.sheets[self.si].col_widths = dict(enumerate(ws))

    def __call__(self, at: str, raw="", **style) -> None:
        r, c = parse_addr(at)
        if raw != "" and raw is not None:
            self.wb.set_raw(self.si, r, c, str(raw))
        if style:
            self.wb.set_style(self.si, r, c, **style)

    def row(self, r: int, cells: list, col: int = 0, **style) -> None:
        for i, v in enumerate(cells):
            self(f"{L(col + i)}{r}", v, **style)

    def heads(self, r: int, names: list, col: int = 0, freeze: bool = False) -> None:
        self.row(r, names, col, **HEAD)
        if freeze:
            self.wb.sheets[self.si].freeze_rows = r

    def sheet(self, name: str, widths) -> None:
        self.wb.add_sheet(name[:31])
        self.si = len(self.wb.sheets) - 1
        self.widths(widths)

    def save(self, path) -> None:
        self.wb.save(path)


YELLOW = lambda: _("Type in the yellow cells. The rest works itself out.")


@template("sheets", "home-budget", "Household budget", "Money", "family monthly bills spending")
def home_budget(path):
    b = Book(_("Budget"), _("Household budget"), YELLOW(), [230, 110, 110, 120, 170])
    b("D1", _("Month"), align="right", **SOFT)
    b("E1", months()[dt.date.today().month - 1] + f" {dt.date.today().year}", bold=True, **IN)
    parts = [(_("Money coming in"), [(_("Wages"), 2100, 2100), (_("Second job or business"), 250, 310), (_("Benefits and pensions"), 0, 0), (_("Anything else"), 0, 20)]),
             (_("Home"), [(_("Rent or mortgage"), 780, 780), (_("Council tax"), 145, 145), (_("Gas and electricity"), 130, 142), (_("Water"), 38, 38), (_("Broadband and phones"), 52, 52), (_("Home insurance"), 18, 18)]),
             (_("Day to day"), [(_("Food and household"), 380, 405), (_("Clothes and shoes"), 45, 30), (_("Health and chemist"), 20, 12), (_("Children and school"), 60, 75)]),
             (_("Getting around"), [(_("Fuel or fares"), 110, 96), (_("Car tax, insurance and MOT"), 55, 55), (_("Repairs"), 25, 0)]),
             (_("Fun and saving"), [(_("Eating out"), 60, 84), (_("Hobbies and trips"), 50, 45), (_("Presents"), 25, 40), (_("Put into savings"), 150, 150)])]
    r, totals = 4, []
    for name, lines in parts:
        b.heads(r, [name, _("Planned"), _("Actual"), _("Difference"), _("Share of plan used")])
        first = r + 1
        for what, a, c in lines:
            r += 1
            b.row(r, [what])
            b(f"B{r}", a, **IN, **GBP)
            b(f"C{r}", c, **IN, **GBP)
            b(f"D{r}", f"=C{r}-B{r}", **GBP)
            b(f"E{r}", f'=IF(B{r}=0,"",REPT("█",MIN(12,ROUND(C{r}/B{r}*10,0))))', fg="#c0603a")
        r += 1
        b(f"A{r}", _("Total: {part}", part=name), **TOTAL)
        for c in "BCD":
            b(f"{c}{r}", f"=SUM({c}{first}:{c}{r - 1})", **TOTAL, **GBP)
        b(f"E{r}", **TOTAL)
        totals.append(r)
        r += 2
    b.heads(r, [_("What is left"), _("Planned"), _("Actual"), _("Difference"), ""])
    for name, f in ((_("Coming in"), lambda c: f"={c}{totals[0]}"), (_("Going out"), lambda c: "=" + "+".join(f"{c}{t}" for t in totals[1:])), (_("Left over"), lambda c: f"={c}{r - 1}-{c}{r}")):
        if name == _("Left over"):
            g = [f(c) for c in "BC"]
            r += 1
            b(f"A{r}", name, **TOTAL)
            for c, x in zip("BC", g):
                b(f"{c}{r}", x, **TOTAL, **GBP)
            b(f"D{r}", f"=C{r}-B{r}", **TOTAL, **GBP)
            b(f"E{r}", f'=IF(C{r}<0,"{_("Spending more than comes in")}","{_("Within your means")}")', **TOTAL)
            break
        r += 1
        b(f"A{r}", name)
        for c in "BC":
            b(f"{c}{r}", f(c), **GBP)
        b(f"D{r}", f"=C{r}-B{r}", **GBP)
    b.save(path)


@template("sheets", "business-budget", "Business budget", "Money", "company year profit monthly")
def business_budget(path):
    b = Book(_("Year"), _("Business budget for the year"), YELLOW(), [210] + [82] * 12 + [105])
    b.heads(4, [""] + [m[:3] for m in months()] + [_("Year")], freeze=True)
    r = 5
    lines = [(_("Sales and income"), [(_("Product sales"), 4200, 90), (_("Services"), 1800, 60), (_("Other income"), 100, 0)]),
             (_("Direct costs"), [(_("Stock and materials"), 1500, 30), (_("Delivery and packing"), 260, 5)]),
             (_("Running costs"), [(_("Wages"), 1900, 0), (_("Rent and rates"), 650, 0), (_("Power, water and phones"), 180, 0), (_("Marketing"), 200, 0), (_("Insurance"), 60, 0), (_("Software and equipment"), 90, 0), (_("Accountant and bank"), 75, 0)])]
    tot = []
    for part, ls in lines:
        b.row(r, [part] + [""] * 13, **SUB)
        first = r + 1
        for what, base, up in ls:
            r += 1
            b(f"A{r}", what)
            for m in range(12):
                b(f"{L(m + 1)}{r}", base + up * m, **IN, fmt="number", decimals=0)
            b(f"N{r}", f"=SUM(B{r}:M{r})", bold=True, fmt="currency", decimals=0)
        r += 1
        b(f"A{r}", _("Total"), **TOTAL)
        for c in range(1, 14):
            b(f"{L(c)}{r}", f"=SUM({L(c)}{first}:{L(c)}{r - 1})", **TOTAL, fmt="currency", decimals=0)
        tot.append(r)
        r += 2
    b(f"A{r}", _("Profit before tax"), **HEAD)
    b(f"A{r + 1}", _("Running total"), **TOTAL)
    b(f"A{r + 2}", _("Profit as a share of sales"), **TOTAL)
    for c in range(1, 14):
        k = L(c)
        b(f"{k}{r}", f"={k}{tot[0]}-{k}{tot[1]}-{k}{tot[2]}", **HEAD, fmt="currency", decimals=0)
        b(f"{k}{r + 1}", f"=SUM($B{r}:{k}{r})" if c < 13 else f"=M{r + 1}", **TOTAL, fmt="currency", decimals=0)
        b(f"{k}{r + 2}", f"=IF({k}{tot[0]}=0,0,{k}{r}/{k}{tot[0]})", **TOTAL, **PCT)
    b.save(path)


@template("sheets", "expenses", "Expense tracker", "Money", "spending receipts claims")
def expenses(path):
    b = Book(_("Expenses"), _("Expense tracker"), _("Write each expense on a new line. The totals on the right keep up."), [105, 230, 130, 100, 30, 170, 110, 80])
    kinds = [_("Travel"), _("Food"), _("Rooms"), _("Office"), _("Phone and internet"), _("Training"), _("Other")]
    b.heads(4, [_("Date"), _("What it was for"), _("Kind"), _("Amount")], freeze=True)
    demo = [(-20, _("Train to Leeds"), 0, 46.2), (-20, _("Lunch with customer"), 1, 23.75), (-19, _("One night, guest house"), 2, 68), (-12, _("Printer paper"), 3, 11.99), (-9, _("Mobile bill"), 4, 18), (-3, _("First aid course"), 5, 75), (-1, _("Taxi"), 0, 14.5)]
    for i in range(100):
        r = 5 + i
        d = demo[i] if i < len(demo) else None
        b(f"A{r}", day(d[0]) if d else "", **IN, **DATE)
        b(f"B{r}", d[1] if d else "", **IN)
        b(f"C{r}", kinds[d[2]] if d else "", **IN)
        b(f"D{r}", d[3] if d else "", **IN, **GBP)
    b.heads(4, [_("By kind"), _("Total"), _("Share")], 5)
    for i, k in enumerate(kinds):
        r = 5 + i
        b(f"F{r}", k)
        b(f"G{r}", f"=SUMIF(C$5:C$104,F{r},D$5:D$104)", **GBP)
        b(f"H{r}", f"=IF(G$12=0,0,G{r}/G$12)", **PCT)
    b("F12", _("Everything"), **TOTAL)
    b("G12", "=SUM(D5:D104)", **TOTAL, **GBP)
    b("H12", '=IF(ROUND(SUM(G5:G11)-G12,2)=0,"✓","' + _("Check the kinds") + '")', **TOTAL)
    b("F14", _("Number of expenses"))
    b("G14", "=COUNT(D5:D104)")
    b("F15", _("Biggest one"))
    b("G15", "=MAX(D5:D104)", **GBP)
    b("F16", _("Average"))
    b("G16", "=IFERROR(AVERAGE(D5:D104),0)", **GBP)
    b.save(path)


@template("sheets", "invoice", "Invoice", "Business", "bill vat customer")
def invoice(path):
    b = Book(_("Invoice"), _("INVOICE"), _("Your business name · your address · your phone and email"), [290, 80, 110, 125])
    b.row(4, [_("Bill to"), "", _("Invoice number"), "1001"])
    b.row(5, [_("Customer name"), "", _("Date"), day()])
    b.row(6, [_("Street"), "", _("Pay by"), "=D5+30"])
    b.row(7, [_("Town and postcode"), "", _("VAT rate"), "20%"])
    b("A4", bold=True)
    for a in ("A5", "A6", "A7", "D4"):
        b(a, **IN)
    b("D5", **IN, **DATE)
    b("D6", **DATE)
    b("D7", **IN, **PCT)
    b.heads(9, [_("What"), _("How many"), _("Price each"), _("Total")])
    for i in range(14):
        r = 10 + i
        d = [(_("Garden fence, fitted"), 6, 48.5), (_("Labour, hours"), 8, 32), (_("Delivery"), 1, 25)][i] if i < 3 else ("", "", "")
        b(f"A{r}", d[0], **IN)
        b(f"B{r}", d[1], **IN)
        b(f"C{r}", d[2], **IN, **GBP)
        b(f"D{r}", f'=IF(B{r}="","",B{r}*C{r})', **GBP)
    b.row(25, [_("How to pay: bank name, sort code, account number"), "", _("Before VAT")])
    b("D25", "=SUM(D10:D23)", **GBP)
    b.row(26, [_("Please quote the invoice number."), "", _("VAT")])
    b("D26", "=ROUND(D25*D7,2)", **GBP)
    b("A27", _("Thank you for your business."), italic=True)
    b("C27", _("TO PAY"), **HEAD)
    b("D27", "=D25+D26", **HEAD, **GBP)
    b.save(path)


@template("sheets", "timesheet", "Weekly timesheet", "Work", "hours pay overtime shifts")
def timesheet(path):
    b = Book(_("Timesheet"), _("Weekly timesheet"), _("Write times like 08:30. Shifts past midnight work too."), [120, 100, 85, 85, 110, 90, 220])
    b.row(4, [_("Name"), "", "", _("Hourly pay"), "", _("Overtime after")])
    b("B4", _("Your name"), **IN)
    b("E4", 12.5, **IN, **GBP)
    b("G4", 37.5, **IN)
    b.row(5, [_("Week starting")])
    b("B5", day(-dt.date.today().weekday()), **IN, **DATE)
    b("F5", _("Overtime pays ×"))
    b("G5", 1.5, **IN)
    b.heads(7, [_("Day"), _("Date"), _("Start"), _("End"), _("Break (minutes)"), _("Hours"), _("Notes")])
    t = lambda c: f'(VALUE(LEFT({c},FIND(":",{c})-1))+VALUE(MID({c},FIND(":",{c})+1,2))/60)'
    for i, d in enumerate(days()):
        r = 8 + i
        b(f"A{r}", d)
        b(f"B{r}", f"=B5+{i}", **DATE)
        b(f"C{r}", ["09:00", "09:00", "08:30", "09:00", "09:00", "", ""][i], **IN)
        b(f"D{r}", ["17:30", "17:30", "17:30", "17:30", "16:00", "", ""][i], **IN)
        b(f"E{r}", 30 if i < 5 else "", **IN)
        b(f"F{r}", f'=IF(OR(C{r}="",D{r}=""),0,ROUND(MOD({t(f"D{r}")}-{t(f"C{r}")},24)-E{r}/60,2))', fmt="number")
        b(f"G{r}", "", **IN)
    b.row(16, [_("Hours worked"), "", "", "", "", "=SUM(F8:F14)", ""], **TOTAL)
    b.row(17, [_("Normal hours"), "", "", "", "", "=MIN(F16,G4)", ""])
    b.row(18, [_("Overtime hours"), "", "", "", "", "=F16-F17", ""])
    b.row(19, [_("Pay before tax"), "", "", "", "", "=ROUND(F17*E4+F18*E4*G5,2)", ""], **HEAD)
    for r in (16, 17, 18):
        b(f"F{r}", fmt="number")
    b("F19", **GBP)
    b.save(path)


def owed(n: str) -> str:
    """What is still owed after n months, worked out directly so long loans stay quick."""
    return f"MAX(0,IF(B5=0,B4-B8*{n},B4*(1+B5/12)^{n}-B8*((1+B5/12)^{n}-1)/(B5/12)))".replace("B4", "$B$4").replace("B5", "$B$5").replace("B8", "$B$8")


@template("sheets", "loan", "Loan and mortgage calculator", "Money", "repayment interest borrow house")
def loan(path):
    b = Book(_("Loan"), _("Loan and mortgage calculator"), _("For planning only. A lender's own figures can differ a little."), [230, 130, 130, 130, 130, 180])
    b("A4", _("Amount borrowed"))
    b("B4", 150000, **IN, **GBP)
    b("A5", _("Interest a year"))
    b("B5", "4.5%", **IN, fmt="percent", decimals=2)
    b("A6", _("Years"))
    b("B6", 25, **IN)
    b("A8", _("Each month"), **HEAD)
    b("B8", "=IF(B5=0,B4/(B6*12),-PMT(B5/12,B6*12,B4))", **HEAD, **GBP)
    b("A9", _("Paid back in all"))
    b("B9", "=B8*B6*12", **GBP)
    b("A10", _("Interest in all"))
    b("B10", "=B9-B4", **GBP)
    b("D4", _("If the rate changes"), bold=True)
    for i, d in enumerate((-.01, .01, .02, .03)):
        b(f"D{5 + i}", f"=MAX(0,B5{d:+})", fmt="percent", decimals=2)
        b(f"E{5 + i}", f"=IF(D{5 + i}=0,B4/(B6*12),-PMT(D{5 + i}/12,B6*12,B4))", **GBP)
    b.heads(12, [_("Year"), _("Paid this year"), _("Of that, interest"), _("Of that, the loan"), _("Still to pay"), _("Paid off")], freeze=True)
    for i in range(40):
        r, y = 13 + i, i + 1
        on = f"$B$6>={y}"
        b(f"A{r}", f'=IF({on},{y},"")', align="center")
        b(f"B{r}", f'=IF({on},$B$8*12,"")', **GBP)
        b(f"C{r}", f'=IF({on},B{r}-D{r},"")', **GBP)
        b(f"D{r}", f'=IF({on},{owed(str(i * 12))}-{owed(str(y * 12))},"")', **GBP)
        b(f"E{r}", f'=IF({on},ROUND({owed(str(y * 12))},2),"")', **GBP)
        b(f"F{r}", f'=IF({on},REPT("█",ROUND((1-E{r}/$B$4)*15,0)),"")', fg="#1f8a63")
    b.save(path)


@template("sheets", "deals", "Compare two deals", "Money", "phone energy broadband switch contract")
def deals(path):
    b = Book(_("Compare"), _("Compare two deals"), _("Phone, broadband, energy or insurance: see which costs less in the end."), [260, 140, 140])
    b.heads(4, ["", _("Deal A"), _("Deal B")])
    rows = [(_("Company"), _("First company"), _("Second company"), {}), (_("Each month"), 28, 24, GBP), (_("Months in the contract"), 18, 24, {}), (_("To set up"), 0, 35, GBP), (_("Cash back or gift"), 0, 20, GBP), (_("Cost to leave my old deal"), 0, 15, GBP)]
    for i, (n, x, y, s) in enumerate(rows):
        b(f"A{5 + i}", n)
        b(f"B{5 + i}", x, **IN, **s)
        b(f"C{5 + i}", y, **IN, **s)
    b.row(12, [_("Cost over the whole contract"), "=B6*B7+B8-B9+B10", "=C6*C7+C8-C9+C10"], **TOTAL, **GBP)
    b.row(13, [_("Real cost each month"), "=IF(B7=0,0,B12/B7)", "=IF(C7=0,0,C12/C7)"], **TOTAL, **GBP)
    b("A15", '=IF(ROUND(B13-C13,2)=0,"' + _("They cost the same.") + '",IF(B13<C13,B5,C5)&"' + _(" costs less, by ") + '"&TEXT(ABS(B13-C13),"£0.00")&"' + _(" a month.") + '")', bold=True, size=13, fg="#1f5f4a")
    b.save(path)


@template("sheets", "savings", "Savings goal", "Money", "save holiday car deposit target")
def savings(path):
    b = Book(_("Savings"), _("Savings goal"), YELLOW(), [220, 130, 130, 130, 200])
    for r, (n, v, s) in enumerate([(_("Saving for"), _("Family holiday"), {}), (_("Goal"), 2400, GBP), (_("Saved already"), 300, GBP), (_("Months to go"), 12, {}), (_("Interest a year"), "3%", dict(fmt="percent", decimals=2))], 4):
        b(f"A{r}", n)
        b(f"B{r}", v, **IN, **s)
    b("A10", _("Put away each month"), **HEAD)
    b("B10", "=MAX(0,IF(B8=0,(B5-B6)/B7,(B5-B6*(1+B8/12)^B7)*(B8/12)/((1+B8/12)^B7-1)))", **HEAD, **GBP)
    b.heads(12, [_("Month"), _("Should have"), _("Really have"), _("Ahead or behind"), _("How far")])
    for i in range(1, 25):
        r = 12 + i
        b(f"A{r}", f'=IF($B$7>={i},{i},"")', align="center")
        b(f"B{r}", f'=IF($B$7>={i},IF($B$8=0,$B$6+$B$10*{i},$B$6*(1+$B$8/12)^{i}+$B$10*((1+$B$8/12)^{i}-1)/($B$8/12)),"")', **GBP)
        b(f"C{r}", {1: 480, 2: 655}.get(i, ""), **IN, **GBP)
        b(f"D{r}", f'=IF(OR(C{r}="",B{r}=""),"",C{r}-B{r})', **GBP)
        b(f"E{r}", f'=IF(C{r}="","",REPT("█",MIN(15,ROUND(C{r}/$B$5*15,0))))', fg="#1f8a63")
    b.save(path)


@template("sheets", "inventory", "Stock list", "Business", "inventory warehouse reorder")
def inventory(path):
    b = Book(_("Stock"), _("Stock list"), _("The last column tells you what to order."), [85, 220, 130, 80, 105, 95, 110, 130])
    b("A3", _("Worth of all stock"), bold=True)
    b("C3", "=SUM(G6:G105)", bold=True, **GBP)
    b("E3", _("Lines to order"), bold=True)
    b("G3", f'=COUNTIF(H6:H105,"{_("Order more")}")', bold=True)
    b.heads(5, [_("Code"), _("Item"), _("Where it is"), _("In stock"), _("Order when at"), _("Cost each"), _("Worth"), _("What to do")], freeze=True)
    demo = [("A-01", _("Wood screws, box of 200"), _("Shelf 1"), 34, 10, 3.2), ("A-02", _("Wall plugs, bag"), _("Shelf 1"), 6, 10, 1.4), ("B-01", _("Masking tape"), _("Shelf 2"), 52, 20, 1.1), ("B-07", _("Paint brush, 50 mm"), _("Shelf 2"), 12, 12, 2.75), ("C-03", _("Work gloves, pair"), _("Cupboard"), 25, 8, 4.5)]
    for i in range(100):
        r = 6 + i
        d = demo[i] if i < len(demo) else [""] * 6
        for c, v in zip("ABCDEF", d):
            b(f"{c}{r}", v, **IN, **(GBP if c == "F" else {}))
        b(f"G{r}", f'=IF(B{r}="","",D{r}*F{r})', **GBP)
        b(f"H{r}", f'=IF(B{r}="","",IF(D{r}<=E{r},"{_("Order more")}","{_("Enough")}"))')
    b.save(path)


@template("sheets", "sales", "Sales tracker", "Business", "orders revenue products")
def sales(path):
    b = Book(_("Sales"), _("Sales tracker"), _("One line for each sale. The tables on the right add it up."), [100, 170, 160, 80, 90, 105, 25, 170, 90, 110])
    goods = [_("Oak shelf"), _("Pine table"), _("Bird box"), _("Repair work")]
    b.heads(4, [_("Date"), _("Customer"), _("What they bought"), _("How many"), _("Price"), _("Total")], freeze=True)
    demo = [(-40, _("Green Lane School"), 0, 6, 35), (-33, _("Mrs Patel"), 1, 1, 220), (-21, _("The Corner Café"), 1, 4, 205), (-15, _("Mr Lewis"), 2, 3, 18.5), (-6, _("Green Lane School"), 3, 1, 90), (-2, _("Garden Club"), 2, 12, 16)]
    for i in range(150):
        r = 5 + i
        d = demo[i] if i < len(demo) else None
        for c, v, s in zip("ABCDE", (day(d[0]), d[1], goods[d[2]], d[3], d[4]) if d else ("",) * 5, (DATE, {}, {}, {}, GBP)):
            b(f"{c}{r}", v, **IN, **s)
        b(f"F{r}", f'=IF(D{r}="","",D{r}*E{r})', **GBP)
    b.heads(4, [_("Product"), _("Sold"), _("Money")], 7)
    for i in range(8):
        r = 5 + i
        b(f"H{r}", goods[i] if i < len(goods) else "", **IN)
        b(f"I{r}", f'=IF(H{r}="","",SUMIF(C$5:C$154,H{r},D$5:D$154))')
        b(f"J{r}", f'=IF(H{r}="","",SUMIF(C$5:C$154,H{r},F$5:F$154))', **GBP)
    b.row(13, [_("All sales"), "=SUM(D5:D154)", "=SUM(F5:F154)"], 7, **TOTAL)
    b("J13", **GBP)
    b.heads(15, [_("Month"), _("Sales"), _("Money")], 7)
    b("H16", "=DATE(YEAR(MAX(A5:A154)),MONTH(MAX(A5:A154))-5,1)", **DATE)
    for i in range(6):
        r = 16 + i
        if i:
            b(f"H{r}", f"=EDATE(H{r - 1},1)", **DATE)
        b(f"I{r}", f'=COUNTIFS(A$5:A$154,">="&H{r},A$5:A$154,"<"&EDATE(H{r},1))')
        b(f"J{r}", f'=SUMIFS(F$5:F$154,A$5:A$154,">="&H{r},A$5:A$154,"<"&EDATE(H{r},1))', **GBP)
    b("H23", _("Best product"), bold=True)
    b("I23", '=IFERROR(INDEX(H5:H12,MATCH(MAX(J5:J12),J5:J12,0)),"")', bold=True)
    b.save(path)


@template("sheets", "grades", "Grade book", "School", "marks pupils teacher class")
def grades(path):
    b = Book(_("Grades"), _("Grade book"), _("Change the names, weights and pass marks in yellow. Marks are out of 100."), [190, 90, 90, 90, 90, 90, 95, 75, 25, 100, 80])
    b.heads(4, [_("Pupil"), _("Test 1"), _("Test 2"), _("Project"), _("Homework"), _("Exam"), _("Overall"), _("Grade")], freeze=True)
    b("A5", _("How much it counts"), **SUB)
    for c, w in zip("BCDEF", (15, 15, 20, 10, 40)):
        b(f"{c}5", f"{w}%", **IN, **PCT)
    b("G5", "=SUM(B5:F5)", **SUB, **PCT)
    b("H5", f'=IF(ROUND(G5,4)=1,"✓","{_("Not 100%")}")', **SUB)
    demo = [("Amir", 72, 68, 80, 90, 74), ("Beth", 91, 88, 95, 100, 89), ("Callum", 55, 61, 58, 70, 49), ("Divya", 83, 79, 88, 95, 85), ("Ewan", 40, 45, 62, 50, 38), ("Freya", 67, "", 75, 80, 71)]
    for i in range(35):
        r = 6 + i
        d = demo[i] if i < len(demo) else [""] * 6
        for c, v in zip("ABCDEF", d):
            b(f"{c}{r}", v, **IN)
        used = "+".join(f'IF(ISNUMBER({c}{r}),{c}$5,0)' for c in "BCDEF")
        got = "+".join(f'IF(ISNUMBER({c}{r}),{c}{r}*{c}$5,0)' for c in "BCDEF")
        b(f"G{r}", f'=IF(COUNT(B{r}:F{r})=0,"",ROUND(({got})/({used}),1))', bold=True)
        b(f"H{r}", f'=IF(G{r}="","",IFS(G{r}>=K$5,J$5,G{r}>=K$6,J$6,G{r}>=K$7,J$7,G{r}>=K$8,J$8,TRUE,J$9))', align="center")
    b.heads(4, [_("Grade"), _("From")], 9)
    for i, (g, v) in enumerate((("A", 80), ("B", 70), ("C", 60), ("D", 50), ("E", 0))):
        b(f"J{5 + i}", g, **IN)
        b(f"K{5 + i}", v, **IN)
    b.row(42, [_("Class average")] + [f"=IFERROR(ROUND(AVERAGE({c}6:{c}40),1),0)" for c in "BCDEFG"] + [""], **TOTAL)
    b.row(43, [_("Highest")] + [f"=MAX({c}6:{c}40)" for c in "BCDEFG"] + [""], **TOTAL)
    b.row(44, [_("Lowest")] + [f"=MIN({c}6:{c}40)" for c in "BCDEFG"] + [""], **TOTAL)
    b.save(path)


@template("sheets", "attendance", "Attendance register", "School", "class club present absent")
def attendance(path):
    b = Book(_("Register"), _("Attendance register"), _("P = here, L = late, A = away, blank = not marked yet"), [170] + [30] * 31 + [60, 60, 60, 80])
    b("A3", dt.date.today().replace(day=1).strftime("%d/%m/%Y"), **IN, **DATE)
    b.heads(4, [_("Name")] + [f'=IF(MONTH($A$3+{i})=MONTH($A$3),{i + 1},"")' for i in range(31)] + [_("Here"), _("Late"), _("Away"), _("Turned up")], freeze=True)
    for i in range(31):
        b(f"{L(i + 1)}5", f'=IF({L(i + 1)}4="","",CHOOSE(WEEKDAY($A$3+{i},2),"M","T","W","T","F","S","S"))', align="center", **SOFT)
    demo = {_("Amir Khan"): "PPPPLPPPAP", _("Beth Jones"): "PPPPPPPPPP", _("Callum Reid"): "PAAPPPLPPP"}
    for i in range(30):
        r = 6 + i
        name = list(demo)[i] if i < len(demo) else ""
        b(f"A{r}", name, **IN)
        for d in range(31):
            m = demo.get(name, "")
            b(f"{L(d + 1)}{r}", m[d] if d < len(m) else "", align="center", **IN)
        b(f"AG{r}", f'=COUNTIF(B{r}:AF{r},"P")')
        b(f"AH{r}", f'=COUNTIF(B{r}:AF{r},"L")')
        b(f"AI{r}", f'=COUNTIF(B{r}:AF{r},"A")')
        b(f"AJ{r}", f'=IF(AG{r}+AH{r}+AI{r}=0,"",(AG{r}+AH{r})/(AG{r}+AH{r}+AI{r}))', **PCT)
    b("A37", _("Here that day"), **TOTAL)
    for d in range(31):
        c = L(d + 1)
        b(f"{c}37", f'=COUNTIF({c}6:{c}35,"P")+COUNTIF({c}6:{c}35,"L")', **TOTAL)
    b.save(path)


@template("sheets", "gantt", "Project plan with bars", "Work", "gantt timeline tasks schedule")
def gantt(path):
    b = Book(_("Plan"), _("Project plan"), _("Set a start date and the working days for each task. The bars draw themselves."), [210, 110, 95, 75, 95, 70] + [26] * 40)
    b("A3", _("Project starts"), bold=True)
    b("B3", day(-dt.date.today().weekday()), **IN, **DATE)
    b("C3", _("Each column is"))
    b("D3", 1, **IN)
    b("E3", _("day(s)"))
    b.heads(5, [_("Task"), _("Who"), _("Start"), _("Work days"), _("End"), _("Done")] + ["=$B$3"] + [f"={L(5 + i)}5+$D$3" for i in range(1, 40)], freeze=True)
    for i in range(40):
        c = L(6 + i)
        b(f"{c}5", f'=DAY($B$3+{i}*$D$3)', align="center", size=8)
        b(f"{c}4", f'=IF(OR({i}=0,DAY($B$3+{i}*$D$3)<=$D$3),TEXT($B$3+{i}*$D$3,"mmm"),"")', size=8, **SOFT)
    demo = [(_("Agree the plan"), _("Sam"), 0, 3, "100%"), (_("Design"), _("Priya"), 3, 5, "60%"), (_("Order materials"), _("Sam"), 7, 4, "25%"), (_("Build"), _("Team"), 11, 8, "0%"), (_("Test and fix"), _("Priya"), 21, 5, "0%"), (_("Hand over"), _("Sam"), 28, 1, "0%")]
    for i in range(20):
        r = 6 + i
        d = demo[i] if i < len(demo) else None
        b(f"A{r}", d[0] if d else "", **IN)
        b(f"B{r}", d[1] if d else "", **IN)
        b(f"C{r}", f"=WORKDAY(B$3-1,{1 + round(d[2] * 5 / 7)})" if d else "", **IN, **DATE)
        b(f"D{r}", d[3] if d else "", **IN)
        b(f"E{r}", f'=IF(OR(C{r}="",D{r}=""),"",WORKDAY(C{r}-1,D{r}))', **DATE)
        b(f"F{r}", d[4] if d else "", **IN, **PCT)
        for k in range(40):
            now = f"$B$3+{k}*$D$3"
            b(f"{L(6 + k)}{r}", f'=IF($E{r}="","",IF(AND({now}+$D$3>$C{r},{now}<=$E{r}),IF({now}<$C{r}+($E{r}-$C{r}+1)*$F{r},"█","▒"),""))', fg="#c0603a", align="center")
    b.row(27, [_("Whole project"), "", "=MIN(C6:C25)", "=SUM(D6:D25)", "=MAX(E6:E25)", "=IF(SUM(D6:D25)=0,0,SUMPRODUCT(D6:D25,F6:F25)/SUM(D6:D25))"], **TOTAL)
    b("C27", **DATE)
    b("E27", **DATE)
    b("F27", **PCT)
    b.save(path)


@template("sheets", "todo", "To-do list", "Home", "tasks jobs checklist")
def todo(path):
    b = Book(_("To do"), _("To-do list"), _("Put x in Done when a job is finished."), [60, 300, 110, 110, 130, 200])
    b("A3", '=COUNTIF(A6:A105,"x")&" / "&COUNTA(B6:B105)', bold=True, size=13, fg="#1f8a63")
    b("B3", '=IF(COUNTA(B6:B105)=0,"",REPT("█",ROUND(COUNTIF(A6:A105,"x")/COUNTA(B6:B105)*20,0)))', fg="#1f8a63")
    b.heads(5, [_("Done"), _("Job"), _("How urgent"), _("By when"), _("Time left"), _("Notes")], freeze=True)
    demo = [("x", _("Book the MOT"), _("High"), -2), ("", _("Renew library books"), _("Low"), 6), ("", _("Ring the plumber"), _("High"), 1), ("", _("Send birthday card"), _("Medium"), 9)]
    for i in range(100):
        r = 6 + i
        d = demo[i] if i < len(demo) else None
        b(f"A{r}", d[0] if d else "", align="center", **IN)
        b(f"B{r}", d[1] if d else "", **IN)
        b(f"C{r}", d[2] if d else "", **IN)
        b(f"D{r}", day(d[3]) if d else "", **IN, **DATE)
        b(f"E{r}", f'=IF(OR(B{r}="",D{r}=""),"",IF(LOWER(A{r})="x","{_("Finished")}",IF(D{r}<TODAY(),"{_("Late")}",IF(D{r}=TODAY(),"{_("Today")}",D{r}-TODAY()&" {_("days")}"))))')
        b(f"F{r}", "", **IN)
    b.save(path)


@template("sheets", "week", "Weekly planner", "Home", "diary timetable schedule")
def week(path):
    b = Book(_("Week"), _("Weekly planner"), _("Change the date and the whole week moves with it."), [85] + [150] * 7)
    b("A3", _("Starts"), bold=True)
    b("B3", day(-dt.date.today().weekday()), **IN, **DATE)
    b.heads(5, [_("Time")] + days(), freeze=True)
    b("A6", "", **SUB)
    for i in range(7):
        b(f"{L(i + 1)}6", f"=$B$3+{i}", align="center", **SUB, **DATE)
    for h in range(7, 22):
        r = h
        b(f"A{r}", f"'{h:02d}:00", align="right", **SOFT)
        for i in range(7):
            b(f"{L(i + 1)}{r}", {(9, 0): _("Team meeting"), (18, 2): _("Swimming"), (10, 5): _("Food shop"), (13, 6): _("Family lunch")}.get((h, i), ""), **(IN if h % 2 else dict(bg="#ffffff", fg="#33270c")))
    b.row(24, [_("Notes")] + [""] * 7, **SUB)
    b.save(path)


@template("sheets", "year", "Calendar for a year", "Home", "yearly calendar months wall")
def year(path):
    b = Book(_("Calendar"), _("Calendar"), _("Type any year in the yellow cell."), ([34] * 7 + [18]) * 3)
    b("I1", dt.date.today().year + (dt.date.today().month > 10), bold=True, size=18, **IN)
    for m in range(12):
        r0, c0 = 4 + (m // 4) * 9, 0
        r0, c0 = 4 + (m // 3) * 9, (m % 3) * 8
        b(f"{L(c0)}{r0}", months()[m], **HEAD)
        for i in range(1, 7):
            b(f"{L(c0 + i)}{r0}", "", **HEAD)
        for i, d in enumerate(days()):
            b(f"{L(c0 + i)}{r0 + 1}", d[:2], align="center", **SUB)
        off = f"WEEKDAY(DATE($I$1,{m + 1},1),2)"
        for k in range(42):
            n = f"({k + 2}-{off})"
            b(f"{L(c0 + k % 7)}{r0 + 2 + k // 7}", f'=IF(AND({n}>=1,{n}<=DAY(EOMONTH(DATE($I$1,{m + 1},1),0))),{n},"")', align="center", **(dict(fg="#b2481f") if k % 7 > 4 else {}))
    b.save(path)


@template("sheets", "guests", "Event and guest list", "Home", "party wedding rsvp seating")
def guests(path):
    b = Book(_("Guests"), _("Event and guest list"), _("Yes, No or blank under Coming. The numbers for the caterer are at the top."), [200, 90, 90, 90, 180, 90, 25, 190, 100, 100])
    b.row(3, [_("People coming"), f'=SUMIF(B6:B155,"{_("Yes")}",C6:C155)+SUMIF(B6:B155,"{_("Yes")}",D6:D155)', _("Children"), f'=SUMIF(B6:B155,"{_("Yes")}",D6:D155)', _("Still to answer"), '=COUNTA(A6:A155)-COUNTA(B6:B155)'], bold=True)
    b.heads(5, [_("Guest or family"), _("Coming"), _("Adults"), _("Children"), _("Food needs"), _("Table")], freeze=True)
    demo = [(_("The Morgans"), _("Yes"), 2, 2, _("One vegetarian"), 1), (_("Aunt Rose"), _("Yes"), 1, 0, "", 1), (_("Dev and Tom"), "", 2, 0, _("No nuts"), 2), (_("Mr Clarke"), _("No"), 1, 0, "", "")]
    for i in range(150):
        r = 6 + i
        for c, v in zip("ABCDEF", demo[i] if i < len(demo) else [""] * 6):
            b(f"{c}{r}", v, **IN)
    b.heads(5, [_("Costs"), _("Planned"), _("Paid")], 7)
    for i, (n, x, y) in enumerate(((_("Hall"), 180, 180), (_("Food for each person"), 14.5, ""), (_("Music"), 120, 40), (_("Decorations"), 60, 35), (_("Invitations"), 25, 25), ("", "", ""), ("", "", ""))):
        b(f"H{6 + i}", n, **IN)
        b(f"I{6 + i}", x, **IN, **GBP)
        b(f"J{6 + i}", y, **IN, **GBP)
    b.row(14, [_("Food for everyone"), "=I7*B3", ""], 7, **GBP)
    b.row(15, [_("Total"), "=SUM(I6:I12)-I7+I14", "=SUM(J6:J12)"], 7, **TOTAL, **GBP)
    b.row(16, [_("Still to pay"), "=I15-J15", ""], 7, **HEAD, **GBP)
    b.save(path)


@template("sheets", "fitness", "Weight and fitness log", "Home", "health bmi exercise steps")
def fitness(path):
    b = Book(_("Log"), _("Weight and fitness log"), _("A simple record for yourself, not medical advice."), [110, 100, 100, 110, 110, 200, 25, 190, 100])
    b.heads(4, [_("Date"), _("Weight (kg)"), _("Steps"), _("Exercise (min)"), _("Change (kg)"), _("Notes")], freeze=True)
    demo = [(-28, 82.4, 5200, 20, ""), (-21, 82.0, 6900, 30, _("Walked to work")), (-14, 81.3, 7400, 45, ""), (-7, 81.5, 4100, 0, _("Had a cold")), (0, 80.8, 8800, 40, "")]
    for i in range(120):
        r = 5 + i
        d = demo[i] if i < len(demo) else None
        for c, v, s in zip("ABCDF", (day(d[0]), *d[1:]) if d else ("",) * 5, (DATE, dict(fmt="number", decimals=1), dict(fmt="number", decimals=0), {}, {})):
            b(f"{c}{r}", v, **IN, **s)
        b(f"E{r}", f'=IF(OR(B{r}="",{i}=0),"",B{r}-B{max(5, r - 1)})', fmt="number", decimals=1)
    b.heads(4, [_("Summary"), ""], 7)
    last = "INDEX(B5:B124,COUNT(B5:B124))"
    for i, (n, f, s) in enumerate(((_("Height (cm)"), 175, IN), (_("Goal weight (kg)"), 76, IN), (_("Weight now"), f"=IFERROR({last},0)", {}), (_("Change so far"), f"=IFERROR({last}-B5,0)", {}), (_("Still to go"), "=I7-I6", {}), (_("Body mass index"), "=IF(I5=0,0,I7/(I5/100)^2)", {}), (_("Average steps"), "=IFERROR(AVERAGE(C5:C124),0)", dict(fmt="number", decimals=0)), (_("Exercise in all (hours)"), "=SUM(D5:D124)/60", {}))):
        b(f"H{5 + i}", n)
        b(f"I{5 + i}", f, **{**({} if i < 2 else dict(fmt="number", decimals=1)), **s})
    b.save(path)
